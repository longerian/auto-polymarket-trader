"""Drift detection for validated lessons (#215 §8, ChatGPT revision).

P1-5 (final review): drift must monitor the SAME statistic the frozen
hypothesis was validated on, recomputed over recent time windows by a
shared hypothesis-statistic evaluator:

- ``rate_comparison`` / ``conditional_rate``: league-wide draw rate,
  with the ORIGINAL condition replayed (prior-season per-team draw
  rates) — never the whole-league recent rate for a conditional
  lesson;
- ``model_calibration``: mean calibration residual (realized minus
  forecast), not raw hit rate;
- ``trading_edge``: mean ROI as a CONTINUOUS quantity (ROI can be
  negative or >1 — Bernoulli/Wilson machinery is illegal here); the
  two-window test is a normal test on window means.

Design rules (NOT "连续错5场 → stale"):

1. ``recent_n >= min_drift_sample`` — a validated lesson backed by
   hundreds of observations must not be flipped by a short streak.
2. recent distribution deviates from the reference (validation-time
   statistic ± its uncertainty) with HIGH posterior confidence, AND
3. hysteresis: a SECOND independent window confirms the same-side
   deviation.

Drift data sources match the lesson TYPE (#215 §8): league-rate
lessons read the WHOLE league population from the warehouse (never
only the traded sample — selection bias); calibration/edge lessons
read the forecast/trading ledgers.
"""
from __future__ import annotations

import math
from typing import Any

from trader.lessons.datasources import (
    LeagueMatch,
    load_league_matches,
    load_settled_counterfactuals,
    load_settled_forecasts,
)
from trader.lessons.spec import Lesson
from trader.lessons.stats import beta_posterior_gt, wilson_ci
from trader.lessons.validators import (
    ValidationContext,
    _team_season_draw_rates,
)

MIN_DRIFT_SAMPLE = 40
DRIFT_CONFIDENCE = 0.95
#: Two-sided 95% quantile used to build the reference band.
Z_95 = 1.959963984540054
_MAX_TS = "9999-01-01T00:00:00+00:00"


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


# ── shared hypothesis-statistic evaluator (P1-5) ─────────────────────


def hypothesis_window_observations(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    after: str,
    before: str | None = None,
) -> tuple[list[tuple[str, float]] | None, str | None]:
    """Recompute the hypothesis statistic over ``[after, before)``.

    Returns ``(observations, reason)`` where each observation is
    ``(timestamp, value)`` in the hypothesis's OWN units:

    - rate_comparison / conditional_rate → draw indicator (0/1) of
      each qualifying match (conditional lessons replay the original
      condition);
    - model_calibration → per-market calibration residual
      (realized hit minus forecast p);
    - trading_edge → per-market ROI (continuous, unbounded).
    """
    h = lesson.hypothesis
    lesson_type = lesson.lesson_type.value
    bucket = h.population.probability_bucket
    if lesson_type in ("rate_comparison", "conditional_rate"):
        league = h.population.league
        if league is None or ctx.football_db is None:
            return None, "source_not_available"
        matches = load_league_matches(
            ctx.football_db,
            league,
            kickoff_before=before or _MAX_TS,
        )
        if lesson_type == "conditional_rate":
            cond = h.condition
            if cond is None:
                return None, "invalid_spec"
            seasons = sorted({m.season for m in matches})
            if len(seasons) < 2:
                return None, "source_not_available"
            conditional: list[LeagueMatch] = []
            for idx, season in enumerate(seasons):
                if idx == 0:
                    continue
                prior_season = seasons[idx - 1]
                prior_rates = _team_season_draw_rates(
                    [m for m in matches if m.season == prior_season]
                )
                for m in (x for x in matches if x.season == season):
                    home = prior_rates.get((m.home_team, prior_season))
                    away = prior_rates.get((m.away_team, prior_season))
                    if home is None or away is None:
                        continue
                    if home[1] == 0 or away[1] == 0:
                        continue
                    if (
                        home[0] / home[1] > cond.threshold
                        and away[0] / away[1] > cond.threshold
                    ):
                        conditional.append(m)
            matches = conditional
        obs = [
            (m.kickoff_at, 1.0 if m.is_draw else 0.0)
            for m in matches
            if m.kickoff_at >= after
        ]
        return obs, None
    if lesson_type == "model_calibration":
        if ctx.ledgers_db is None:
            return None, "source_not_available"
        samples = load_settled_forecasts(
            ctx.ledgers_db, decided_before=before
        )
        if bucket is not None:
            lo, hi = bucket
            samples = [s for s in samples if lo <= s.p_selected < hi]
        obs = [
            (
                s.decision_ts,
                (1.0 if s.outcome == s.selected_outcome else 0.0)
                - s.p_selected,
            )
            for s in samples
            if s.decision_ts >= after
        ]
        return obs, None
    if lesson_type == "trading_edge":
        if ctx.ledgers_db is None:
            return None, "source_not_available"
        entries = load_settled_counterfactuals(
            ctx.ledgers_db, decided_before=before
        )
        if bucket is not None:
            lo, hi = bucket
            entries = [e for e in entries if lo <= e.entry_cost < hi]
        obs = [
            (e.decision_ts, e.roi) for e in entries if e.decision_ts >= after
        ]
        return obs, None
    return None, "unsupported_lesson_type"


def _split_windows(
    observations: list[tuple[str, float]],
) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    ordered = sorted(observations, key=lambda o: o[0])
    mid = len(ordered) // 2
    return ordered[:mid], ordered[mid:]


# ── Bernoulli (rate) drift — draw indicators are genuine Bernoulli ──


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
    """Bayesian two-window drift test on the league-wide draw statistic.

    P1-5: for ``conditional_rate`` lessons the ORIGINAL condition is
    replayed — the drift windows contain only matches that satisfy the
    frozen condition, not the whole league.
    """
    h = lesson.hypothesis
    observations, reason = hypothesis_window_observations(
        lesson, ctx, after=recent_after
    )
    if observations is None:
        return {"drift": False, "reason": reason or "source_not_available"}
    if len(observations) < min_drift_sample:
        return {
            "drift": False,
            "reason": "insufficient_drift_sample",
            "recent_n": len(observations),
            "min_drift_sample": min_drift_sample,
        }
    w1, w2 = _split_windows(observations)
    k1 = sum(v for _, v in w1)
    k2 = sum(v for _, v in w2)
    ref_lo, ref_hi = wilson_ci(
        round(reference_rate * reference_n), reference_n
    )
    d1, p1 = _beta_window_deviates(
        round(k1), len(w1), ref_lo, ref_hi, direction=h.direction
    )
    d2, p2 = _beta_window_deviates(
        round(k2), len(w2), ref_lo, ref_hi, direction=h.direction
    )
    return {
        "drift": bool(d1 and d2),
        "reason": None if (d1 and d2) else (
            "first_window_not_confirmed" if not d1 else
            "second_window_not_confirmed"
        ),
        "windows": [
            {"n": len(w1), "successes": round(k1), "prob": p1, "confirmed": d1},
            {"n": len(w2), "successes": round(k2), "prob": p2, "confirmed": d2},
        ],
        "reference_ci": [ref_lo, ref_hi],
        "metric": "draw_rate" + (
            ":conditional" if lesson.lesson_type.value == "conditional_rate"
            else ""
        ),
        "datasource": f"football:{h.population.league}:all_matches",
    }


# ── continuous (calibration residual / ROI) drift ────────────────────


def _normal_window_deviates(
    values: list[float],
    ref_lo: float,
    ref_hi: float,
    *,
    direction: str,
) -> tuple[bool, float]:
    """Two-sided normal test of the window mean against the reference
    band ``[ref_lo, ref_hi]`` on the drifted side."""
    n = len(values)
    if n <= 1:
        return False, 0.0
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    se = math.sqrt(var / n)
    if se <= 0:
        se = 1e-9
    if direction == "greater":
        # claimed above the frozen effect; drift = fell below ref_lo
        prob = _normal_cdf((ref_lo - mean) / se)
        return prob >= DRIFT_CONFIDENCE and mean < ref_lo, prob
    prob = 1.0 - _normal_cdf((ref_hi - mean) / se)
    return prob >= DRIFT_CONFIDENCE and mean > ref_hi, prob


def detect_continuous_drift(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    reference_effect: float,
    reference_se: float,
    recent_after: str,
    min_drift_sample: int = MIN_DRIFT_SAMPLE,
) -> dict[str, Any]:
    """Two-window normal drift on the ORIGINAL continuous hypothesis
    statistic (calibration residual / mean ROI) — never a hit-rate or
    ``roi > 0`` Bernoulli surrogate (P1-5)."""
    h = lesson.hypothesis
    if ctx.ledgers_db is None:
        return {"drift": False, "reason": "source_not_available"}
    observations, reason = hypothesis_window_observations(
        lesson, ctx, after=recent_after
    )
    if observations is None:
        return {"drift": False, "reason": reason or "source_not_available"}
    if len(observations) < min_drift_sample:
        return {
            "drift": False,
            "reason": "insufficient_drift_sample",
            "recent_n": len(observations),
            "min_drift_sample": min_drift_sample,
        }
    w1, w2 = _split_windows(observations)
    ref_lo = reference_effect - Z_95 * reference_se
    ref_hi = reference_effect + Z_95 * reference_se
    d1, p1 = _normal_window_deviates(
        [v for _, v in w1], ref_lo, ref_hi, direction=h.direction
    )
    d2, p2 = _normal_window_deviates(
        [v for _, v in w2], ref_lo, ref_hi, direction=h.direction
    )
    metric = (
        "calibration_residual"
        if lesson.lesson_type.value == "model_calibration"
        else "mean_roi"
    )
    return {
        "drift": bool(d1 and d2),
        "reason": None if (d1 and d2) else (
            "first_window_not_confirmed" if not d1 else
            "second_window_not_confirmed"
        ),
        "windows": [
            {
                "n": len(w1),
                "mean": sum(v for _, v in w1) / len(w1),
                "prob": p1,
                "confirmed": d1,
            },
            {
                "n": len(w2),
                "mean": sum(v for _, v in w2) / len(w2),
                "prob": p2,
                "confirmed": d2,
            },
        ],
        "reference_band": [ref_lo, ref_hi],
        "metric": metric,
        "datasource": "ledgers:forecast+counterfactual",
    }


def detect_calibration_drift(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    reference_effect: float,
    reference_se: float,
    recent_after: str,
    min_drift_sample: int = MIN_DRIFT_SAMPLE,
) -> dict[str, Any]:
    """Backwards-compatible alias for :func:`detect_continuous_drift`."""
    return detect_continuous_drift(
        lesson,
        ctx,
        reference_effect=reference_effect,
        reference_se=reference_se,
        recent_after=recent_after,
        min_drift_sample=min_drift_sample,
    )
