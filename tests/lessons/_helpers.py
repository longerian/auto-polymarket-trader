"""Shared helpers for the canonical lessons test package.

Deduplicated during #307 batch 6: the only byte-identical fixture-level
helper across the merged #215/#302 regression modules was ``_entry``
(4 lines, identical in test_final_review_regressions.py and
test_evolution_loop.py). It lives here so future lessons tests reuse it
instead of re-copying.
"""
from __future__ import annotations

from trader.lessons.registry import LessonRegistry


def lesson_entry(
    registry: LessonRegistry,
    lesson_id: str,
    *,
    now: str = "2026-09-13T00:00:00+00:00",
):
    """Return the projected registry entry for ``lesson_id``."""
    return {
        e["lesson_id"]: e for e in registry.lesson_entries(now=now)
    }[lesson_id]
