"""Lesson confidence validation (#215).

冻结假设 → 效应量 → 区间/后验置信 → BH-FDR → 独立复现（temporal
holdout）→ 时间漂移 → 衰减/再验证 → typed evidence gate.
"""
from trader.lessons.gate import evaluate_scenario_cohort_gate
from trader.lessons.registry import LessonRegistry
from trader.lessons.service import load_or_bootstrap, validate_all
from trader.lessons.spec import (
    DIRECTION_FAMILY,
    DIRECTION_WORDLIST,
    SCENE_WORDLIST,
    DomainInsightLesson,
    FreshnessStatus,
    Gate,
    Lesson,
    LessonType,
    SupportStatus,
    domain_insight_fingerprint,
    hypothesis_fingerprint,
)
from trader.lessons.validators import (
    ValidationContext,
    domain_insight_contract_violation,
    run_validator,
    validate_domain_insight,
)

__all__ = [
    "LessonRegistry",
    "load_or_bootstrap",
    "validate_all",
    "ValidationContext",
    "run_validator",
    "Gate",
    "FreshnessStatus",
    "Lesson",
    "LessonType",
    "SupportStatus",
    "hypothesis_fingerprint",
    "SCENE_WORDLIST",
    "DIRECTION_WORDLIST",
    "DIRECTION_FAMILY",
    "DomainInsightLesson",
    "domain_insight_fingerprint",
    "domain_insight_contract_violation",
    "validate_domain_insight",
    "evaluate_scenario_cohort_gate",
]
