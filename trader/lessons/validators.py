"""Five typed validators for frozen lesson hypotheses (#215 §2).

Each lesson type gets its own validator — the binomial test is never
forced onto lessons it cannot answer. In particular, "p<0.50 不适合
入场" style lessons validate CALIBRATION ERROR + ECONOMICS (ROI /
edge / P&L from the forecast/counterfactual ledgers), never raw hit
rate vs 0.5 (#215 §2 explicit note).
"""
from __future__ import annotations

import json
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
from trader.lessons.market_words import statement_is_market_blind
from trader.lessons.spec import (
    DIRECTION_WORDLIST,
    DOMAIN_INSIGHT_LEAGUE_EXTENSIONS,
    DOMAIN_INSIGHT_N_MIN,
    DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS,
    DOMAIN_INSIGHT_REVALIDATE_EVERY_DAYS,
    EVIDENCE_SOURCE_RELIABILITY_WORDLIST,
    SCENE_WORDLIST,
    WAREHOUSE_LEAGUES,
    DomainInsightLesson,
    Lesson,
)
from trader.lessons.stats import (
    beta_beta_diff_gt,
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
    #: Standard error of the RAW (un-direction-aligned) point
    #: estimate — P1-B (convergence review): the drift reference must
    #: be recorded in the hypothesis metric's ORIGINAL units
    #: (drift_reference.raw_estimate / raw_se), never the
    #: direction-aligned effect.
    se: float | None = None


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
        se=se,
    )


def two_proportion_core(
    *,
    k1: int,
    n1: int,
    k2: int,
    n2: int,
    direction: str,
    min_effect: float,
) -> CoreStats:
    """Two-proportion inference (target rate vs SAMPLED peer baseline).

    P2-1 (final review): the peer rate is itself an estimate from
    ``n2`` observations, never a fixed ``p``. Effect = p1 - p2 with a
    two-proportion normal CI / one-tailed z-test, and the posterior is
    Beta-vs-Beta ``P(p_target - p_peer > min_effect)`` via deterministic
    grid integration (no sampling noise).
    """
    p1, p2 = k1 / n1, k2 / n2
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    if se == 0.0:
        se = 1e-9
    diff = p1 - p2 if direction == "greater" else p2 - p1
    z = diff / se
    p_value = 0.5 * (1.0 - math.erf(z / math.sqrt(2.0)))
    ci = normal_ci(diff, se)
    a1 = PRIOR_KAPPA * 0.5 + k1
    b1 = PRIOR_KAPPA * 0.5 + (n1 - k1)
    a2 = PRIOR_KAPPA * 0.5 + k2
    b2 = PRIOR_KAPPA * 0.5 + (n2 - k2)
    if direction == "greater":
        posterior = beta_beta_diff_gt(min_effect, a1, b1, a2, b2)
    else:
        # P1-D (convergence review): direction="less" asks
        # P(p_peer - p_target > +min_effect) — swap X/Y (peer becomes
        # the FIRST beta) but keep the threshold at +min_effect. The
        # old beta_beta_diff_gt(-min_effect, ...) computed
        # P(p_peer - p_target > -min_effect), inflating the posterior
        # near the threshold and possibly flipping a sub-0.90 case to
        # SUPPORTED.
        posterior = beta_beta_diff_gt(min_effect, a2, b2, a1, b1)
    return CoreStats(
        n=n1,
        effect_estimate=diff,
        ci_95=ci,
        p_value=p_value,
        posterior_probability_effect_gt_min=posterior,
        point_estimate=p1,
        baseline=p2,
        se=se,
    )


VALIDATION_FRACTION = 0.70


def validation_horizon(lesson: Lesson, ctx: ValidationContext) -> str:
    """P1-2 (convergence review 5190285322): ``discovery.cutoff`` is
    the hypothesis-freeze/discovery boundary, NOT a permanent upper
    bound for future revalidations. Validation runs at an explicit
    run horizon — normally the lifecycle ``now`` — and consumes all
    eligible evidence up to that horizon (the frozen discovery
    observation window remains excluded by
    ``_discovery_window_overlap``). When no horizon is supplied the
    discovery cutoff is the conservative fallback (validation "as of"
    the freeze time).
    """
    return ctx.now or lesson.discovery.cutoff


def temporal_validation_holdout_split(
    items: list[Any], *, ts_key: Any = None
) -> tuple[list[Any], list[Any]]:
    """P1-6 (final review): non-overlapping validation / holdout blocks.

    Samples are ordered by decision/kickoff time; the FIRST 70% form
    the validation block (the ONLY data used for primary estimation:
    effect / CI / p / posterior / q / comparator baseline), the LAST
    30% form the holdout block (used exclusively for replication —
    same-direction + no-collapse). One observation never appears in
    both blocks.
    """
    key = ts_key or (lambda x: x)
    ordered = sorted(items, key=key)
    cut = int(len(ordered) * VALIDATION_FRACTION)
    return ordered[:cut], ordered[cut:]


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
    drift_reference: dict[str, Any] | None = None,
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
        # P1-B (convergence review): the drift reference is stored in
        # the hypothesis metric's ORIGINAL (raw) units so runtime
        # drift — which observes the same raw statistic — can never be
        # sign-mismatched against a direction-aligned effect.
        "drift_reference": drift_reference,
    }


# -- rate_comparison / conditional_rate -------------------------------------


def _peer_window_counts(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    kickoff_after: str,
    kickoff_before: str,
) -> tuple[int, int, list[str]]:
    """P1-C (convergence review): peer draws/total inside the given
    TIME window, so the peer comparator is estimated on data
    time-aligned with the target block it is compared against.

    Returns ``(draws, total, sources)``.
    """
    peers = lesson.hypothesis.population.peer_leagues
    sources: list[str] = []
    draws = total = 0
    if ctx.football_db is not None:
        for league in peers:
            matches = load_league_matches(
                ctx.football_db,
                league,
                kickoff_before=kickoff_before,
                kickoff_after=kickoff_after,
            )
            sources.append(f"football:{league}:{len(matches)}")
            draws += sum(1 for m in matches if m.is_draw)
            total += len(matches)
    return draws, total, sources


def _rate_holdout(
    validation_matches: list[LeagueMatch],
    holdout_matches: list[LeagueMatch],
    *,
    validation_effect: float | None,
    holdout_effect: float | None,
) -> dict[str, Any]:
    """P1-6 holdout replication: holdout data ONLY replicates the
    direction/effect of the validation block; it never participated
    in primary estimation.

    P1-C (convergence review): both effects are computed against the
    comparator's OWN time window — ``validation_effect`` uses the
    validation-window comparator rate, ``holdout_effect`` uses a
    holdout-window comparator rate estimated independently from
    holdout-period peer/complement data. If the comparator has no
    holdout-period data the replication is ``insufficient`` (fail
    closed), never a fake pass against a stale validation baseline.
    """
    result: dict[str, Any] = {
        "split": "temporal",
        "n_validation": len(validation_matches),
        "n_holdout": len(holdout_matches),
        "same_direction": None,
        "collapse": None,
    }
    if (
        not validation_matches
        or not holdout_matches
        or validation_effect is None
        or holdout_effect is None
    ):
        result["insufficient"] = True
        return result
    e1, e2 = validation_effect, holdout_effect
    result["effect_validation"] = e1
    result["effect_holdout"] = e2
    # direction-aligned effects: same formula for both directions
    result["same_direction"] = (e1 > 0) == (e2 > 0) and e2 > 0
    # collapse: second-half effect below half of the first-half effect
    result["collapse"] = bool(e1 > 0 and e2 < 0.5 * e1)
    result["insufficient"] = False
    return result


def _aligned(rate: float, baseline: float, direction: str) -> float:
    return (rate - baseline) if direction == "greater" else (baseline - rate)


def _draw_rate_outcome(
    lesson: Lesson,
    ctx: ValidationContext,
    *,
    matches: list[LeagueMatch],
    condition_label: str | None,
    validator: str,
    complement_matches: list[LeagueMatch] | None = None,
    horizon: str | None = None,
) -> dict[str, Any]:
    h = lesson.hypothesis
    cutoff = lesson.discovery.cutoff
    horizon = horizon or cutoff
    # P1-b (targeted review 5190427951): discovery-window rows are
    # EXCLUDED from the eligible population (they cannot validate
    # the hypothesis they suggested) — their mere presence in the
    # loaded history no longer poisons the whole validation.
    matches, discovery_excluded = _exclude_discovery_window(
        lesson, matches, ts_key=lambda m: m.kickoff_at
    )
    if complement_matches is not None:
        complement_matches, _ = _exclude_discovery_window(
            lesson, complement_matches, ts_key=lambda m: m.kickoff_at
        )
    # fail-closed post-filter invariant
    if _discovery_window_overlap(lesson, [m.kickoff_at for m in matches]):
        return _outcome(
            lesson,
            validator=validator,
            ok=False,
            reason="discovery_window_overlap",
        )
    # P1-6 (final review): non-overlapping validation/holdout blocks;
    # primary estimation (effect/CI/p/posterior + comparator baseline)
    # uses the VALIDATION block only.
    validation_matches, holdout_matches = temporal_validation_holdout_split(
        matches, ts_key=lambda m: m.kickoff_at
    )
    if not validation_matches:
        return _outcome(
            lesson,
            validator=validator,
            ok=False,
            reason="source_not_available",
            data_sources=[f"football:{h.population.league}:0"],
        )
    holdout_start = (
        holdout_matches[0].kickoff_at if holdout_matches else horizon
    )
    comp = h.comparator
    k = sum(1 for m in validation_matches if m.is_draw)
    r_val = k / len(validation_matches)
    aux_peer: dict[str, Any] = {}
    sources: list[str] = [f"football:{h.population.league}:{len(matches)}"]
    holdout_effect: float | None = None
    if comp.type == "same_league_complement":
        # P2-1 (convergence review): the frozen statement compares the
        # conditional subset against the SAME league's complement
        # (matches with conditioning info that do NOT satisfy the
        # condition) — never peer leagues. Validation and holdout use
        # the SAME semantics, each on its own time block.
        if complement_matches is None:
            return _outcome(
                lesson, validator=validator, ok=False, reason="invalid_spec"
            )
        c_val = [
            m for m in complement_matches if m.kickoff_at < holdout_start
        ]
        c_hold = [
            m for m in complement_matches if m.kickoff_at >= holdout_start
        ]
        if not c_val:
            return _outcome(
                lesson,
                validator=validator,
                ok=False,
                reason="source_not_available",
                data_sources=[
                    f"football:{h.population.league}:complement:0"
                ],
            )
        k_cv = sum(1 for m in c_val if m.is_draw)
        n_cv = len(c_val)
        baseline = k_cv / n_cv
        core = two_proportion_core(
            k1=k,
            n1=len(validation_matches),
            k2=k_cv,
            n2=n_cv,
            direction=h.direction,
            min_effect=h.min_effect,
        )
        aux_peer = {
            "comparator": "same_league_complement",
            "complement_k_validation": k_cv,
            "complement_n_validation": n_cv,
            "complement_k_holdout": sum(1 for m in c_hold if m.is_draw),
            "complement_n_holdout": len(c_hold),
        }
        sources.append(
            f"football:{h.population.league}:complement:{n_cv}/{len(c_hold)}"
        )
        if holdout_matches and c_hold:
            r_hold = (
                sum(1 for m in holdout_matches if m.is_draw)
                / len(holdout_matches)
            )
            r_c_hold = aux_peer["complement_k_holdout"] / len(c_hold)
            holdout_effect = _aligned(r_hold, r_c_hold, h.direction)
    elif comp.type == "peer_leagues":
        peers = h.population.peer_leagues
        if not peers:
            return _outcome(
                lesson, validator=validator, ok=False, reason="invalid_spec"
            )
        if ctx.football_db is None:
            return _outcome(
                lesson,
                validator=validator,
                ok=False,
                reason="source_not_available",
            )
        # P1-C (convergence review): the peer comparator is split on
        # the TARGET's validation/holdout time boundary. Primary
        # two-proportion inference uses target_validation vs
        # peers_validation; the holdout effect is target_holdout vs
        # peers_holdout — a genuine independent replication. If the
        # peers drift in the holdout window too, the holdout lift
        # correctly collapses instead of fake-passing against the
        # stale validation baseline.
        val_start = validation_matches[0].kickoff_at
        k_pv, n_pv, peer_sources = _peer_window_counts(
            lesson,
            ctx,
            kickoff_after=val_start,
            kickoff_before=holdout_start,
        )
        k_ph, n_ph, _ = _peer_window_counts(
            lesson,
            ctx,
            kickoff_after=holdout_start,
            kickoff_before=horizon,
        )
        sources.extend(peer_sources)
        if n_pv == 0:
            return _outcome(
                lesson,
                validator=validator,
                ok=False,
                reason="source_not_available",
                data_sources=peer_sources,
            )
        baseline = k_pv / n_pv
        core = two_proportion_core(
            k1=k,
            n1=len(validation_matches),
            k2=k_pv,
            n2=n_pv,
            direction=h.direction,
            min_effect=h.min_effect,
        )
        aux_peer = {
            "peer_k_validation": k_pv,
            "peer_n_validation": n_pv,
            "peer_k_holdout": k_ph,
            "peer_n_holdout": n_ph,
        }
        if holdout_matches and n_ph:
            r_hold = (
                sum(1 for m in holdout_matches if m.is_draw)
                / len(holdout_matches)
            )
            holdout_effect = _aligned(r_hold, k_ph / n_ph, h.direction)
    else:
        if comp.value is None:
            return _outcome(
                lesson, validator=validator, ok=False, reason="invalid_spec"
            )
        baseline = comp.value
        core = binomial_core(
            k=k,
            n=len(validation_matches),
            baseline=baseline,
            direction=h.direction,
            min_effect=h.min_effect,
        )
        if holdout_matches:
            r_hold = (
                sum(1 for m in holdout_matches if m.is_draw)
                / len(holdout_matches)
            )
            holdout_effect = _aligned(r_hold, baseline, h.direction)
    validation_effect = _aligned(r_val, baseline, h.direction)
    windows = {
        "discovery_cutoff": cutoff,
        # P1-2: record the ACTUAL data horizon this validation
        # consumed (normally the lifecycle run time, not the frozen
        # discovery cutoff) so revalidations are auditable.
        "validation_as_of": horizon,
        "validation": [
            validation_matches[0].kickoff_at,
            validation_matches[-1].kickoff_at,
        ],
        "holdout": [
            holdout_matches[0].kickoff_at if holdout_matches else None,
            holdout_matches[-1].kickoff_at if holdout_matches else None,
        ],
    }
    holdout = _rate_holdout(
        validation_matches,
        holdout_matches,
        validation_effect=validation_effect,
        holdout_effect=holdout_effect,
    )
    aux = {
        "draws": k,
        "n_total_observed": len(matches),
        "discovery_window_excluded": discovery_excluded,
        **aux_peer,
    }
    if condition_label is not None:
        aux["condition"] = condition_label
    # P1-3 (convergence review 5190285322): for NON-constant
    # comparators the frozen hypothesis is the RELATIVE effect
    # (target − comparator), so the drift reference must anchor the
    # relative effect, never the target rate alone.
    drift_reference = None
    if comp.type in ("peer_leagues", "same_league_complement") and core.se:
        drift_reference = {
            "metric": "relative_rate_effect",
            "raw_estimate": validation_effect,
            "raw_se": core.se,
        }
    return _outcome(
        lesson,
        validator=validator,
        ok=True,
        reason=None,
        core=core,
        aux=aux,
        windows=windows,
        holdout=holdout,
        data_sources=sources,
        drift_reference=drift_reference,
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
    horizon = validation_horizon(lesson, ctx)
    matches = load_league_matches(
        ctx.football_db, league, kickoff_before=horizon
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
        validator="rate_comparison", horizon=horizon,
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


def replay_condition_matches(
    lesson: Lesson, matches: list[LeagueMatch]
) -> tuple[list[LeagueMatch], list[LeagueMatch]]:
    """Replay the frozen prior-season condition over ``matches``:
    returns ``(conditional, complement)`` — matches whose BOTH teams'
    prior-season draw rate exceeds the frozen threshold, and the
    remaining eligible matches (conditioning info available). Shared
    by the validator and the drift scanner so both answer the SAME
    question on the SAME replay."""
    cond = lesson.hypothesis.condition
    if cond is None:
        return [], []
    # Prior-season per-team draw rates condition (#215 §2 example:
    # 双方历史平局率 >30% 时平局风险是否高于联赛 baseline).
    seasons = sorted({m.season for m in matches})
    conditional: list[LeagueMatch] = []
    # P2-1 (convergence review): for same_league_complement the
    # comparator population is the SAME league's eligible matches
    # (conditioning info available) that do NOT satisfy the frozen
    # condition — computed on the same per-season prior-rate replay,
    # so statement / fingerprint / validator answer one question.
    complement: list[LeagueMatch] = []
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
            else:
                complement.append(m)
    return conditional, complement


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
    horizon = validation_horizon(lesson, ctx)
    matches = load_league_matches(
        ctx.football_db, league, kickoff_before=horizon
    )
    if not matches:
        return _outcome(
            lesson,
            validator="conditional_rate",
            ok=False,
            reason="source_not_available",
        )
    if len(sorted({m.season for m in matches})) < 2:
        return _outcome(
            lesson,
            validator="conditional_rate",
            ok=False,
            reason="source_not_available",
            aux={"why": "conditional_rate needs >=2 seasons of prior history"},
        )
    conditional, complement = replay_condition_matches(lesson, matches)
    return _draw_rate_outcome(
        lesson,
        ctx,
        matches=conditional,
        condition_label=f"both_teams_prior_draw_rate_gt:{cond.threshold}",
        validator="conditional_rate",
        complement_matches=(
            complement
            if h.comparator.type == "same_league_complement"
            else None
        ),
        horizon=horizon,
    )


# -- model_calibration -------------------------------------------------------


def _ts_holdout(
    validation_samples: list[tuple[str, float]],
    holdout_samples: list[tuple[str, float]],
    *,
    direction: str,
) -> dict[str, Any]:
    """P1-6 holdout replication over pre-split blocks (no double use)."""
    result: dict[str, Any] = {
        "split": "decision_ts",
        "n_validation": len(validation_samples),
        "n_holdout": len(holdout_samples),
        "same_direction": None,
        "collapse": None,
    }
    if not validation_samples or not holdout_samples:
        result["insufficient"] = True
        return result
    m1 = fmean(v for _, v in validation_samples)
    m2 = fmean(v for _, v in holdout_samples)
    e1 = m1 if direction == "greater" else -m1
    e2 = m2 if direction == "greater" else -m2
    result["effect_validation"] = e1
    result["effect_holdout"] = e2
    result["same_direction"] = (e1 > 0) == (e2 > 0) and e2 > 0
    result["collapse"] = bool(e1 > 0 and e2 < 0.5 * e1)
    result["insufficient"] = False
    return result


def _exclude_discovery_window(
    lesson: Lesson, items: list, ts_key
) -> tuple[list, int]:
    """Targeted review 5190427951 P1-b: EXCLUDE samples inside the
    frozen ``discovery_window`` from the eligible validation
    population instead of rejecting the whole run. Under the
    full-history ``validation_horizon`` the discovery rows live in
    the same warehouse/ledger forever, so "any overlap ⇒
    INCONCLUSIVE" made real lessons permanently unvalidatable — the
    contract says the window is *excluded*, not that its presence
    poisons the run. Returns ``(eligible_items, excluded_count)``."""
    window = lesson.discovery.discovery_window
    if window is None:
        return items, 0
    window_start, window_end = window
    kept = [
        x for x in items if not (window_start <= ts_key(x) < window_end)
    ]
    return kept, len(items) - len(kept)


def _discovery_window_overlap(lesson: Lesson, timestamps: list[str]) -> bool:
    """Post-filter fail-closed invariant: after
    ``_exclude_discovery_window`` no eligible sample may lie inside
    the discovery observation window (samples before its end would
    be self-certification)."""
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
        ctx.ledgers_db, decided_before=validation_horizon(lesson, ctx)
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
    horizon = validation_horizon(lesson, ctx)
    samples = load_settled_forecasts(
        ctx.ledgers_db, decided_before=horizon
    )
    if bucket is not None:
        lo, hi = bucket
        samples = [s for s in samples if lo <= s.p_selected < hi]
    # P1-b (targeted review 5190427951): exclude discovery-window
    # rows instead of rejecting the whole run on their presence.
    samples, discovery_excluded = _exclude_discovery_window(
        lesson, samples, ts_key=lambda s: s.decision_ts
    )
    # fail-closed post-filter invariant
    if _discovery_window_overlap(lesson, [s.decision_ts for s in samples]):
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
    # P1-6: primary estimation over the VALIDATION block only.
    validation_samples, holdout_samples = temporal_validation_holdout_split(
        samples, ts_key=lambda s: s.decision_ts
    )
    if not validation_samples:
        return _outcome(
            lesson,
            validator="model_calibration",
            ok=False,
            reason="source_not_available",
            data_sources=["ledgers:forecast:0"],
        )
    n = len(validation_samples)
    hits = sum(1 for s in validation_samples if s.outcome == s.selected_outcome)
    hit_rate = hits / n
    mean_p = fmean(s.p_selected for s in validation_samples)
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
            for s in validation_samples
        ],
        [
            (
                s.decision_ts,
                (1.0 if s.outcome == s.selected_outcome else 0.0) - s.p_selected,
            )
            for s in holdout_samples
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
            "n_total_observed": len(samples),
            "discovery_window_excluded": discovery_excluded,
            "economics": economics,
        },
        windows={
            "discovery_cutoff": lesson.discovery.cutoff,
            "validation_as_of": horizon,
            "validation": [
                validation_samples[0].decision_ts,
                validation_samples[-1].decision_ts,
            ],
            "holdout": [
                holdout_samples[0].decision_ts if holdout_samples else None,
                holdout_samples[-1].decision_ts if holdout_samples else None,
            ],
        },
        holdout=holdout,
        data_sources=[f"ledgers:forecast:{n}"],
        # P1-B: raw-unit drift reference — the runtime observes the
        # RAW calibration residual (realized hit minus forecast p), so
        # the artifact records exactly that quantity (never the
        # direction-aligned effect, whose sign flips for "less").
        drift_reference={
            "metric": "calibration_residual",
            "raw_estimate": calibration_error,
            "raw_se": se,
        },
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
    horizon = validation_horizon(lesson, ctx)
    entries = load_settled_counterfactuals(
        ctx.ledgers_db, decided_before=horizon
    )
    if bucket is not None:
        lo, hi = bucket
        entries = [e for e in entries if lo <= e.entry_cost < hi]
    # P1-b (targeted review 5190427951): exclude discovery-window
    # rows instead of rejecting the whole run on their presence.
    entries, discovery_excluded = _exclude_discovery_window(
        lesson, entries, ts_key=lambda e: e.decision_ts
    )
    # fail-closed post-filter invariant
    if _discovery_window_overlap(lesson, [e.decision_ts for e in entries]):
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
    validation_entries, holdout_entries = temporal_validation_holdout_split(
        entries, ts_key=lambda e: e.decision_ts
    )
    if not validation_entries:
        return _outcome(
            lesson,
            validator="trading_edge",
            ok=False,
            reason="source_not_available",
            data_sources=["ledgers:counterfactual:0"],
        )
    core = normal_core(
        values=[e.roi for e in validation_entries],
        direction=h.direction,
        min_effect=h.min_effect,
        prior_sd=EDGE_PRIOR_SD,
    )
    holdout = _ts_holdout(
        [(e.decision_ts, e.roi) for e in validation_entries],
        [(e.decision_ts, e.roi) for e in holdout_entries],
        direction=h.direction,
    )
    return _outcome(
        lesson,
        validator="trading_edge",
        ok=True,
        reason=None,
        core=core,
        aux={
            "total_pnl": sum(e.settled_pnl for e in validation_entries),
            "mean_roi": core.point_estimate,
            "n_total_observed": len(entries),
            "discovery_window_excluded": discovery_excluded,
        },
        windows={
            "discovery_cutoff": lesson.discovery.cutoff,
            "validation_as_of": horizon,
            "validation": [
                validation_entries[0].decision_ts,
                validation_entries[-1].decision_ts,
            ],
            "holdout": [
                holdout_entries[0].decision_ts if holdout_entries else None,
                holdout_entries[-1].decision_ts if holdout_entries else None,
            ],
        },
        holdout=holdout,
        data_sources=[f"ledgers:counterfactual:{len(entries)}"],
        # P1-B: raw-unit drift reference — the runtime observes RAW
        # per-market ROI; direction="less" lessons would otherwise be
        # compared against a negated (sign-flipped) reference band.
        drift_reference={
            "metric": "mean_roi",
            "raw_estimate": core.point_estimate,
            "raw_se": core.se,
        },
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
    from trader.lessons.spec import spec_contract_violation

    violation = spec_contract_violation(lesson)
    if violation is not None:
        return _outcome(
            lesson, validator=str(lesson.lesson_type), ok=False,
            reason=violation,
        )
    fn = VALIDATORS.get(lesson.lesson_type.value)
    if fn is None:
        return _outcome(
            lesson, validator=str(lesson.lesson_type), ok=False,
            reason="validator_not_available",
        )
    return fn(lesson, ctx)


# -- #302 domain_insight -----------------------------------------------------


def journal_domain_insight_drop(payload: dict[str, Any]) -> None:
    """#302 PR-D2 fail-open 丢弃路径的 journal 钩子：提炼器异常/
    词表外丢弃只写 ``logs/operation-failures.log``（JSON 行，与
    diag_log 同文件、不同格式），绝不抛出、绝不阻塞复盘主链。
    pytest 下不落盘（同 diag_log 契约，防测试污染真实日志）。"""
    import os

    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    try:
        from datetime import UTC, datetime
        from pathlib import Path

        line = (
            datetime.now(tz=UTC).isoformat()
            + " domain_insight_drop "
            + json.dumps(payload, sort_keys=True, ensure_ascii=False)
            + "\n"
        )
        Path("logs").mkdir(parents=True, exist_ok=True)
        with open("logs/operation-failures.log", "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        return
    return None


def domain_insight_contract_violation(
    lesson: DomainInsightLesson,
) -> str | None:
    """#302 domain_insight 结构契约校验（fail-closed，镜像统计类
    ``spec_contract_violation`` 的 reason 语义）。返回机器可读违规
    原因，或 None 表示通过。

    校验项（#302 设计稿 §3.2/§4）：

    - scene / direction 在受控词表内（词表外 → 拒绝）；
    - league 在 WAREHOUSE_LEAGUES 或显式扩展域内；
    - evidence_chain 非空且每条含 market_id + pre/post claim hash
      引用 + source_reliability ∈ 受控词表；
    - judgement.statement 过市场词 fail-closed 校验（复用 #253
      价格词表，命中整条拒绝，绝不部分删改成误导文本）。
    """
    h = lesson.hypothesis
    if h.scenario.scene not in SCENE_WORDLIST:
        return f"invalid_spec:scene_not_in_wordlist:{h.scenario.scene}"
    if h.judgement.direction not in DIRECTION_WORDLIST:
        return (
            f"invalid_spec:direction_not_in_wordlist:{h.judgement.direction}"
        )
    if h.scenario.league not in (
        WAREHOUSE_LEAGUES | DOMAIN_INSIGHT_LEAGUE_EXTENSIONS
    ):
        return f"invalid_spec:league_outside_domain:{h.scenario.league}"
    if not h.evidence_chain:
        return "invalid_spec:evidence_chain_empty"
    # P0 (review 5769882915): duplicate market_ids inside one chain
    # would inflate the cohort n without statistical strength —
    # fail-closed here too (the distiller drops earlier with
    # ``evidence_chain_duplicate_market``; this is the registry-side
    # defense in depth for direct machine ingest).
    seen_markets: set[str] = set()
    for item in h.evidence_chain:
        if not item.market_id:
            return "invalid_spec:evidence_chain_missing_market_id"
        if item.market_id in seen_markets:
            return (
                "invalid_spec:evidence_chain_duplicate_market:"
                f"{item.market_id}"
            )
        seen_markets.add(item.market_id)
        if not item.pre_match_claim_ref:
            return "invalid_spec:evidence_chain_missing_pre_match_claim_ref"
        if not item.post_match_claim_ref:
            return "invalid_spec:evidence_chain_missing_post_match_claim_ref"
        if item.source_reliability not in EVIDENCE_SOURCE_RELIABILITY_WORDLIST:
            return (
                "invalid_spec:source_reliability_not_in_wordlist:"
                f"{item.source_reliability}"
            )
    if not statement_is_market_blind(h.judgement.statement):
        return "invalid_spec:price_vocabulary_in_statement"
    if not h.judgement.confidence_basis:
        return "invalid_spec:missing_confidence_basis"
    # P2-1 (review): n_min 冻结锚定 — 必须等于 DOMAIN_INSIGHT_N_MIN，
    # 防止构造方把 n_min 调低自证（pydantic Field ge=1 允许 1~9）。
    if h.validation.n_min != DOMAIN_INSIGHT_N_MIN:
        return f"invalid_spec:n_min_not_frozen:{h.validation.n_min}"
    # P2-2 (review): revalidate_every_days 冻结锚定 — 白名单仅两值：
    # team_profile 为空 → 180；非空 → 90。任意值拒绝。
    expected_revalidate = (
        DOMAIN_INSIGHT_PROFILE_REVALIDATE_EVERY_DAYS
        if h.scenario.team_profile
        else DOMAIN_INSIGHT_REVALIDATE_EVERY_DAYS
    )
    if h.validation.revalidate_every_days != expected_revalidate:
        return (
            "invalid_spec:revalidate_every_days_not_frozen:"
            f"{h.validation.revalidate_every_days}!={expected_revalidate}"
        )
    return None


def validate_domain_insight(
    lesson: DomainInsightLesson, ctx: ValidationContext
) -> dict[str, Any]:
    """#302 domain_insight 单条结构校验器（cohort 门控见 gate.py 的
    ``evaluate_scenario_cohort_gate``，PR-D1 不做数据侧 cohort 统计 —
    那需要 PR-D2 的提炼器喂入 evidence_chain）。结构违规 →
    ok=False + reason；通过则返回 n=evidence_chain 长度的占位 outcome
    （gate 判定由 scenario_cohort 聚合驱动，此处仅记录链长）。"""
    from trader.lessons.spec import domain_insight_fingerprint

    violation = domain_insight_contract_violation(lesson)
    if violation is not None:
        journal_domain_insight_drop(
            {"event": "domain_insight_rejected", "reason": violation}
        )
        return {
            "validator": "domain_insight",
            "ok": False,
            "reason": violation,
            "n": 0,
            "effect_estimate": None,
            "min_effect": None,
            "ci_95": None,
            "p_value": None,
            "posterior_probability_effect_gt_min": None,
            "point_estimate": None,
            "baseline": None,
            "aux": {
                # P3-4 (review): 任何 contract 违规统一不计算
                # fingerprint（置 None）— 指纹只对结构合法的 lesson
                # 有意义，消除「仅 league 违规才置 None」的不对称。
                "fingerprint": None,
                "evidence_chain_length": len(lesson.hypothesis.evidence_chain),
            },
            "windows": {"discovery_cutoff": lesson.discovery.cutoff},
            "holdout": None,
            "data_sources": [],
            "drift_reference": None,
        }
    return {
        "validator": "domain_insight",
        "ok": True,
        "reason": None,
        "n": len(lesson.hypothesis.evidence_chain),
        "effect_estimate": None,
        "min_effect": None,
        "ci_95": None,
        "p_value": None,
        "posterior_probability_effect_gt_min": None,
        "point_estimate": None,
        "baseline": None,
        "aux": {
            "fingerprint": domain_insight_fingerprint(lesson),
            "evidence_chain_length": len(lesson.hypothesis.evidence_chain),
            "validation_method": lesson.hypothesis.validation.method,
            "n_min": lesson.hypothesis.validation.n_min,
        },
        "windows": {"discovery_cutoff": lesson.discovery.cutoff},
        "holdout": None,
        "data_sources": [
            f"attribution:{i.market_id}" for i in lesson.hypothesis.evidence_chain
        ],
        "drift_reference": None,
    }
