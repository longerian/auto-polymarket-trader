"""Drift detection for validated lessons (#215 §8, ChatGPT revision).

Design rules (NOT "连续错5场 → stale"):

1. ``recent_n >= min_drift_sample`` — a validated lesson backed by
   hundreds of observations must not be flipped by a short random
   streak.
2. recent distribution deviates from the reference (validation-time
   Wilson CI) with HIGH posterior confidence, AND
3. hysteresis: a SECOND independent window confirms the same-side
   deviation (Bayesian two-window test).

Drift data sources match the lesson TYPE (#215 §8): league-rate
lessons read the WHOLE league population from the warehouse (never
only the traded sample — selection bias); calibration/edge lessons
read the forecast/trading ledgers.
"""
from __future__ import annotations

from typing import Any

from trader.lessons.datasources import (
    load_league_matches,
    load_settled_counterfactuals,
    load_settled_forecasts,
)
from trader.lessons.spec import Lesson
from trader.lessons.stats import beta_posterior_gt
from trader.lessons.validators import ValidationContext, wilson_ci

MIN_DRIFT_SAMPLE = 40
DRIFT_CONFIDENCE = 0.95


def _beta_window_deviates(
    k: int, n: int, ref_lo: float, ref_hi: float, *, direction: str
) -> tuple[bool, float]:
    """Posterior P(rate outside reference CI) on the drifted side.

    For a "greater" lesson (rate claimed above baseline) drift means
    the rate FELL below the reference lower bound; for "less" lessons
    drift means it rose above the upper bound.
    """
    if n <= 0:
        return False, 0.0
    rate = k / n
    prior_mean = 0.5
    if direction == "greater":
        prob = 1.0 - beta_posterior_gt(
            ref_lo, successes=k, n=n, prior_mean=prior_mean, prior_kappa=20.0
        )
        return prob >= DRIFT_CONFIDENCE and rate < ref_lo, prob
    prob = beta_posterior_gt(
        ref_hi, successes=k, n=n, prior_mean=prior_mean, prior_kappa=20.0
    )
    return prob >= DRIFT_CONFIDENCE and rate > ref_hi, prob


def detect_rate_drift(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    reference_rate: float,
    reference_n: int,
    recent_after: str,
    min_drift_sample: int = MIN_DRIFT_SAMPLE,
) -> dict[str, Any]:
    """Bayesian two-window drift test on league-wide draw data."""
    h = lesson.hypothesis
    league = h.population.league
    if league is None or ctx.football_db is None:
        return {"drift": False, "reason": "source_not_available"}
    ref_lo, ref_hi = wilson_ci(round(reference_rate * reference_n), reference_n)
    matches = [
        m
        for m in load_league_matches(
            ctx.football_db, league, kickoff_before="9999-01-01T00:00:00+00:00"
        )
        if m.kickoff_at >= recent_after
    ]
    if len(matches) < min_drift_sample:
        return {
            "drift": False,
            "reason": "insufficient_drift_sample",
            "recent_n": len(matches),
            "min_drift_sample": min_drift_sample,
        }
    ordered = sorted(matches, key=lambda m: m.kickoff_at)
    mid = len(ordered) // 2
    w1, w2 = ordered[:mid], ordered[mid:]
    k1 = sum(1 for m in w1 if m.is_draw)
    k2 = sum(1 for m in w2 if m.is_draw)
    d1, p1 = _beta_window_deviates(
        k1, len(w1), ref_lo, ref_hi, direction=h.direction
    )
    d2, p2 = _beta_window_deviates(
        k2, len(w2), ref_lo, ref_hi, direction=h.direction
    )
    return {
        "drift": bool(d1 and d2),
        "reason": None if (d1 and d2) else (
            "first_window_not_confirmed" if not d1 else
            "second_window_not_confirmed"
        ),
        "windows": [
            {"n": len(w1), "draws": k1, "prob": p1, "confirmed": d1},
            {"n": len(w2), "draws": k2, "prob": p2, "confirmed": d2},
        ],
        "reference_ci": [ref_lo, ref_hi],
        "datasource": f"football:{league}:all_matches",
    }


def detect_calibration_drift(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    reference_rate: float,
    reference_n: int,
    recent_after: str,
    min_drift_sample: int = MIN_DRIFT_SAMPLE,
) -> dict[str, Any]:
    """Two-window drift on the forecast/trading ledger (#215 §8)."""
    h = lesson.hypothesis
    if ctx.ledgers_db is None:
        return {"drift": False, "reason": "source_not_available"}
    bucket = h.population.probability_bucket
    if lesson.lesson_type.value == "trading_edge":
        entries = load_settled_counterfactuals(ctx.ledgers_db)
        if bucket is not None:
            lo_b, hi_b = bucket
            entries = [e for e in entries if lo_b <= e.entry_cost < hi_b]
        rows = [
            (e.decision_ts, 1 if e.roi > 0 else 0, e.roi)
            for e in entries
            if e.decision_ts >= recent_after
        ]
    else:
        samples = load_settled_forecasts(ctx.ledgers_db)
        if bucket is not None:
            lo_b, hi_b = bucket
            samples = [s for s in samples if lo_b <= s.p_selected < hi_b]
        rows = [
            (
                s.decision_ts,
                1 if s.outcome == s.selected_outcome else 0,
                1.0 if s.outcome == s.selected_outcome else 0.0,
            )
            for s in samples
            if s.decision_ts >= recent_after
        ]
    if len(rows) < min_drift_sample:
        return {
            "drift": False,
            "reason": "insufficient_drift_sample",
            "recent_n": len(rows),
            "min_drift_sample": min_drift_sample,
        }
    rows.sort(key=lambda r: r[0])
    mid = len(rows) // 2
    halves = (rows[:mid], rows[mid:])
    ref_lo, ref_hi = wilson_ci(round(reference_rate * reference_n), reference_n)
    confirmed = []
    details = []
    for half in halves:
        n = len(half)
        k = sum(r[1] for r in half)
        d, p = _beta_window_deviates(
            k, n, ref_lo, ref_hi, direction=h.direction
        )
        confirmed.append(d)
        details.append({"n": n, "successes": k, "prob": p, "confirmed": d})
    return {
        "drift": bool(confirmed[0] and confirmed[1]),
        "reason": None if (confirmed[0] and confirmed[1]) else (
            "first_window_not_confirmed" if not confirmed[0] else
            "second_window_not_confirmed"
        ),
        "windows": details,
        "reference_ci": [ref_lo, ref_hi],
        "datasource": "ledgers:forecast+counterfactual",
    }
