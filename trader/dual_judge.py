"""Dual-judge orchestration for ResearchBench.

Sends the same blind packet to two isolated judges, validates output,
and adjudicates results into Silver vs human-review queue.

Judges are isolated: each receives only the blind packet and cannot see
the other's output. Model diversity is preferred when available.

Operational paths:
- ``run_dual_judge_via_api()`` — real LLM calls via OpenAI-compatible API
- ``run_dual_judge_offline()``  — adjudicate pre-collected outputs (testing)
- ``run_dual_judge()``         — subprocess-based (legacy, delegates to API when configured)
- ``run_dual_judge_auto()``    — auto-detect mode based on environment
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from trader.research_bench import (
    JudgeDecision,
    adjudicate_silver,
    make_blind_packet,
    parse_judges,
)

TEMPLATE_VERSION = 1

VALID_LABELS = {"CLEAR", "WATCH", "VETO"}


@dataclass(frozen=True)
class JudgeConfig:
    """Configuration for a single judge (subprocess mode)."""

    judge_id: str
    model: str
    system_prompt: str
    user_template: str


@dataclass(frozen=True)
class APIJudgeConfig:
    """Configuration for an API-based judge call."""

    judge_id: str
    model: str
    api_key: str
    base_url: str
    system_prompt: str
    user_template: str
    temperature: float


@dataclass(frozen=True)
class JudgeOutput:
    """Validated output from a single judge."""

    case_id: str
    judge_id: str
    label: str
    confidence: float
    material_evidence_ids: tuple[str, ...]
    rationale: str
    raw_response: str


@dataclass(frozen=True)
class DualJudgeResult:
    """Result of the full dual-judge pipeline."""

    case_id: str
    decisions: tuple[JudgeOutput, ...]
    silver: list[dict[str, Any]]
    review: list[dict[str, Any]]
    errors: tuple[str, ...]

    @property
    def all_succeeded(self) -> bool:
        return len(self.errors) == 0 and len(self.decisions) >= 2


class JudgeValidationError(ValueError):
    """Raised when judge output fails validation."""


# ---------------------------------------------------------------------------
# Environment detection
# ---------------------------------------------------------------------------

def _judge_models_configured() -> bool:
    """Return True iff at least one judge model API key is available."""
    return bool(
        os.environ.get("JUDGE_MODEL_A_API_KEY")
        or os.environ.get("JUDGE_MODEL_B_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
    )


# ---------------------------------------------------------------------------
# API-based judge execution (production path)
# ---------------------------------------------------------------------------

def _load_api_judge_config(judge_letter: str) -> APIJudgeConfig:
    """Load API judge configuration from environment variables.

    Expected env vars:
        JUDGE_MODEL_A / JUDGE_MODEL_B         — model name
        JUDGE_MODEL_A_API_KEY / JUDGE_MODEL_B_API_KEY — API key
        JUDGE_MODEL_A_BASE_URL / JUDGE_MODEL_B_BASE_URL — API base URL (optional)
        JUDGE_MODEL_A_TEMPERATURE / JUDGE_MODEL_B_TEMPERATURE — temperature (optional)

    Falls back to OPENAI_API_KEY if judge-specific key is not set.
    """
    prefix = f"JUDGE_MODEL_{judge_letter}"
    model = os.environ.get(f"{prefix}", "")
    api_key = (
        os.environ.get(f"{prefix}_API_KEY")
        or os.environ.get("OPENAI_API_KEY", "")
    )
    base_url = os.environ.get(f"{prefix}_BASE_URL", "")
    temp_str = os.environ.get(f"{prefix}_TEMPERATURE", "0.2")
    try:
        temperature = float(temp_str)
    except ValueError:
        temperature = 0.2

    if not model:
        raise JudgeValidationError(
            f"JUDGE_MODEL_{judge_letter} not configured — "
            f"set env var to enable real judge"
        )
    if not api_key:
        raise JudgeValidationError(
            f"No API key for JUDGE_MODEL_{judge_letter} — "
            f"set {prefix}_API_KEY or OPENAI_API_KEY"
        )

    template_path = (
        Path(__file__).resolve().parent.parent
        / "evals/research/judge-prompt-template.md"
    )
    template = (
        template_path.read_text(encoding="utf-8") if template_path.exists() else ""
    )
    system_prompt = _extract_system_prompt(template)
    user_template = _extract_user_template(template)

    return APIJudgeConfig(
        judge_id=f"judge-{judge_letter.lower()}",
        model=model,
        api_key=api_key,
        base_url=base_url,
        system_prompt=system_prompt,
        user_template=user_template,
        temperature=temperature,
    )


def _call_judge_api(
    config: APIJudgeConfig, case: dict[str, Any], cutoff_at: str
) -> JudgeOutput:
    """Make a single isolated LLM API call for one judge.

    Each call is an independent HTTP request — no shared state between judges.
    """
    from openai import OpenAI

    blind = make_blind_packet(case)
    case_id = str(blind.get("id", "unknown"))

    # Build user prompt from template
    user_prompt = config.user_template.replace("{case_id}", case_id)
    user_prompt = user_prompt.replace("{cutoff_at}", cutoff_at)
    user_prompt = user_prompt.replace(
        "{blind_artifact_json}", json.dumps(blind, ensure_ascii=False, indent=2)
    )
    user_prompt = user_prompt.replace("{evidence_items}", _format_evidence(blind))
    user_prompt = user_prompt.replace("{judge_id}", config.judge_id)

    client_kwargs: dict[str, Any] = {"api_key": config.api_key}
    if config.base_url:
        client_kwargs["base_url"] = config.base_url

    client = OpenAI(**client_kwargs)

    response = client.chat.completions.create(
        model=config.model,
        messages=[
            {"role": "system", "content": config.system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=config.temperature,
        max_tokens=1024,
    )

    raw_text = response.choices[0].message.content or ""
    # Strip markdown code fences if present
    raw_text = raw_text.strip()
    if raw_text.startswith("```"):
        lines = raw_text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        raw_text = "\n".join(lines)

    raw = json.loads(raw_text)
    session_id = f"{config.model}:{response.id}" if response.id else config.model

    output = validate_judge_output(raw, case_id, config.judge_id)
    # Attach provider session info as raw_response metadata
    return JudgeOutput(
        case_id=output.case_id,
        judge_id=output.judge_id,
        label=output.label,
        confidence=output.confidence,
        material_evidence_ids=output.material_evidence_ids,
        rationale=output.rationale,
        raw_response=json.dumps(
            {
                **raw,
                "_provider": config.model,
                "_api_response_id": response.id,
                "_session_id": session_id,
                "_timestamp": time.time(),
            },
            ensure_ascii=False,
        ),
    )


def run_dual_judge_via_api(
    case: dict[str, Any],
    cutoff_at: str,
    config_a: APIJudgeConfig | None = None,
    config_b: APIJudgeConfig | None = None,
) -> DualJudgeResult:
    """Run dual-judge pipeline using real LLM API calls.

    Each judge is an independent HTTP request to an LLM provider.
    No shared state between judges — full isolation.

    Raises JudgeValidationError if models are not configured.
    """
    if config_a is None:
        config_a = _load_api_judge_config("A")
    if config_b is None:
        config_b = _load_api_judge_config("B")

    if config_a.judge_id == config_b.judge_id:
        raise ValueError("judges must have distinct IDs for independence")

    errors: list[str] = []
    decisions: list[JudgeOutput] = []

    for config in (config_a, config_b):
        try:
            output = _call_judge_api(config, case, cutoff_at)
            decisions.append(output)
        except (JudgeValidationError, Exception) as exc:
            errors.append(f"{config.judge_id}: {exc}")

    if len(decisions) < 2:
        return DualJudgeResult(
            case_id=case.get("id", "unknown"),
            decisions=tuple(decisions),
            silver=[],
            review=[],
            errors=tuple(errors),
        )

    judge_decisions: list[JudgeDecision] = [
        JudgeDecision(
            case_id=d.case_id,
            judge_id=d.judge_id,
            label=d.label,
            confidence=d.confidence,
            material_evidence_ids=d.material_evidence_ids,
            rationale=d.rationale,
        )
        for d in decisions
    ]

    silver, review = adjudicate_silver(judge_decisions)
    return DualJudgeResult(
        case_id=decisions[0].case_id,
        decisions=tuple(decisions),
        silver=silver,
        review=review,
        errors=tuple(errors),
    )


def persist_judge_results(
    case_id: str,
    result: DualJudgeResult,
    output_dir: str | Path = "data/research-bench/judges",
) -> list[Path]:
    """Persist validated judge outputs to disk.

    Returns list of written file paths. Creates directory if needed.
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    timestamp = int(time.time())
    paths: list[Path] = []
    for decision in result.decisions:
        filename = f"{case_id}_{decision.judge_id}_{timestamp}.json"
        path = out / filename
        path.write_text(decision.raw_response, encoding="utf-8")
        paths.append(path)
    return paths


# ---------------------------------------------------------------------------
# Auto-detecting entry point
# ---------------------------------------------------------------------------

def run_dual_judge_auto(
    case: dict[str, Any],
    cutoff_at: str,
) -> DualJudgeResult:
    """Auto-detect execution mode.

    If JUDGE_MODEL_A/B environment variables are configured with API keys,
    runs real LLM calls via ``run_dual_judge_via_api()``.
    Otherwise, fails closed with a clear diagnostic — no placeholder output.
    """
    if not _judge_models_configured():
        return DualJudgeResult(
            case_id=case.get("id", "unknown"),
            decisions=(),
            silver=[],
            review=[],
            errors=("JUDGE_MODELS_NOT_CONFIGURED",),
        )
    return run_dual_judge_via_api(case, cutoff_at)


# ---------------------------------------------------------------------------
# Legacy subprocess-based judge (delegates to API when configured)
# ---------------------------------------------------------------------------

def load_default_configs() -> tuple[JudgeConfig, JudgeConfig]:
    """Return default judge configurations using model diversity."""
    template_path = (
        Path(__file__).resolve().parent.parent
        / "evals/research/judge-prompt-template.md"
    )
    template = template_path.read_text(encoding="utf-8") if template_path.exists() else ""

    system_prompt = _extract_system_prompt(template)
    user_template = _extract_user_template(template)

    judge_a = JudgeConfig(
        judge_id="judge-a",
        model=os.environ.get("JUDGE_MODEL_A", "openai/gpt-4o-mini"),
        system_prompt=system_prompt,
        user_template=user_template,
    )
    judge_b = JudgeConfig(
        judge_id="judge-b",
        model=os.environ.get("JUDGE_MODEL_B", "anthropic/claude-3.5-sonnet"),
        system_prompt=system_prompt,
        user_template=user_template,
    )
    return judge_a, judge_b


def validate_judge_output(
    raw: dict[str, Any], expected_case_id: str, judge_id: str
) -> JudgeOutput:
    """Validate and normalize a single judge's JSON output."""
    if not isinstance(raw, dict):
        raise JudgeValidationError(f"judge {judge_id}: output must be a JSON object")

    case_id = raw.get("case_id", "")
    if case_id != expected_case_id:
        raise JudgeValidationError(
            f"judge {judge_id}: case_id mismatch: expected {expected_case_id!r}, got {case_id!r}"
        )

    label = str(raw.get("label", "")).upper().strip()
    if label not in VALID_LABELS:
        raise JudgeValidationError(
            f"judge {judge_id}: invalid label {label!r}; must be one of {VALID_LABELS}"
        )

    confidence = raw.get("confidence")
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        raise JudgeValidationError(
            f"judge {judge_id}: confidence must be a number, got {confidence!r}"
        )
    if not 0.0 <= confidence <= 1.0:
        raise JudgeValidationError(
            f"judge {judge_id}: confidence must be in [0, 1], got {confidence}"
        )

    evidence_ids_raw = raw.get("material_evidence_ids", [])
    if not isinstance(evidence_ids_raw, list):
        raise JudgeValidationError(
            f"judge {judge_id}: material_evidence_ids must be a list"
        )
    evidence_ids = tuple(str(item) for item in evidence_ids_raw)

    rationale = str(raw.get("rationale", ""))

    return JudgeOutput(
        case_id=case_id,
        judge_id=judge_id,
        label=label,
        confidence=confidence,
        material_evidence_ids=evidence_ids,
        rationale=rationale,
        raw_response=json.dumps(raw, ensure_ascii=False),
    )


def run_judge_via_subprocess(
    config: JudgeConfig,
    case: dict[str, Any],
    cutoff_at: str,
) -> JudgeOutput:
    """Run a judge using a subprocess for isolation.

    The subprocess receives the blind packet and returns JSON.
    If JUDGE_MODEL env vars are configured, the subprocess makes real API calls.
    Otherwise, it fails closed.
    """
    blind = make_blind_packet(case)
    user_prompt = config.user_template.replace(
        "{case_id}", blind.get("id", "unknown")
    )
    user_prompt = user_prompt.replace("{cutoff_at}", cutoff_at)
    user_prompt = user_prompt.replace(
        "{blind_artifact_json}", json.dumps(blind, ensure_ascii=False, indent=2)
    )
    user_prompt = user_prompt.replace("{evidence_items}", _format_evidence(blind))
    user_prompt = user_prompt.replace("{judge_id}", config.judge_id)

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False, encoding="utf-8"
    ) as f:
        json.dump(
            {
                "system_prompt": config.system_prompt,
                "user_prompt": user_prompt,
                "model": config.model,
                "judge_id": config.judge_id,
            },
            f,
            ensure_ascii=False,
        )
        prompt_path = f.name

    try:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                _JUDGE_SUBPROCESS_SCRIPT,
                prompt_path,
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise JudgeValidationError(
                f"judge {config.judge_id} subprocess failed: {result.stderr[:500]}"
            )
        try:
            raw = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise JudgeValidationError(
                f"judge {config.judge_id}: invalid JSON output: {exc}"
            ) from exc
        return validate_judge_output(
            raw, blind.get("id", "unknown"), config.judge_id
        )
    finally:
        Path(prompt_path).unlink(missing_ok=True)


def run_dual_judge(
    case: dict[str, Any],
    cutoff_at: str,
    judge_a: JudgeConfig | None = None,
    judge_b: JudgeConfig | None = None,
) -> DualJudgeResult:
    """Run the full dual-judge pipeline on a single case.

    1. Create blind packet (strips hindsight)
    2. Send to two isolated judges via subprocess
    3. Validate outputs
    4. Adjudicate: agreement + high confidence → Silver, else → human review
    """
    if judge_a is None or judge_b is None:
        default_a, default_b = load_default_configs()
        judge_a = judge_a or default_a
        judge_b = judge_b or default_b

    if judge_a.judge_id == judge_b.judge_id:
        raise ValueError("judges must have distinct IDs for independence")

    errors: list[str] = []
    decisions: list[JudgeOutput] = []

    for config in (judge_a, judge_b):
        try:
            output = run_judge_via_subprocess(config, case, cutoff_at)
            decisions.append(output)
        except (JudgeValidationError, Exception) as exc:
            errors.append(f"{config.judge_id}: {exc}")

    if len(decisions) < 2:
        return DualJudgeResult(
            case_id=case.get("id", "unknown"),
            decisions=tuple(decisions),
            silver=[],
            review=[],
            errors=tuple(errors),
        )

    judge_decisions: list[JudgeDecision] = [
        JudgeDecision(
            case_id=d.case_id,
            judge_id=d.judge_id,
            label=d.label,
            confidence=d.confidence,
            material_evidence_ids=d.material_evidence_ids,
            rationale=d.rationale,
        )
        for d in decisions
    ]

    silver, review = adjudicate_silver(judge_decisions)
    return DualJudgeResult(
        case_id=decisions[0].case_id,
        decisions=tuple(decisions),
        silver=silver,
        review=review,
        errors=tuple(errors),
    )


def run_dual_judge_offline(
    case: dict[str, Any],
    judge_a_output: dict[str, Any],
    judge_b_output: dict[str, Any],
) -> DualJudgeResult:
    """Adjudicate pre-collected judge outputs without subprocess calls.

    Useful for testing and when judge models are called via different infrastructure.
    """
    case_id = case.get("id", "unknown")
    errors: list[str] = []
    decisions: list[JudgeOutput] = []

    for raw, judge_id in ((judge_a_output, "judge-a"), (judge_b_output, "judge-b")):
        try:
            decisions.append(validate_judge_output(raw, case_id, judge_id))
        except JudgeValidationError as exc:
            errors.append(str(exc))

    if len(decisions) < 2:
        return DualJudgeResult(
            case_id=case_id,
            decisions=tuple(decisions),
            silver=[],
            review=[],
            errors=tuple(errors),
        )

    judge_decisions: list[JudgeDecision] = [
        JudgeDecision(
            case_id=d.case_id,
            judge_id=d.judge_id,
            label=d.label,
            confidence=d.confidence,
            material_evidence_ids=d.material_evidence_ids,
            rationale=d.rationale,
        )
        for d in decisions
    ]

    silver, review = adjudicate_silver(judge_decisions)
    return DualJudgeResult(
        case_id=case_id,
        decisions=tuple(decisions),
        silver=silver,
        review=review,
        errors=tuple(errors),
    )


# ---------------------------------------------------------------------------
# Template helpers
# ---------------------------------------------------------------------------

def _extract_system_prompt(template: str) -> str:
    """Extract the system prompt section from the template."""
    marker = "## System Prompt"
    start = template.find(marker)
    if start < 0:
        return ""
    start += len(marker)
    end_markers = ["## User Prompt Template", "## Output Schema", "## Confidence"]
    end = len(template)
    for marker2 in end_markers:
        pos = template.find(marker2, start)
        if pos > 0:
            end = min(end, pos)
    return template[start:end].strip()


def _extract_user_template(template: str) -> str:
    """Extract the user prompt template from the template file."""
    marker = "```text\n## Blind Research Packet"
    start = template.find(marker)
    if start < 0:
        return ""
    start += len("```text\n")
    end = template.find("```", start)
    if end < 0:
        end = len(template)
    return template[start:end].strip()


def _format_evidence(blind: dict[str, Any]) -> str:
    evidence = blind.get("evidence", [])
    if not isinstance(evidence, list):
        return "(no evidence items)"
    lines: list[str] = []
    for i, item in enumerate(evidence, 1):
        if not isinstance(item, dict):
            continue
        lines.append(
            f"[{i}] {item.get('claim', 'N/A')} "
            f"(Source: {item.get('source_name', 'N/A')}, "
            f"URL: {item.get('source_url', 'N/A')}, "
            f"Published: {item.get('published_at', 'N/A')})"
        )
    return "\n".join(lines) if lines else "(no evidence items)"


# ---------------------------------------------------------------------------
# Subprocess script — makes real API calls when configured, fails closed otherwise
# ---------------------------------------------------------------------------

_JUDGE_SUBPROCESS_SCRIPT = '''
import json, sys, os, time

prompt_path = sys.argv[1]
with open(prompt_path) as f:
    config = json.load(f)

judge_id = config.get("judge_id", "unknown")
# Extract letter from judge_id (e.g. "judge-a" -> "A")
letter = judge_id[-1].upper() if judge_id else "A"

api_key = (
    os.environ.get(f"JUDGE_MODEL_{letter}_API_KEY")
    or os.environ.get("OPENAI_API_KEY")
)
model_env = os.environ.get(f"JUDGE_MODEL_{letter}")
base_url = os.environ.get(f"JUDGE_MODEL_{letter}_BASE_URL", "")

if api_key and model_env:
    try:
        from openai import OpenAI
        client_kwargs = {"api_key": api_key}
        if base_url:
            client_kwargs["base_url"] = base_url
        client = OpenAI(**client_kwargs)
        resp = client.chat.completions.create(
            model=model_env,
            messages=[
                {"role": "system", "content": config.get("system_prompt", "")},
                {"role": "user", "content": config.get("user_prompt", "")},
            ],
            temperature=float(os.environ.get(f"JUDGE_MODEL_{letter}_TEMPERATURE", "0.2")),
            max_tokens=1024,
        )
        raw_text = resp.choices[0].message.content or ""
        raw_text = raw_text.strip()
        if raw_text.startswith("```"):
            lines = raw_text.split("\\n")
            lines = [l for l in lines if not l.strip().startswith("```")]
            raw_text = "\\n".join(lines)
        output = json.loads(raw_text)
        output["_provider"] = model_env
        output["_api_response_id"] = resp.id
        output["_timestamp"] = time.time()
        print(json.dumps(output))
        sys.exit(0)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)

# Fail-closed: no placeholder output
print(json.dumps({"error": "JUDGE_MODELS_NOT_CONFIGURED"}), file=sys.stderr)
sys.exit(1)
'''
