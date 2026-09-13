"""Lesson confidence validation (#215).

冻结假设 → 效应量 → 区间/后验置信 → BH-FDR → 独立复现（temporal
holdout）→ 时间漂移 → 衰减/再验证 → typed evidence gate.
"""
from trader.lessons.registry import LessonRegistry
from trader.lessons.service import load_or_bootstrap, validate_all
from trader.lessons.spec import (
    FreshnessStatus,
    Gate,
    Lesson,
    LessonType,
    SupportStatus,
    hypothesis_fingerprint,
)
from trader.lessons.validators import ValidationContext, run_validator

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
]
