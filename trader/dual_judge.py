"""Dual-judge orchestration for ResearchBench.

Sends the same blind packet to two isolated judges, validates output,
and adjudicates results into Silver vs human-review queue.

Judges are isolated: each receives only the blind packet and cannot see
the other's output. Model diversity is preferred when available.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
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
    """Configuration for a single judge."""

    judge_id: str
    model: str
    system_prompt: str
    user_template: str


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


def load_default_configs() -> tuple[JudgeConfig, JudgeConfig]:
    """Return default judge configurations using model diversity."""
    template_path = Path(__file__).resolve().parent.parent / "evals/research/judge-prompt-template.md"
    template = template_path.read_text(encoding="utf-8") if template_path.exists() else ""

    system_prompt = _extract_system_prompt(template)
    user_template = _extract_user_template(template)

    judge_a = JudgeConfig(
        judge_id="judge-a",
        model="openai/gpt-4o-mini",
        system_prompt=system_prompt,
        user_template=user_template,
    )
    judge_b = JudgeConfig(
        judge_id="judge-b",
        model="anthropic/claude-3.5-sonnet",
        system_prompt=system_prompt,
        user_template=user_template,
    )
    return judge_a, judge_b


def validate_judge_output(raw: dict[str, Any], expected_case_id: str, judge_id: str) -> JudgeOutput:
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
    This wrapper ensures the judge cannot see other judges' output.
    """
    blind = make_blind_packet(case)
    user_prompt = config.user_template.replace("{case_id}", blind.get("id", "unknown"))
    user_prompt = user_prompt.replace("{cutoff_at}", cutoff_at)
    user_prompt = user_prompt.replace(
        "{blind_artifact_json}", json.dumps(blind, ensure_ascii=False, indent=2)
    )
    user_prompt = user_prompt.replace("{evidence_items}", _format_evidence(blind))
    user_prompt = user_prompt.replace("{judge_id}", config.judge_id)

    # Write prompt to a temp file for the subprocess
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
        raw = json.loads(result.stdout)
        return validate_judge_output(raw, blind.get("id", "unknown"), config.judge_id)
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
    2. Send to two isolated judges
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


# Subprocess script for isolated judge execution
_JUDGE_SUBPROCESS_SCRIPT = '''
import json, sys, os

prompt_path = sys.argv[1]
with open(prompt_path) as f:
    config = json.load(f)

# In production, this would call an LLM API.
# For now, output a placeholder that validates the pipeline.
# Real implementation calls: openai.chat.completions.create(model=config["model"], ...)
# or anthropic.messages.create(...)

# Echo back a valid structure for pipeline testing.
# Real judge implementations replace this with actual model calls.
case_id = "unknown"
# Try to extract case_id from user prompt
for line in config.get("user_prompt", "").split("\\n"):
    if line.startswith("Case ID:"):
        case_id = line.split(":", 1)[1].strip()
        break

output = {
    "case_id": case_id,
    "judge_id": config.get("judge_id", "unknown"),
    "label": "WATCH",
    "confidence": 0.5,
    "material_evidence_ids": [],
    "rationale": "Placeholder judge — no LLM API configured.",
}
print(json.dumps(output))
'''
