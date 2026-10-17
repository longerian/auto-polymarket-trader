"""Dual-judge orchestration helpers for ResearchBench.

This module provides **deterministic** helpers only:

- **Blind packet preparation**: strips hindsight fields from research artifacts.
- **Judge output validation**: schema, enum, confidence range, no-hindsight checks.
- **Adjudication**: agreement + confidence → Silver, else → human-review queue.
- **Persistence**: write validated judge outputs to runtime-only directories.

Model execution and sub-agent orchestration are **owned by OpenClaw**, not this
module.  OpenClaw spawns two isolated judge sessions, each receiving the same
blind packet, and their JSON outputs are passed into ``run_dual_judge_offline()``
for deterministic adjudication.

Architecture boundary:

::

    OpenClaw main orchestration
      -> spawn isolated Judge A subagent/session
      -> spawn isolated Judge B subagent/session
      -> each receives the same blind packet only
      -> each returns structured JSON independently
      -> persist both outputs under runtime-only data/research-bench/judges/
      -> Python validates schema/no-hindsight constraints
      -> Python deterministically adjudicates Silver vs human-review

This module must NOT become a second LLM runtime/provider layer.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trader.research_bench import (
    JudgeDecision,
    adjudicate_silver,
    make_blind_packet,
    parse_judges,
)

VALID_LABELS = {"CLEAR", "WATCH", "VETO"}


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
# Blind packet preparation
# ---------------------------------------------------------------------------

def prepare_blind_packet(case: dict[str, Any], cutoff_at: str | None = None) -> dict[str, Any]:
    """Create a hindsight-free blind packet from a research artifact.

    Delegates to ``research_bench.make_blind_packet`` which:
    - Filters post-cutoff evidence
    - Strips hindsight fields (final_score, realized_pnl, closing_price, etc.)
    - Applies a whitelist of judge-approved research fields
    - Assigns deterministic evidence IDs
    """
    return make_blind_packet(case, cutoff_at=cutoff_at)


# ---------------------------------------------------------------------------
# Judge output validation
# ---------------------------------------------------------------------------

# Hindsight keys that must never appear in a judge's output
_FORBIDDEN_HINTSIGHT_KEYS = frozenset({
    "final_score",
    "realized_pnl",
    "closing_price",
    "actual_result",
    "outcome",
    "settlement",
    "resolution",
})


def validate_judge_output(
    raw: dict[str, Any], expected_case_id: str, judge_id: str,
    valid_evidence_ids: frozenset[str] | None = None,
    expected_packet_digest: str | None = None,
) -> JudgeOutput:
    """Validate and normalize a single judge's JSON output.

    Checks:
    - ``raw`` is a dict
    - ``case_id`` matches expected value
    - ``label`` is one of CLEAR / WATCH / VETO
    - ``confidence`` is a float in [0, 1]
    - ``material_evidence_ids`` is a list of strings
    - If ``valid_evidence_ids`` provided, all referenced IDs must exist in the set
    - ``rationale`` is a string
    - No hindsight keys leak into the output
    """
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

    # Issue #432: judges structurally truncated long IDs mid-string with a
    # literal ellipsis.  Surface this failure mode explicitly so drift
    # journals and error summaries name it.
    ellipsis_ids = [eid for eid in evidence_ids if "…" in eid or "..." in eid]
    if ellipsis_ids:
        raise JudgeValidationError(
            f"judge {judge_id}: material_evidence_ids contain truncated IDs "
            f"(ellipsis inserted mid-ID; Issue #432): {ellipsis_ids}"
        )

    # Validate evidence IDs are grounded in the blind packet
    if valid_evidence_ids is not None:
        ungrounded = [eid for eid in evidence_ids if eid not in valid_evidence_ids]
        if ungrounded:
            raise JudgeValidationError(
                f"judge {judge_id}: material_evidence_ids contain unknown IDs: {ungrounded}"
            )

    rationale = str(raw.get("rationale", ""))

    # Packet relay digest echo (Issue #195): when an expected digest is
    # supplied (finalize path), the judge must echo the digest embedded in
    # the packet it actually received.  A mismatch means the orchestrator's
    # attachment transcription corrupted/spliced the packet → fail-closed
    # UNJUDGEABLE so the case stays retryable with a fresh relay.
    if expected_packet_digest is not None:
        echoed = str(raw.get("packet_digest", ""))
        if not echoed:
            raise JudgeValidationError(
                f"judge {judge_id}: PACKET_RELAY_DIGEST_MISSING: output lacks "
                "packet_digest echo; cannot verify blind packet relay integrity"
            )
        if echoed != expected_packet_digest:
            raise JudgeValidationError(
                f"judge {judge_id}: PACKET_RELAY_DIGEST_MISMATCH: echoed "
                f"{echoed!r} != expected {expected_packet_digest!r}; blind "
                "packet was corrupted in transit (spawn attachment relay)"
            )

    # No-hindsight constraint: check for forbidden keys
    leaked = _FORBIDDEN_HINTSIGHT_KEYS.intersection(raw.keys())
    if leaked:
        raise JudgeValidationError(
            f"judge {judge_id}: hindsight keys leaked in output: {leaked}"
        )

    return JudgeOutput(
        case_id=case_id,
        judge_id=judge_id,
        label=label,
        confidence=confidence,
        material_evidence_ids=evidence_ids,
        rationale=rationale,
        raw_response=json.dumps(raw, ensure_ascii=False),
    )


# ---------------------------------------------------------------------------
# Deterministic adjudication
# ---------------------------------------------------------------------------

def adjudicate(
    judge_a_output: JudgeOutput,
    judge_b_output: JudgeOutput,
    *,
    min_confidence: float = 0.75,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Adjudicate two validated judge outputs into Silver vs human-review.

    Returns (silver_list, review_list).
    """
    if judge_a_output.judge_id == judge_b_output.judge_id:
        raise ValueError("judges must have distinct IDs for independence")

    decisions = [
        JudgeDecision(
            case_id=judge_a_output.case_id,
            judge_id=judge_a_output.judge_id,
            label=judge_a_output.label,
            confidence=judge_a_output.confidence,
            material_evidence_ids=judge_a_output.material_evidence_ids,
            rationale=judge_a_output.rationale,
        ),
        JudgeDecision(
            case_id=judge_b_output.case_id,
            judge_id=judge_b_output.judge_id,
            label=judge_b_output.label,
            confidence=judge_b_output.confidence,
            material_evidence_ids=judge_b_output.material_evidence_ids,
            rationale=judge_b_output.rationale,
        ),
    ]
    return adjudicate_silver(decisions, min_confidence=min_confidence)


# ---------------------------------------------------------------------------
# Issue #432: valid evidence-ID set construction (short IDs + legacy compat)
# ---------------------------------------------------------------------------

def collect_valid_evidence_ids(blind: dict[str, Any]) -> frozenset[str]:
    """Return all evidence IDs a judge may legitimately reference.

    Issue #432: blind packets now carry short IDs (``evidence-{index}``).
    Legacy packets/transcripts produced before the fix used long slug IDs
    (``evidence-{index}-{source_name_slug}``); both forms are accepted so
    historical transcripts still validate when finalize recomputes the
    packet with the new ID scheme.
    """
    valid: set[str] = set()
    for index, item in enumerate(blind.get("evidence", []) or []):
        if not isinstance(item, dict):
            continue
        eid = item.get("evidence_id")
        if eid:
            valid.add(str(eid))
        full_id = item.get("evidence_full_id")
        if full_id:
            valid.add(str(full_id))
        # No recompute fallback: reconstructing legacy IDs from the filtered
        # list mis-indexes (raw enumerate vs post-filter index) and can
        # fabricate IDs that never existed (review P2, Issue #432).
        # Legacy packets carry their long-form ID directly in evidence_id.
    return frozenset(valid)


def run_dual_judge_offline(
    case: dict[str, Any],
    judge_a_output: dict[str, Any],
    judge_b_output: dict[str, Any],
    judge_a_id: str = "judge-a",
    judge_b_id: str = "judge-b",
    cutoff_at: str | None = None,
    require_structural_pass: bool = True,
    expected_packet_digest: str | None = None,
) -> DualJudgeResult:
    """Adjudicate pre-collected judge outputs.

    This is the **sole entry point** for the Python side.  OpenClaw is
    responsible for producing ``judge_a_output`` and ``judge_b_output``
    via two independent isolated sub-agent sessions.

    The function validates both outputs, checks no-hindsight constraints,
    enforces judge independence (distinct IDs), and adjudicates.

    **Judge identity binding**: ``judge_a_id`` and ``judge_b_id`` (external
    parameters) override any ``judge_id`` field in the model output.  The
    model cannot self-assign a judge_id.

    **Cutoff propagation**: If ``cutoff_at`` is provided, it is propagated
    to ``prepare_blind_packet`` for evidence filtering. Otherwise, the
    case's ``cutoff_at`` or ``researched_at`` is used. If no cutoff can
    be determined, the result is ``UNJUDGEABLE`` (fail-closed).
    """
    case_id = case.get("id") or case.get("case_id", "unknown")
    errors: list[str] = []
    decisions: list[JudgeOutput] = []

    # Determine effective cutoff: explicit param > case field
    effective_cutoff = cutoff_at or case.get("cutoff_at") or case.get("researched_at")
    if not effective_cutoff:
        return DualJudgeResult(
            case_id=case_id,
            decisions=(),
            silver=[],
            review=[],
            errors=(
                "UNJUDGEABLE: no cutoff_at or researched_at available; "
                "cannot determine evidence filtering boundary",
            ),
        )

    # Build blind packet to derive valid evidence IDs
    try:
        blind = prepare_blind_packet(case, cutoff_at=effective_cutoff)
    except ValueError as exc:
        return DualJudgeResult(
            case_id=case_id,
            decisions=(),
            silver=[],
            review=[],
            errors=(f"UNJUDGEABLE: {exc}",),
        )
    # Use empty set (not None) when evidence is empty so that judges
    # cannot reference arbitrary IDs.
    valid_evidence_ids: frozenset[str]
    if blind.get("evidence"):
        valid_evidence_ids = collect_valid_evidence_ids(blind)
    else:
        # Issue #100 B: fail closed BEFORE model execution — no judge spawn
        # when retained blind evidence is zero. Enforced in deterministic
        # Python, not only in daily-review.md prose.
        return DualJudgeResult(
            case_id=case_id,
            decisions=(),
            silver=[],
            review=[],
            errors=(
                "UNJUDGEABLE: zero retained pre-cutoff evidence after blind "
                "filtering; refusing to spawn judges on an empty blind packet",
            ),
        )

    for raw, external_judge_id in (
        (judge_a_output, judge_a_id),
        (judge_b_output, judge_b_id),
    ):
        try:
            decisions.append(
                validate_judge_output(
                    raw, case_id, external_judge_id,
                    valid_evidence_ids=valid_evidence_ids,
                    expected_packet_digest=expected_packet_digest,
                )
            )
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

    # Enforce judge independence
    if decisions[0].judge_id == decisions[1].judge_id:
        return DualJudgeResult(
            case_id=case_id,
            decisions=tuple(decisions),
            silver=[],
            review=[],
            errors=("judges must have distinct IDs for independence",),
        )

    # ResearchBench structural gate: before Silver eligibility, the case
    # must pass deterministic structural checks.  A structurally invalid
    # case (e.g., insufficient evidence, bad ranking) is diverted to
    # review/invalid-case queue even if both judges agree with high
    # confidence.
    #
    # Production path uses **canonical ResearchBench thresholds**
    # (min_evidence=3, min_publishers=2, min_freshness_ratio=0.5).
    # Do not silently reduce these — threshold changes are Eval
    # governance and must be visible/versioned.
    structural_pass = True
    structural_checks: dict[str, bool] = {}
    if require_structural_pass:
        try:
            from trader.research_bench import grade_research_case
            # Build eval case with canonical ResearchBench thresholds
            eval_case = {
                "id": case_id,
                "cutoff_at": str(effective_cutoff),
                "max_evidence_age_hours": 168,
                "min_evidence": 3,
                "min_publishers": 2,
                "min_freshness_ratio": 0.5,
            }
            grade = grade_research_case(eval_case, blind)
            structural_pass = grade.passed
            structural_checks = grade.checks
        except Exception:
            # If structural check fails to run, fail-safe: no Silver
            structural_pass = False
            structural_checks = {"structural_check_error": False}

    silver, review = adjudicate(decisions[0], decisions[1])

    # Gate Silver: only promote if structural checks pass
    if silver and not structural_pass:
        # Divert to review/invalid-case queue
        for item in silver:
            item["review_reason"] = "structural_check_failed"
            item["structural_checks"] = structural_checks
        review.extend(silver)
        silver = []

    return DualJudgeResult(
        case_id=case_id,
        decisions=tuple(decisions),
        silver=silver,
        review=review,
        errors=tuple(errors),
    )


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def get_judge_template_version() -> str:
    """Extract the template version from the judge prompt template file.

    Falls back to '1' if the file or line is not found.
    """
    template_path = (
        Path(__file__).resolve().parent.parent
        / "evals/research/judge-prompt-template.md"
    )
    if not template_path.exists():
        return "1"
    for line in template_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("- **Template version**:"):
            return line.split(":", 1)[1].strip()
    return "1"


def load_adjudication_state(
    state_path: str | Path = "data/research-bench/adjudication-state.json",
) -> dict[str, dict[str, Any]]:
    """Load the adjudication completion state.

    Returns a dict mapping ``{case_id}_v{template_version}`` → state dict.
    A state dict with ``completed: True`` means the case is fully adjudicated
    and should not be re-judged.
    """
    path = Path(state_path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def mark_case_completed(
    case_id: str,
    template_version: str,
    result: DualJudgeResult,
    case_hash: str | None = None,
    state_path: str | Path = "data/research-bench/adjudication-state.json",
) -> None:
    """Mark a case as fully completed in the adjudication state.

    A case is ``completed`` only when:
    - Both judge outputs validated (``result.all_succeeded == True``)
    - Adjudication finished (Silver or review persisted)

    Partial/error runs are NOT marked completed, allowing retry.
    Raises ``ValueError`` if caller attempts to mark an unsuccessful result.
    """
    if not result.all_succeeded:
        raise ValueError(
            f"mark_case_completed: refusing to mark case {case_id!r} "
            f"completed with {len(result.errors)} error(s); "
            "only fully successful results can be completed"
        )
    # Issue #142: fail-closed on missing case_hash. A completed entry with
    # case_hash=None can never satisfy discovery's idempotency check
    # (stored hash must equal the recomputed hash), so the case would be
    # re-discovered as READY on every run and re-judged forever.
    if not case_hash:
        raise ValueError(
            f"mark_case_completed: refusing to mark case {case_id!r} "
            "completed without a case_hash; discovery idempotency requires "
            "the stored hash to match the recomputed hash (issue #142)"
        )
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = load_adjudication_state(path)
    key = f"{case_id}_v{template_version}"
    state[key] = {
        "completed": True,
        "all_succeeded": True,
        "silver_count": len(result.silver),
        "review_count": len(result.review),
        "error_count": 0,
        "case_hash": case_hash,
        "template_version": template_version,
        "completed_at": _now_iso(),
    }
    path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def is_case_completed(
    case_id: str,
    template_version: str,
    state_path: str | Path = "data/research-bench/adjudication-state.json",
) -> bool:
    """Check if a case is fully completed per adjudication state.

    A case is completed only if ``completed == True`` AND ``all_succeeded == True``.
    Entries with ``all_succeeded == False`` are stale/error results and
    must NOT be treated as completed.
    """
    state = load_adjudication_state(state_path)
    key = f"{case_id}_v{template_version}"
    entry = state.get(key)
    return (
        isinstance(entry, dict)
        and entry.get("completed") is True
        and entry.get("all_succeeded") is True
    )


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def persist_judge_results(
    case_id: str,
    result: DualJudgeResult,
    output_dir: str | Path = "data/research-bench/judges",
    template_version: str | None = None,
    provenance: dict[str, dict[str, str]] | None = None,
    *,
    require_provenance: bool = True,
) -> list[Path]:
    """Persist validated judge outputs to disk with deterministic filenames.

    Uses ``{case_id}_{judge_id}_v{template_version}.json`` naming (no timestamp)
    so re-running the same case+version overwrites instead of creating duplicates.

    Args:
        provenance: Optional dict mapping judge_id → {session_key, run_id, model}.
            These externally-bound fields are injected into each stored file
            to provide non-self-reported provenance.

    Returns list of written file paths. Creates directory if needed.
    """
    if template_version is None:
        template_version = get_judge_template_version()
    if provenance is None:
        provenance = {}
    # Validate provenance: for completed production judge runs, each judge
    # must have non-empty session_key, run_id, and model.
    if require_provenance and result.all_succeeded:
        for decision in result.decisions:
            prov = provenance.get(decision.judge_id, {})
            missing = [
                field for field in ("session_key", "run_id", "model")
                if not prov.get(field)
            ]
            if missing:
                raise ValueError(
                    f"persist_judge_results: judge {decision.judge_id} "
                    f"missing required provenance fields: {missing}"
                )
        # Enforce A/B session independence: the two judges must have
        # DIFFERENT session_key AND different run_id.  Same model is
        # allowed (e.g. both gpt-4o), but same child execution is not.
        judge_ids = [d.judge_id for d in result.decisions]
        if len(judge_ids) >= 2:
            prov_a = provenance.get(judge_ids[0], {})
            prov_b = provenance.get(judge_ids[1], {})
            session_a = prov_a.get("session_key", "")
            session_b = prov_b.get("session_key", "")
            run_a = prov_a.get("run_id", "")
            run_b = prov_b.get("run_id", "")
            if session_a and session_a == session_b:
                raise ValueError(
                    f"persist_judge_results: judges {judge_ids[0]!r} and "
                    f"{judge_ids[1]!r} share the same session_key "
                    f"{session_a!r} — A/B independence violated"
                )
            if run_a and run_a == run_b:
                raise ValueError(
                    f"persist_judge_results: judges {judge_ids[0]!r} and "
                    f"{judge_ids[1]!r} share the same run_id "
                    f"{run_a!r} — A/B independence violated"
                )
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for decision in result.decisions:
        filename = f"{case_id}_{decision.judge_id}_v{template_version}.json"
        path = out / filename
        # Inject template version into stored output
        stored = json.loads(decision.raw_response)
        stored["judge_template_version"] = template_version
        # Inject externally-bound provenance (not model self-reported)
        judge_provenance = provenance.get(decision.judge_id, {})
        stored["provenance"] = {
            "session_key": judge_provenance.get("session_key", ""),
            "run_id": judge_provenance.get("run_id", ""),
            "model": judge_provenance.get("model", ""),
        }
        path.write_text(
            json.dumps(stored, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def persist_adjudication(
    case_id: str,
    result: DualJudgeResult,
    output_dir: str | Path = "data/research-bench",
    template_version: str | None = None,
) -> tuple[Path | None, Path | None]:
    """Persist Silver and human-review results with deterministic filenames.

    Uses ``{case_id}_v{template_version}.json`` naming (no timestamp).

    Returns (silver_path, review_path). None if the list is empty.
    """
    if template_version is None:
        template_version = get_judge_template_version()
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    silver_path = None
    review_path = None

    if result.silver:
        silver_path = out / "silver" / f"{case_id}_v{template_version}.json"
        silver_path.parent.mkdir(parents=True, exist_ok=True)
        silver_path.write_text(
            json.dumps(result.silver, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    if result.review:
        review_path = out / "review" / f"{case_id}_v{template_version}.json"
        review_path.parent.mkdir(parents=True, exist_ok=True)
        review_path.write_text(
            json.dumps(result.review, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return silver_path, review_path


# ---------------------------------------------------------------------------
# Template helpers (for reference / prompt construction by OpenClaw)
# ---------------------------------------------------------------------------

def load_judge_template() -> str:
    """Load the versioned judge prompt template.

    OpenClaw uses this template to construct prompts for isolated judge
    sub-agents.  Python does not call any model — it only provides the
    template for reference.
    """
    template_path = (
        Path(__file__).resolve().parent.parent
        / "evals/research/judge-prompt-template.md"
    )
    if not template_path.exists():
        raise FileNotFoundError(f"Judge template not found: {template_path}")
    return template_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Blind packet structural integrity gate (2026-09-12 #evolve 刷屏事故)
# ---------------------------------------------------------------------------

# Packet relay digest anchor (Issue #195): header line embedded in every
# formatted blind packet; judges must echo the value back in their output
# JSON so finalize can verify the relay chain (orchestrator attachment
# transcription) was lossless.
PACKET_DIGEST_FIELD = "**Packet Digest:**"
_PACKET_DIGEST_LINE_PREFIX = PACKET_DIGEST_FIELD + " "


def compute_blind_packet_digest(blind: dict[str, Any]) -> str:
    """Deterministic sha256 digest over the blind JSON payload.

    Computed over ``json.dumps(blind, ensure_ascii=False, indent=2)`` — the
    exact serialization embedded in the packet's ```json block — so the
    digest is a pure function of the hindsight-stripped payload.

    Known limitation (independent review P2-2, Issue #195): the digest echo
    verifies that the packet HEADER line survived the relay intact.  It
    catches the observed corruption family (truncation/splicing/header
    loss) but does NOT prove the packet BODY was relayed byte-perfect — a
    hypothetical relay that damages only the body while preserving the
    header line would still pass.  Cheap body anchors (e.g. judge-echoed
    evidence count) can be layered on later if #142 incidents recur.
    """
    payload = json.dumps(blind, ensure_ascii=False, indent=2)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def extract_packet_digest(blind_md: str) -> str | None:
    """Extract the packet digest token from a formatted blind packet.

    Returns ``sha256:<64-hex>`` or ``None`` when the line is absent or
    malformed.  Tolerates surrounding markdown; strict on token shape.
    """
    for line in blind_md.splitlines():
        stripped = line.strip()
        if stripped.startswith(_PACKET_DIGEST_LINE_PREFIX):
            token = stripped[len(_PACKET_DIGEST_LINE_PREFIX):].strip()
            if (
                token.startswith("sha256:")
                and len(token) == len("sha256:") + 64
                and all(c in "0123456789abcdef" for c in token[len("sha256:"):])
            ):
                return token
            return None
    return None

def validate_blind_packet_md(
    blind_md: str,
    *,
    case_id: str,
    judge_id: str,
    cutoff_at: str,
) -> None:
    """Fail-closed structural integrity gate for a formatted blind packet.

    Detects the corruption family observed on 2026-09-12 (#evolve spam
    incident): multi-document concatenation (several conflicting versions of
    the same packet spliced together), header truncation, and unbalanced
    code fences.  A corrupted packet must NEVER be spawned to a judge —
    judges locked into reading garbage degenerate into loops and leak
    transcripts into delivery channels.

    Raises ``ValueError`` with a stable reason prefix on any violation.
    """
    reasons: list[str] = []

    if blind_md.count("## Blind Research Packet") != 1:
        reasons.append(
            "MULTI_OR_MISSING_PACKET_HEADER: "
            f"expected exactly 1 '## Blind Research Packet', "
            f"found {blind_md.count('## Blind Research Packet')}"
        )

    for field, expected in (
        ("**Case ID:**", case_id),
        ("**Judge ID:**", judge_id),
        ("**Cutoff Time:**", cutoff_at),
    ):
        occurrences = blind_md.count(field)
        if occurrences != 1:
            reasons.append(
                f"FIELD_COUNT_MISMATCH: '{field}' appears {occurrences} times "
                f"(expected 1)"
            )
        elif f"{field} {expected}" not in blind_md:
            reasons.append(f"FIELD_VALUE_MISMATCH: '{field}' value != {expected}")

    fence_count = blind_md.count("```")
    if fence_count % 2 != 0:
        reasons.append(
            f"UNBALANCED_CODE_FENCES: found {fence_count} fence markers "
            "(truncated/malformed JSON block)"
        )

    # Packet relay digest anchor (Issue #195): the digest line must appear
    # exactly once and be well-formed.  A spliced/concatenated packet either
    # duplicates the line or mangles its value.
    digest_occurrences = blind_md.count(PACKET_DIGEST_FIELD)
    if digest_occurrences != 1:
        reasons.append(
            f"PACKET_DIGEST_COUNT_MISMATCH: '{PACKET_DIGEST_FIELD}' appears "
            f"{digest_occurrences} times (expected 1)"
        )
    else:
        digest_value = extract_packet_digest(blind_md)
        if digest_value is None:
            reasons.append(
                "PACKET_DIGEST_MALFORMED: digest line present but value is "
                "not a well-formed sha256:<64-hex> token"
            )

    if reasons:
        raise ValueError("UNJUDGEABLE_PACKET_INTEGRITY: " + "; ".join(reasons))


def format_blind_packet_for_prompt(
    case: dict[str, Any], cutoff_at: str, judge_id: str
) -> str:
    """Format a blind packet into the user-prompt portion for a judge.

    OpenClaw can use this to build the message sent to an isolated judge
    sub-agent.  Returns a formatted string.

    The ``cutoff_at`` parameter is propagated to ``prepare_blind_packet``
    for evidence filtering.
    """
    blind = prepare_blind_packet(case, cutoff_at=cutoff_at)
    case_id = blind.get("id", "unknown")
    # Issue #195: relay-chain digest anchor.  Computed over the exact JSON
    # payload below; echoed back by the judge and re-verified in finalize.
    packet_digest = compute_blind_packet_digest(blind)

    evidence_lines: list[str] = []
    for i, item in enumerate(blind.get("evidence", []), 1):
        if not isinstance(item, dict):
            continue
        evidence_lines.append(
            f"[{i}] {item.get('claim', 'N/A')} "
            f"(Source: {item.get('source_name', 'N/A')}, "
            f"URL: {item.get('source_url', 'N/A')}, "
            f"Published: {item.get('published_at', 'N/A')})"
        )
    evidence_str = "\n".join(evidence_lines) if evidence_lines else "(no evidence items)"

    # Issue #432 (review P1): strip evidence_full_id from the inline JSON —
    # the long slug form is the very environment factor that induced
    # structural mid-ID truncation in judges.  The digest is still computed
    # over the full blind payload (judge only echoes it, never recomputes).
    prompt_blind = json.loads(json.dumps(blind, ensure_ascii=False))
    for ev in prompt_blind.get("evidence", []) or []:
        if isinstance(ev, dict):
            ev.pop("evidence_full_id", None)

    return f"""## Blind Research Packet

**Case ID:** {case_id}
**Cutoff Time:** {cutoff_at}
**Judge ID:** {judge_id}
{PACKET_DIGEST_FIELD} {packet_digest}

### Research Assessment (hindsight-stripped)
```json
{json.dumps(prompt_blind, ensure_ascii=False, indent=2)}
```

### Evidence Items
{evidence_str}

---

## Your Task

Review the above research assessment and provide your judgment.

**Rules:**
- You must NOT use any information that was not available at the cutoff time.
- Do NOT search for or reference the final score, match result, or realized PnL.
- Base your judgment ONLY on the evidence quality, source reliability, and reasoning adequacy.
- `material_evidence_ids` must be copied CHARACTER-FOR-CHARACTER from the
  `evidence_id` fields in this packet — no retyping, abbreviating,
  spell-correcting, or inventing IDs (Issue #318: finalize rejects the
  whole case on any ID mismatch).
- NEVER truncate or shorten an ID, and NEVER insert `...` or `…` into it
  (Issue #432: mid-ID ellipsis truncation is hard-rejected). Evidence IDs
  are short codes (e.g. `evidence-0`) — copy each one whole; there is
  nothing to shorten.

**Output (JSON only, no prose outside JSON):**
```json
{{
  "case_id": "{case_id}",
  "judge_id": "{judge_id}",
  "packet_digest": "{packet_digest}",
  "label": "CLEAR | WATCH | VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}}
```
"""


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Issue #407: human adjudication dual-write (ledger + review file)

VALID_HUMAN_LABELS = ("CLEAR", "WATCH")


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically: tmp file + fsync + os.replace (issue #407)."""
    import os
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _key_case_id(state_key: str) -> str:
    """Strip the trailing ``_v<template_version>`` from a ledger key."""
    m = re.match(r"^(.*)_v\d+$", state_key)
    return m.group(1) if m else state_key


def _resolve_review_file(rdir: Path, state_key: str, entry: dict) -> Path | None:
    """Review file for a ledger key (issue #407).

    Exact ``<key>.json`` first.  Legacy versionless ledger keys fall back
    to ``<key>_v<template_version>.json`` (when the entry records it) or
    to a unique ``<key>_v*.json`` sibling.  Returns None when no unique
    file resolves.
    """
    direct = rdir / f"{state_key}.json"
    if direct.exists():
        return direct
    tv = entry.get("template_version") if isinstance(entry, dict) else None
    if tv and (rdir / f"{state_key}_v{tv}.json").exists():
        return rdir / f"{state_key}_v{tv}.json"
    siblings = sorted(rdir.glob(f"{state_key}_v*.json"))
    if len(siblings) == 1:
        return siblings[0]
    return None


def resolve_ledger_key(case_id: str, state: dict) -> str:
    """Resolve a case id (or full ledger key) to exactly one ledger key.

    Accepts either a full ledger key (``..._v1``) or a bare case id whose
    key is ``{case_id}_v<template_version>``.  When several ledger keys
    share the same bare case id (multi-variant families, issue #318), a
    bare id is ambiguous and fails loud — the caller must pass the exact
    key (issue #407 precision requirement).
    """
    if case_id in state:
        return case_id
    candidates = sorted(
        k for k in state
        if isinstance(k, str) and re.fullmatch(rf"{re.escape(case_id)}_v\d+", k)
    )
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise ValueError(
            f"resolve_ledger_key: no ledger entry for case {case_id!r} "
            "(fail-closed, issue #407)"
        )
    raise ValueError(
        f"resolve_ledger_key: case {case_id!r} is ambiguous, multiple "
        f"ledger keys match: {candidates}; pass the exact "
        "'{case_id}_v<version>' key (issue #407)"
    )


def apply_human_adjudication(
    case_id: str,
    final_label: str,
    note: str,
    *,
    bench_root: str | Path = "data/research-bench",
    state_path: str | Path | None = None,
    review_dir: str | Path | None = None,
    adjudicated_by: str = "human",
    method: str = "precedent+judge-verdict",
    authorized: str | None = None,
    adjudicated_at: str | None = None,
) -> dict[str, Any]:
    """Dual-write a human adjudication (issue #407).

    Writes ``human_adjudication`` / ``human_adjudicated_at`` /
    ``adjudication_note`` into the authoritative ledger
    (``adjudication-state.json``) AND the ``adjudication`` object into the
    matching entry of the corresponding review file
    (``review/{ledger_key}.json``, the entry whose ``case_id`` equals the
    ledger key minus its ``_v<N>`` suffix).  Multi-variant families
    (issue #318) are never cross-written: only the ledger-key file is
    touched.

    Fail-closed rules:
    - ``final_label`` must be CLEAR or WATCH
    - the ledger entry must already exist AND be completed (finalize ran
      first; adjudication without a judge verdict is refused)
    - the review file must exist and contain an entry matching the case id
    - re-adjudication overwrites the old ``adjudication`` block (idempotent)

    Returns the adjudication object written to the review file.
    """
    if final_label not in VALID_HUMAN_LABELS:
        raise ValueError(
            f"apply_human_adjudication: invalid final_label {final_label!r}; "
            f"expected one of {VALID_HUMAN_LABELS}"
        )
    bench = Path(bench_root)
    if state_path is None:
        state_path = bench / "adjudication-state.json"
    spath = Path(state_path)
    state = load_adjudication_state(spath)
    state_key = resolve_ledger_key(case_id, state)
    entry = state[state_key]
    if not isinstance(entry, dict) or not entry.get("completed"):
        raise ValueError(
            f"apply_human_adjudication: ledger entry {state_key!r} missing "
            "or not completed; finalize must run before adjudication "
            "(fail-closed, issue #407)"
        )
    rdir = Path(review_dir) if review_dir else bench / "review"
    review_path = _resolve_review_file(rdir, state_key, entry)
    if review_path is None:
        raise FileNotFoundError(
            f"apply_human_adjudication: review file not found for ledger "
            f"key {state_key!r} under {rdir}; refusing to dual-write "
            "(fail-closed, issue #407)")
    when = adjudicated_at or _now_iso()
    adj = {
        "adjudicated_by": adjudicated_by,
        "adjudicated_at": when,
        "final_label": final_label,
        "method": method,
    }
    if authorized:
        adj["authorized"] = authorized
    adj["note"] = note

    # Validate review content BEFORE any write, so a bad shape leaves both
    # the ledger and the review file untouched (fail-closed, issue #407).
    try:
        cases = json.loads(review_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(
            f"apply_human_adjudication: review file {review_path} "
            f"unreadable: {exc} (fail-closed)"
        ) from exc
    if not isinstance(cases, list) or not cases:
        raise ValueError(
            f"apply_human_adjudication: review file {review_path} has "
            "unexpected shape; expected non-empty list (fail-closed)"
        )
    key_cid = _key_case_id(state_key)
    targets = [c for c in cases
               if isinstance(c, dict)
               and c.get("case_id") in (state_key, _key_case_id(
                   review_path.stem))]
    if not targets:
        raise ValueError(
            f"apply_human_adjudication: review file {review_path} has no "
            f"entry with case_id {key_cid!r} (fail-closed, issue #407)"
        )

    # 1) ledger write (authoritative)
    entry["human_adjudication"] = final_label
    entry["human_adjudicated_at"] = when
    entry["adjudication_note"] = note + (f";{authorized}" if authorized else "")
    _atomic_write_json(spath, state)

    # 2) review file write (mirror) — only the matching case entries;
    #    assignment overwrites, so re-adjudication is idempotent
    for case in targets:
        case["adjudication"] = adj
    _atomic_write_json(review_path, cases)
    return adj


def check_adjudication_consistency(
    bench_root: str | Path = "data/research-bench",
    state_path: str | Path | None = None,
    review_dir: str | Path | None = None,
) -> list[dict[str, str]]:
    """Verify ledger ⟺ review-file adjudication consistency (issue #407).

    Drift is reported when:
    - ledger has ``human_adjudication`` but review file missing
    - ledger has it but the matching review entry lacks ``adjudication``
      or its ``final_label`` differs
    - review has ``adjudication`` but ledger lacks ``human_adjudication``

    Only entries whose ``case_id`` matches the ledger key (minus the
    ``_v<N>`` suffix) are compared, so multi-variant files are never
    cross-compared.  Legacy ledger keys without the ``_v<N>`` suffix are
    resolved to ``<key>_v<template_version>.json`` via the entry's
    ``template_version`` field.  Pending cases (no adjudication anywhere)
    are clean.

    Returns a list of drift records; empty list means consistent.
    """
    bench = Path(bench_root)
    if state_path is None:
        state_path = bench / "adjudication-state.json"
    rdir = Path(review_dir) if review_dir else bench / "review"

    state = load_adjudication_state(state_path)
    drifts: list[dict[str, str]] = []
    for key, entry in sorted(state.items()):
        if not isinstance(entry, dict) or not entry.get("human_adjudication"):
            continue
        review_path = _resolve_review_file(rdir, key, entry)
        if review_path is None:
            drifts.append({"key": key, "kind": "review_file_missing"})
            continue
        try:
            cases = json.loads(review_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            drifts.append({"key": key, "kind": "review_file_unreadable",
                           "detail": str(exc)})
            continue
        key_cid = _key_case_id(review_path.stem)
        matching = [c for c in (cases if isinstance(cases, list) else [cases])
                    if isinstance(c, dict)
                    and c.get("case_id") in (key, key_cid)]
        if not matching:
            drifts.append({"key": key, "kind": "review_entry_missing"})
            continue
        labels = {
            (c.get("adjudication") or {}).get("final_label")
            for c in matching
        }
        if not labels or labels == {None}:
            drifts.append({"key": key, "kind": "review_adjudication_missing"})
        elif labels != {entry["human_adjudication"]}:
            drifts.append({
                "key": key,
                "kind": "label_mismatch",
                "detail": f"ledger={entry['human_adjudication']} "
                          f"review={sorted(str(x) for x in labels)}",
            })
    # reverse direction: review adjudication without ledger record
    if rdir.exists():
        for rpath in sorted(rdir.glob("*.json")):
            stem = rpath.stem
            base = _key_case_id(stem)
            entry = next(
                (state[k] for k in (stem, base)
                 if k in state and isinstance(state[k], dict)
                 and state[k].get("human_adjudication")),
                None)
            if entry is not None:
                continue  # already checked above
            try:
                cases = json.loads(rpath.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue  # covered by finalize-time validation, not #407
            for c in (cases if isinstance(cases, list) else [cases]):
                if (c.get("adjudication") or {}).get("final_label"):
                    drifts.append({
                        "key": stem,
                        "kind": "ledger_adjudication_missing",
                        "detail": f"case_id={c.get('case_id')}",
                    })
                    break
    return drifts
