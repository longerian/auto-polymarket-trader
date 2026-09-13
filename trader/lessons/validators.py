"""Five typed validators for frozen lesson hypotheses (#215 §2).

Each lesson type gets its own validator — the binomial test is never
forced onto lessons it cannot answer. In particular, "p<0.50 不适合
入场" style lessons validate CALIBRATION ERROR + ECONOMICS (ROI /
edge / P&L from the forecast/counterfactual ledgers), never raw hit
rate vs 0.5 (#215 §2 explicit note).
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any

from trader.lessons.datasources import (
    LeagueMatch,
    load_league_matches,
    load_settled_counterfactuals,
    load_settled_forecasts,
)
from trader.lessons.spec import Lesson
from trader.lessons.stats import (
    beta_posterior_gt,
    binom_lower_tail,
    binom_upper_tail,
    normal_ci,
    normal_posterior_gt,
    wilson_ci,
)

#: Posterior prior strength for Beta-Binomial shrinkage (#215 §3).
PRIOR_KAPPA = 100.0
#: Normal prior sd for continuous (calibration/economics) effects.
CALIBRATION_PRIOR_SD = 0.05
EDGE_PRIOR_SD = 0.20


@dataclass(frozen=True)
class ValidationContext:
    """Read-only data sources available to validators."""

    football_db: Path | None = None
    ledgers_db: Path | None = None
    now: str = ""


@dataclass(frozen=True)
class CoreStats:
    """Direction-aligned effect statistics (#215 §3)."""

    n: int
    effect_estimate: float
    ci_95: tuple[float, float]
    p_value: float
    posterior_probability_effect_gt_min: float
    point_estimate: float | None = None
    baseline: float | None = None


def binomial_core(
    *,
    k: int,
    n: int,
    baseline: float,
    direction: str,
    min_effect: float,
) -> CoreStats:
    """Binomial effect stats with Wilson CI + Beta-Binomial posterior."""
    rate = k / n if n else 0.0
    lo, hi = wilson_ci(k, n)
    if direction == "greater":
        effect = rate - baseline
        ci = (lo - baseline, hi - baseline)
        p_value = binom_upper_tail(k, n, baseline)
        posterior = beta_posterior_gt(
            baseline + min_effect,
            successes=k,
            n=n,
            prior_mean=baseline,
            prior_kappa=PRIOR_KAPPA,
        )
    else:
        effect = baseline - rate
        ci = (baseline - hi, baseline - lo)
        p_value = binom_lower_tail(k, n, baseline)
        posterior = 1.0 - beta_posterior_gt(
            baseline - min_effect,
            successes=k,
            n=n,
            prior_mean=baseline,
            prior_kappa=PRIOR_KAPPA,
        )
    return CoreStats(
        n=n,
        effect_estimate=effect,
        ci_95=ci,
        p_value=p_value,
        posterior_probability_effect_gt_min=posterior,
        point_estimate=rate,
        baseline=baseline,
    )


def normal_core(
    *,
    values: list[float],
    direction: str,
    min_effect: float,
    prior_sd: float,
) -> CoreStats:
    """Continuous (calibration error / ROI) effect statistics."""
    n = len(values)
    mean = fmean(values) if values else 0.0
    sd = pstdev(values) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n else 0.0
    if se == 0.0:
        se = 1e-9
    # direction-aligned: for "less" claims the meaningful quantity is
    # the negated measurement (e.g. forecast minus realized).
    signed = mean if direction == "greater" else -mean
    ci = normal_ci(signed, se)
    # one-tailed z-test against zero effect
    z = signed / se
    p_value = 0.5 * (1.0 - math.erf(z / math.sqrt(2.0)))
    posterior = normal_posterior_gt(
        min_effect,
        sample_mean=signed,
        se=se,
        prior_mean=0.0,
        prior_sd=prior_sd,
    )
    return CoreStats(
        n=n,
        effect_estimate=signed,
        ci_95=ci,
        p_value=p_value,
        posterior_probability_effect_gt_min=posterior,
        point_estimate=mean,
        baseline=0.0,
    )


def _outcome(
    lesson: Lesson,
    *,
    validator: str,
    ok: bool,
    reason: str | None,
    core: CoreStats | None = None,
    aux: dict[str, Any] | None = None,
    windows: dict[str, Any] | None = None,
    holdout: dict[str, Any] | None = None,
    data_sources: list[str] | None = None,
) -> dict[str, Any]:
    h = lesson.hypothesis
    return {
        "validator": validator,
        "ok": ok,
        "reason": reason,
        "n": core.n if core else 0,
        "effect_estimate": core.effect_estimate if core else None,
        "min_effect": h.min_effect,
        "ci_95": list(core.ci_95) if core else None,
        "p_value": core.p_value if core else None,
        "posterior_probability_effect_gt_min": (
            core.posterior_probability_effect_gt_min if core else None
        ),
        "point_estimate": core.point_estimate if core else None,
        "baseline": core.baseline if core else None,
        "aux": aux or {},
        "windows": windows or {},
        "holdout": holdout,
        "data_sources": data_sources or [],
    }


# -- rate_comparison / conditional_rate -------------------------------------


def _baseline_rate(
    lesson: Lesson, ctx: ValidationContext, cutoff: str
) -> tuple[float | None, str | None, list[str]]:
    """Resolve the comparator baseline (#215 §1 comparator spec)."""
    h = lesson.hypothesis
    comp = h.comparator
    sources: list[str] = []
    if comp.type == "constant":
        if comp.value is None:
            return None, "invalid_spec", sources
        return comp.value, None, sources
    peers = h.population.peer_leagues
    if not peers:
        return None, "invalid_spec", sources
    if ctx.football_db is None:
        return None, "source_not_available", sources
    pooled: list[LeagueMatch] = []
    for league in peers:
        matches = load_league_matches(
            ctx.football_db, league, kickoff_before=cutoff
        )
        sources.append(f"football:{league}:{len(matches)}")
        pooled.extend(matches)
    if not pooled:
        return None, "source_not_available", sources
    draws = sum(1 for m in pooled if m.is_draw)
    return draws / len(pooled), None, sources


def _split_by_season(
    matches: list[LeagueMatch],
) -> tuple[list[LeagueMatch], list[LeagueMatch]]:
    """Temporal split by season blocks (#215 §5: never a random split)."""
    seasons = sorted({m.season for m in matches})
    if len(seasons) < 2:
        return matches, []
    mid = (len(seasons) + 1) // 2
    early, late = set(seasons[:mid]), set(seasons[mid:])
    first = [m for m in matches if m.season in early]
    second = [m for m in matches if m.season in late]
    return first, second


def _rate_holdout(
    matches: list[LeagueMatch],
    *,
    baseline: float,
    direction: str,
    min_effect: float,
) -> dict[str, Any]:
    first, second = _split_by_season(matches)
    result: dict[str, Any] = {
        "split": "season",
        "n_first": len(first),
        "n_second": len(second),
        "same_direction": None,
        "collapse": None,
    }
    if not first or not second:
        result["insufficient"] = True
        return result
    k1 = sum(1 for m in first if m.is_draw)
    k2 = sum(1 for m in second if m.is_draw)
    e1 = (k1 / len(first)) - baseline if direction == "greater" else baseline - (
        k1 / len(first)
    )
    e2 = (k2 / len(second)) - baseline if direction == "greater" else baseline - (
        k2 / len(second)
    )
    result["effect_first"] = e1
    result["effect_second"] = e2
    # direction-aligned effects: same formula for both directions
    result["same_direction"] = (e1 > 0) == (e2 > 0) and e2 > 0
    # collapse: second-half effect below half of the first-half effect
    result["collapse"] = bool(e1 > 0 and e2 < 0.5 * e1)
    result["insufficient"] = False
    return result


def _draw_rate_outcome(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    matches: list[LeagueMatch],
    condition_label: str | None,
    validator: str,
) -> dict[str, Any]:
    h = lesson.hypothesis
    cutoff = lesson.discovery.cutoff
    # P2-7 (review): validation samples must not overlap the
    # discovery observation window — discovery data cannot also
    # validate the hypothesis it suggested (anti self-证实).
    if _discovery_window_overlap(lesson, [m.kickoff_at for m in matches]):
        return _outcome(
            lesson,
            validator=validator,
            ok=False,
            reason="discovery_window_overlap",
        )
    baseline, reason, sources = _baseline_rate(lesson, ctx, cutoff)
    if baseline is None:
        return _outcome(
            lesson,
            validator=validator,
            ok=False,
            reason=reason,
            data_sources=sources,
        )
    k = sum(1 for m in matches if m.is_draw)
    core = binomial_core(
        k=k,
        n=len(matches),
        baseline=baseline,
        direction=h.direction,
        min_effect=h.min_effect,
    )
    windows = {
        "discovery_cutoff": cutoff,
        "validation": [
            min((m.kickoff_at for m in matches), default=None),
            max((m.kickoff_at for m in matches), default=None),
        ],
    }
    holdout = _rate_holdout(
        matches, baseline=baseline, direction=h.direction, min_effect=h.min_effect
    )
    aux = {"draws": k}
    if condition_label is not None:
        aux["condition"] = condition_label
    return _outcome(
        lesson,
        validator=validator,
        ok=True,
        reason=None,
        core=core,
        aux=aux,
        windows=windows,
        holdout=holdout,
        data_sources=sources + [f"football:{h.population.league}:{len(matches)}"],
    )


def validate_rate_comparison(
    lesson: Lesson, ctx: ValidationContext
) -> dict[str, Any]:
    h = lesson.hypothesis
    league = h.population.league
    if league is None or ctx.football_db is None:
        return _outcome(
            lesson,
            validator="rate_comparison",
            ok=False,
            reason="source_not_available",
        )
    matches = load_league_matches(
        ctx.football_db, league, kickoff_before=lesson.discovery.cutoff
    )
    if not matches:
        return _outcome(
            lesson,
            validator="rate_comparison",
            ok=False,
            reason="source_not_available",
            data_sources=[f"football:{league}:0"],
        )
    return _draw_rate_outcome(
        lesson, ctx, matches=matches, condition_label=None,
        validator="rate_comparison",
    )


def _team_season_draw_rates(
    matches: list[LeagueMatch],
) -> dict[tuple[str, str], tuple[int, int]]:
    """(team, season) → (draws, played) across the whole league."""
    rates: dict[tuple[str, str], tuple[int, int]] = {}
    for m in matches:
        for team in (m.home_team, m.away_team):
            d, p = rates.get((team, m.season), (0, 0))
            played = p + 1
            drew = d + (1 if m.is_draw else 0)
            rates[(team, m.season)] = (drew, played)
    return rates


def validate_conditional_rate(
    lesson: Lesson, ctx: ValidationContext
) -> dict[str, Any]:
    h = lesson.hypothesis
    league = h.population.league
    cond = h.condition
    if league is None or cond is None or ctx.football_db is None:
        return _outcome(
            lesson,
            validator="conditional_rate",
            ok=False,
            reason=(
                "source_not_available"
                if ctx.football_db is None
                else "invalid_spec"
            ),
        )
    matches = load_league_matches(
        ctx.football_db, league, kickoff_before=lesson.discovery.cutoff
    )
    if not matches:
        return _outcome(
            lesson,
            validator="conditional_rate",
            ok=False,
            reason="source_not_available",
        )
    # Prior-season per-team draw rates condition (#215 §2 example:
    # 双方历史平局率 >30% 时平局风险是否高于联赛 baseline).
    seasons = sorted({m.season for m in matches})
    if len(seasons) < 2:
        return _outcome(
            lesson,
            validator="conditional_rate",
            ok=False,
            reason="source_not_available",
            aux={"why": "conditional_rate needs >=2 seasons of prior history"},
        )
    conditional: list[LeagueMatch] = []
    for season_idx, season in enumerate(seasons):
        prior_season = seasons[season_idx - 1] if season_idx > 0 else None
        if prior_season is None:
            continue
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
    return _draw_rate_outcome(
        lesson,
        ctx,
        matches=conditional,
        condition_label=f"both_teams_prior_draw_rate_gt:{cond.threshold}",
        validator="conditional_rate",
    )


# -- model_calibration -------------------------------------------------------


def _ts_holdout(
    samples: list[tuple[str, float]],
    *,
    direction: str,
) -> dict[str, Any]:
    """Temporal split by decision-time halves (#215 §5)."""
    ordered = sorted(samples, key=lambda s: s[0])
    mid = len(ordered) // 2
    first, second = ordered[:mid], ordered[mid:]
    result: dict[str, Any] = {
        "split": "decision_ts",
        "n_first": len(first),
        "n_second": len(second),
        "same_direction": None,
        "collapse": None,
    }
    if not first or not second:
        result["insufficient"] = True
        return result
    m1 = fmean(v for _, v in first)
    m2 = fmean(v for _, v in second)
    e1 = m1 if direction == "greater" else -m1
    e2 = m2 if direction == "greater" else -m2
    result["effect_first"] = e1
    result["effect_second"] = e2
    result["same_direction"] = (e1 > 0) == (e2 > 0) and e2 > 0
    result["collapse"] = bool(e1 > 0 and e2 < 0.5 * e1)
    result["insufficient"] = False
    return result


def _discovery_window_overlap(lesson: Lesson, timestamps: list[str]) -> bool:
    """P2-7 (review): any validation sample inside the discovery
    observation window (samples before its end) is self-certification."""
    window = lesson.discovery.discovery_window
    if window is None:
        return False
    window_start, window_end = window
    # N-1 (review round 2): only samples INSIDE the window
    # (window_start <= ts < window_end) self-certify. Checking only
    # ts < window_end wrongly rejected any window whose end extends
    # past the discovery cutoff (rate_comparison / conditional_rate
    # load all matches with kickoff_before=cutoff).
    return any(window_start <= ts < window_end for ts in timestamps)


def _economics(
    ctx: ValidationContext, lesson: Lesson, bucket: tuple[float, float] | None
) -> dict[str, Any]:
    """Aux economics evidence (ROI/PnL) from the counterfactual ledger.

    #215 §2: calibration lessons must be judged with calibration error
    PLUS economics — a well-calibrated 45% bucket that loses money
    (negative edge) is still a bad entry zone.
    """
    if ctx.ledgers_db is None:
        return {"available": False}
    entries = load_settled_counterfactuals(
        ctx.ledgers_db, decided_before=lesson.discovery.cutoff
    )
    if bucket is not None:
        lo, hi = bucket
        entries = [e for e in entries if lo <= e.entry_cost < hi]
    if not entries:
        return {"available": False, "n": 0}
    roi = fmean(e.roi for e in entries)
    return {
        "available": True,
        "n": len(entries),
        "mean_roi": roi,
        "total_pnl": sum(e.settled_pnl for e in entries),
    }


def validate_model_calibration(
    lesson: Lesson, ctx: ValidationContext
) -> dict[str, Any]:
    h = lesson.hypothesis
    bucket = h.population.probability_bucket
    if ctx.ledgers_db is None:
        return _outcome(
            lesson,
            validator="model_calibration",
            ok=False,
            reason="source_not_available",
        )
    samples = load_settled_forecasts(
        ctx.ledgers_db, decided_before=lesson.discovery.cutoff
    )
    if bucket is not None:
        lo, hi = bucket
        samples = [s for s in samples if lo <= s.p_selected < hi]
    if _discovery_window_overlap(
        lesson, [s.decision_ts for s in samples]
    ):
        return _outcome(
            lesson,
            validator="model_calibration",
            ok=False,
            reason="discovery_window_overlap",
        )
    if not samples:
        return _outcome(
            lesson,
            validator="model_calibration",
            ok=False,
            reason="source_not_available",
            data_sources=["ledgers:forecast:0"],
        )
    n = len(samples)
    hits = sum(1 for s in samples if s.outcome == s.selected_outcome)
    hit_rate = hits / n
    mean_p = fmean(s.p_selected for s in samples)
    # Calibration error: realized minus forecast. Direction-aligned:
    # "greater" claims realized > forecast (underconfident);
    # "less" claims realized < forecast (overconfident).
    calibration_error = hit_rate - mean_p
    if h.direction == "greater":
        signed = calibration_error
        p_value = binom_upper_tail(hits, n, mean_p)
    else:
        signed = -calibration_error
        p_value = binom_lower_tail(hits, n, mean_p)
    se = math.sqrt(mean_p * (1.0 - mean_p) / n) if 0 < mean_p < 1 else 1e-9
    ci = normal_ci(signed, se)
    posterior = normal_posterior_gt(
        h.min_effect,
        sample_mean=signed,
        se=se,
        prior_mean=0.0,
        prior_sd=CALIBRATION_PRIOR_SD,
    )
    holdout = _ts_holdout(
        [
            (
                s.decision_ts,
                (1.0 if s.outcome == s.selected_outcome else 0.0) - s.p_selected,
            )
            for s in samples
        ],
        direction=h.direction,
    )
    economics = _economics(ctx, lesson, bucket)
    return _outcome(
        lesson,
        validator="model_calibration",
        ok=True,
        reason=None,
        core=CoreStats(
            n=n,
            effect_estimate=signed,
            ci_95=ci,
            p_value=p_value,
            posterior_probability_effect_gt_min=posterior,
            point_estimate=hit_rate,
            baseline=mean_p,
        ),
        aux={
            "hits": hits,
            "hit_rate": hit_rate,
            "mean_forecast_p": mean_p,
            "calibration_error": calibration_error,
            "economics": economics,
        },
        windows={
            "discovery_cutoff": lesson.discovery.cutoff,
            "validation": [
                min(s.decision_ts for s in samples),
                max(s.decision_ts for s in samples),
            ],
        },
        holdout=holdout,
        data_sources=[f"ledgers:forecast:{n}"],
    )


# -- trading_edge ------------------------------------------------------------


def validate_trading_edge(lesson: Lesson, ctx: ValidationContext) -> dict[str, Any]:
    h = lesson.hypothesis
    bucket = h.population.probability_bucket
    if ctx.ledgers_db is None:
        return _outcome(
            lesson, validator="trading_edge", ok=False,
            reason="source_not_available",
        )
    entries = load_settled_counterfactuals(
        ctx.ledgers_db, decided_before=lesson.discovery.cutoff
    )
    if bucket is not None:
        lo, hi = bucket
        entries = [e for e in entries if lo <= e.entry_cost < hi]
    if _discovery_window_overlap(
        lesson, [e.decision_ts for e in entries]
    ):
        return _outcome(
            lesson,
            validator="trading_edge",
            ok=False,
            reason="discovery_window_overlap",
        )
    if not entries:
        return _outcome(
            lesson,
            validator="trading_edge",
            ok=False,
            reason="source_not_available",
            data_sources=["ledgers:counterfactual:0"],
        )
    core = normal_core(
        values=[e.roi for e in entries],
        direction=h.direction,
        min_effect=h.min_effect,
        prior_sd=EDGE_PRIOR_SD,
    )
    holdout = _ts_holdout(
        [(e.decision_ts, e.roi) for e in entries], direction=h.direction
    )
    return _outcome(
        lesson,
        validator="trading_edge",
        ok=True,
        reason=None,
        core=core,
        aux={
            "total_pnl": sum(e.settled_pnl for e in entries),
            "mean_roi": core.point_estimate,
        },
        windows={
            "discovery_cutoff": lesson.discovery.cutoff,
            "validation": [
                min(e.decision_ts for e in entries),
                max(e.decision_ts for e in entries),
            ],
        },
        holdout=holdout,
        data_sources=[f"ledgers:counterfactual:{len(entries)}"],
    )


# -- process_invariant -------------------------------------------------------


def _check_warehouse_pit_provenance(
    ctx: ValidationContext, lesson: Lesson
) -> dict[str, Any]:
    if ctx.football_db is None or not Path(ctx.football_db).exists():
        return _outcome(
            lesson,
            validator="process_invariant",
            ok=False,
            reason="source_not_available",
        )
    conn = sqlite3.connect(f"file:{Path(ctx.football_db).resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT observed_at, fetched_at FROM feature_observations "
            "WHERE feature_key = 'final_score'"
        ).fetchall()
    except sqlite3.OperationalError:
        # P2-4 (review): a missing/unmigrated table is a data-source
        # problem, not a violation — fail closed per-lesson instead of
        # blowing up the whole validation batch.
        return _outcome(
            lesson,
            validator="process_invariant",
            ok=False,
            reason="source_not_available",
        )
    finally:
        conn.close()
    total = len(rows)
    violations = sum(
        1 for r in rows if str(r["observed_at"]) > str(r["fetched_at"])
    )
    h = lesson.hypothesis
    return {
        "validator": "process_invariant",
        "ok": True,
        "reason": None,
        "n": total,
        "effect_estimate": None,
        "min_effect": h.min_effect,
        "ci_95": None,
        "p_value": None,
        "posterior_probability_effect_gt_min": None,
        "point_estimate": None,
        "baseline": None,
        "aux": {"violations": violations},
        "windows": {"discovery_cutoff": lesson.discovery.cutoff},
        "holdout": None,
        "data_sources": [f"football:feature_observations:{total}"],
    }


_INVARIANT_CHECKS = {
    "warehouse_pit_provenance": _check_warehouse_pit_provenance,
}


def validate_process_invariant(
    lesson: Lesson, ctx: ValidationContext
) -> dict[str, Any]:
    name = lesson.hypothesis.params.get("invariant")
    check = _INVARIANT_CHECKS.get(name) if isinstance(name, str) else None
    if check is None:
        return _outcome(
            lesson,
            validator="process_invariant",
            ok=False,
            reason="invariant_check_not_available",
        )
    return check(ctx, lesson)


VALIDATORS = {
    "rate_comparison": validate_rate_comparison,
    "conditional_rate": validate_conditional_rate,
    "model_calibration": validate_model_calibration,
    "trading_edge": validate_trading_edge,
    "process_invariant": validate_process_invariant,
}


def run_validator(lesson: Lesson, ctx: ValidationContext) -> dict[str, Any]:
    fn = VALIDATORS.get(lesson.lesson_type.value)
    if fn is None:
        return _outcome(
            lesson, validator=str(lesson.lesson_type), ok=False,
            reason="validator_not_available",
        )
    return fn(lesson, ctx)
