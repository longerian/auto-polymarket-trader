"""Conservative mutation budget validator (issue #41).

Validates that a proposal respects the conservative mutation budget:
- One active shadow per strategy key (enforced by #39 materializer)
- Normally one conceptual change per proposal
- At most two tightly coupled parameter changes
- Bounded parameter delta
- No league-specific rules from tiny samples
- No proposals based on single matches or short streaks

This module is **read-only** validation — it never mutates state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from trader.proposal import StrategyProposal


class BudgetViolation(StrEnum):
    TOO_MANY_CHANGES = "too_many_changes"
    PARAMETER_DELTA_TOO_LARGE = "parameter_delta_too_large"
    INSUFFICIENT_SAMPLES = "insufficient_samples"
    LEAGUE_SPECIFIC_FROM_TINY_SAMPLE = "league_specific_from_tiny_sample"
    SINGLE_MATCH_BASIS = "single_match_basis"
    SHORT_STREAK_BASIS = "short_streak_basis"
    # Issue #215 §9: typed lesson refs fail closed.
    STALE_LESSON_REFERENCE = "stale_lesson_reference"
    INVALID_LESSON_REFERENCE = "invalid_lesson_reference"


# ── Budget thresholds ───────────────────────────────────────────────────

MAX_PARAMETER_CHANGES = 2
MAX_RELATIVE_DELTA = Decimal("0.50")  # No single param changes by >50%
MIN_RESOLVED_SAMPLES = 30
MIN_LEAGUE_SAMPLE_SIZE = 100  # League-specific needs strong evidence
MIN_STREAK_LENGTH = 5  # Min consecutive results for a streak-based proposal

# Patterns for detecting single-match / short-streak based proposals
_SINGLE_MATCH_PATTERNS = re.compile(
    r"\b(?:single|one|last|yesterday|today|recent)\s+"
    r"(?:match|game|market|result|observation)\b",
    re.IGNORECASE,
)
_SHORT_STREAK_PATTERNS = re.compile(
    r"\b(\d+)\s*(?:match|game|market|result|consecutive|streak)\w*\b",
    re.IGNORECASE,
)

# P1-2 (review): free-text lesson mentions must be backed by typed refs.
_LESSON_ID_PATTERNS = re.compile(r"\bL\d+\b")
# P3 (final review): bare 中文词「经验」「教训」(and the English word
# "lesson") appear constantly in ordinary review/retrospective prose
# (e.g. “这次复盘总结经验教训”) with no lesson-authority meaning —
# enforcing a typed ref on every such mention produced false
# INVALID_LESSON_REFERENCE hits. Enforcement now triggers only on
# UNAMBIGUOUS lesson-authority signals:
#   1. an explicit lesson id (L###) not covered by a verified ref; or
#   2. an explicit validated-lesson/typed-ref claim vocabulary
#      (已验证经验 / validated lesson / lesson_refs / typed ref …).
# A bare 经验/教训/lesson narrative is NOT treated as a lesson claim.
_LESSON_AUTHORITY_PATTERNS = re.compile(
    r"已验证的?(?:经验|教训)"
    r"|(?:经验|教训)\s*L\d+"
    r"|validated\s+lessons?\b"
    r"|lesson[_ ]refs?\b"
    r"|typed\s+(?:lesson\s+)?refs?\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class BudgetResult:
    """Result of conservative mutation budget validation."""

    valid: bool
    violations: tuple[BudgetViolation, ...]
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "violations": [v.value for v in self.violations],
            "message": self.message,
        }


def validate_proposal_budget(
    proposal: StrategyProposal,
    *,
    live_parameters: dict[str, str] | None = None,
    resolved_sample_count: int = 0,
    league_sample_counts: dict[str, int] | None = None,
    lesson_registry: Any | None = None,
    now: str | None = None,
) -> BudgetResult:
    """Validate a proposal against the conservative mutation budget.

    Args:
        proposal: The strategy tuning proposal.
        live_parameters: Current live parameter values (for delta checks).
        resolved_sample_count: Total resolved samples for the strategy.
        league_sample_counts: Per-league sample sizes (if known).
        lesson_registry: Lesson registry used to dereference typed refs.
        now: Optional clock override for expiry evaluation.

    Returns:
        BudgetResult indicating whether the proposal is within budget.

    Issue #215 §9: proposals citing lessons via typed ``lesson_refs``
    are dereferenced deterministically against the lesson registry.
    ANY failure (unknown lesson/validation, hash mismatch, refuted /
    stale / expired lesson) fails closed — the AI cannot self-claim a
    lesson is validated. When ``lesson_refs`` are present but no
    registry is supplied the proposal is rejected outright
    (``invalid_lesson_reference``): absence of a verifier is not
    verification.
    """
    violations: list[BudgetViolation] = []

    # Check: at most 2 parameter changes
    if len(proposal.changes) > MAX_PARAMETER_CHANGES:
        violations.append(BudgetViolation.TOO_MANY_CHANGES)

    # Check: bounded parameter delta
    if live_parameters is not None:
        for param_name, proposed_value in proposal.changes.items():
            current_value = live_parameters.get(param_name)
            if current_value is None:
                continue
            try:
                current = Decimal(current_value)
                proposed = Decimal(proposed_value)
            except InvalidOperation:
                continue
            if current == Decimal("0"):
                # Use absolute delta for zero baseline
                if abs(proposed) > MAX_RELATIVE_DELTA:
                    violations.append(BudgetViolation.PARAMETER_DELTA_TOO_LARGE)
                    break
            else:
                relative_delta = abs(proposed - current) / abs(current)
                if relative_delta > MAX_RELATIVE_DELTA:
                    violations.append(BudgetViolation.PARAMETER_DELTA_TOO_LARGE)
                    break

    # Check: sufficient resolved samples
    if resolved_sample_count < MIN_RESOLVED_SAMPLES:
        violations.append(BudgetViolation.INSUFFICIENT_SAMPLES)

    # Check: no league-specific rules from tiny samples
    # Detect if the hypothesis mentions a specific league
    if league_sample_counts is not None:
        hypothesis_lower = proposal.hypothesis.lower()
        for league, count in league_sample_counts.items():
            league_lower = league.lower()
            if league_lower in hypothesis_lower and count < MIN_LEAGUE_SAMPLE_SIZE:
                violations.append(BudgetViolation.LEAGUE_SPECIFIC_FROM_TINY_SAMPLE)
                break

    # Check: evidence sample size from proposal
    if proposal.evidence.resolved_sample_count < MIN_RESOLVED_SAMPLES:
        violations.append(BudgetViolation.INSUFFICIENT_SAMPLES)

    # ── Issue #215 §9: typed lesson refs fail closed ────────────────
    refs = getattr(proposal.evidence, "lesson_refs", ()) or ()
    verified_lesson_ids: set[str] = set()
    if refs:
        if lesson_registry is None:
            violations.append(BudgetViolation.INVALID_LESSON_REFERENCE)
        else:
            for ref in refs:
                ok, reason = lesson_registry.dereference_lesson_ref(
                    ref.lesson_id,
                    validation_id=ref.validation_id,
                    validation_hash=ref.validation_hash,
                    expected_status=ref.expected_status,
                    now=now,
                )
                if ok:
                    verified_lesson_ids.add(ref.lesson_id)
                    continue
                if reason == "stale_lesson_reference":
                    violations.append(BudgetViolation.STALE_LESSON_REFERENCE)
                else:
                    violations.append(BudgetViolation.INVALID_LESSON_REFERENCE)
                break

    # ── P1-2 (review) + P3 (final review): free-text lesson bypass ─
    # A lesson mentioned in ANY narrative field (hypothesis,
    # falsification, references) MUST be backed by a typed lesson_ref
    # that dereferences successfully — but only when the narrative
    # carries an unambiguous lesson-authority signal: an explicit
    # L### id, or validated-lesson/typed-ref vocabulary. Ordinary
    # 经验/教训/lesson prose (retrospective narration) is not a
    # lesson claim and must not be flagged.
    narrative_parts: list[str] = [proposal.hypothesis, proposal.falsification]
    narrative_parts.extend(getattr(proposal.evidence, "references", ()) or ())
    narrative = "\n".join(narrative_parts)
    mentioned_ids = set(_LESSON_ID_PATTERNS.findall(narrative))
    authority_claim = bool(_LESSON_AUTHORITY_PATTERNS.search(narrative))
    if mentioned_ids or authority_claim:
        unbacked = mentioned_ids - verified_lesson_ids
        if lesson_registry is None or unbacked or not verified_lesson_ids:
            violations.append(BudgetViolation.INVALID_LESSON_REFERENCE)

    # ── P0-5: Actually enforce SINGLE_MATCH and SHORT_STREAK ──────────

    # Check: single match basis — hypothesis references a single match/result
    if _SINGLE_MATCH_PATTERNS.search(proposal.hypothesis):
        violations.append(BudgetViolation.SINGLE_MATCH_BASIS)

    # Check: short streak basis — hypothesis references a streak shorter than threshold
    streak_match = _SHORT_STREAK_PATTERNS.search(proposal.hypothesis)
    if streak_match:
        streak_len = int(streak_match.group(1))
        if streak_len < MIN_STREAK_LENGTH:
            violations.append(BudgetViolation.SHORT_STREAK_BASIS)

    # Also check evidence sample count against single-match threshold
    if proposal.evidence.resolved_sample_count < 2:
        violations.append(BudgetViolation.SINGLE_MATCH_BASIS)

    # Deduplicate while preserving order
    seen: set[BudgetViolation] = set()
    unique: list[BudgetViolation] = []
    for v in violations:
        if v not in seen:
            unique.append(v)
            seen.add(v)

    if unique:
        msg = "; ".join(v.value for v in unique)
        return BudgetResult(valid=False, violations=tuple(unique), message=msg)
    return BudgetResult(valid=True, violations=(), message="within budget")


def has_sufficient_evidence(
    resolved_sample_count: int,
    *,
    threshold: int = MIN_RESOLVED_SAMPLES,
) -> bool:
    """Check if there are enough resolved observations for a proposal.

    The ≥30 threshold ensures proposals are grounded in meaningful data,
    not single matches or short streaks.
    """
    return resolved_sample_count >= threshold


def is_short_streak(
    streak_length: int,
    *,
    threshold: int = MIN_STREAK_LENGTH,
) -> bool:
    """Detect if a streak is too short to support a proposal."""
    return streak_length < threshold
