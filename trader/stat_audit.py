"""Issue #135 Phase 1 (per #138 Stage 1): read-only statistical audit.

Deterministic + hermetic pure-Python implementation of the promotion
significance layer:

- paired bootstrap confidence intervals (percentile method);
- paired permutation test (sign-flip, two-sided);
- BSS / Brier / Log Loss improvement uncertainty (CI + p-value);
- ROI / net P&L paired difference CI;
- max drawdown bootstrap confidence interval.

Constraints (issue #138 Stage 1):
- Python-only (numpy; no network, no MCP, no Wolfram, no DB);
- fixed seed everywhere — identical inputs produce identical output;
- READ-ONLY analysis: this module computes evidence for the promotion
  report; it never changes research inputs, execution, λ or sizing;
- a non-significant result is reported verbatim as
  ``InsufficientEvidence`` ("insufficient evidence") and is never
  phrased in a way that could be read as a GO.

The heavy lifting is intentionally plain numpy over plain floats:
audit inputs are Decimal point metrics from
``trader.promotion_metrics_v2``; conversion to float happens exactly
once, here, and only for the resampling layer.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import numpy as np

#: Global fixed seed — every random procedure in this module is
#: deterministic. Change ONLY with a version bump of the audit block.
DEFAULT_SEED = 20260901

#: Bootstrap resample count. Large enough for 95% percentile CI
#: stability, small enough to keep CI runtime trivial (pure numpy).
DEFAULT_N_BOOT = 5000

#: Default permutation resample count for the sign-flip test.
DEFAULT_N_PERM = 10000

#: Two-sided default confidence level.
DEFAULT_ALPHA = 0.05

#: The canonical not-significant verdict. Semantic contract (#138
#: Stage 1 Done Gate): this can NEVER be interpreted as GO.
InsufficientEvidence = "insufficient evidence"

_VERDICT_SIGNIFICANT = "significant"


def _to_floats(values: Sequence[float]) -> np.ndarray:
    return np.asarray([float(v) for v in values], dtype=float)


def _round(value: float, places: int = 8) -> float:
    return round(float(value), places)


def statistical_significance_block(
    *,
    point_estimate: float | None,
    ci: tuple[float, float] | None,
    p_value: float | None,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Canonical point-estimate + CI/p-value block.

    Always carries BOTH the point estimate and the uncertainty; when
    any ingredient is missing (no samples, degenerate input) the
    verdict is ``insufficient evidence`` — never anything a reader
    could mistake for approval.
    """
    if point_estimate is None or ci is None or p_value is None:
        return {
            "point_estimate": None,
            "ci_low": None,
            "ci_high": None,
            "p_value": None,
            "alpha": alpha,
            "significant": False,
            "verdict": InsufficientEvidence,
            "note": "not enough settled samples for a significance claim",
        }
    ci_low, ci_high = ci
    # significant ⇔ CI excludes 0 on the improvement side AND p<alpha
    excludes_zero = (ci_low > 0.0) or (ci_high < 0.0)
    significant = bool(excludes_zero and p_value < alpha)
    return {
        "point_estimate": _round(point_estimate),
        "ci_low": _round(ci_low),
        "ci_high": _round(ci_high),
        "p_value": _round(p_value),
        "alpha": alpha,
        "significant": significant,
        "verdict": (_VERDICT_SIGNIFICANT if significant else InsufficientEvidence),
    }


# ── paired bootstrap CI ──────────────────────────────────────────────────


def paired_bootstrap_ci(
    diffs: Sequence[float],
    *,
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = DEFAULT_SEED,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Percentile bootstrap CI for the mean of PAIRED differences."""
    if len(diffs) == 0:
        return statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
    arr = _to_floats(diffs)
    rng = np.random.default_rng(seed)
    n = arr.size
    idx = rng.integers(0, n, size=(n_boot, n))
    means = arr[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2.0, 1.0 - alpha / 2.0])
    return {
        "point_estimate": _round(arr.mean()),
        "ci_low": _round(lo),
        "ci_high": _round(hi),
        "n": int(n),
        "n_boot": n_boot,
        "alpha": alpha,
    }


def bootstrap_ratio_ci(
    numerators: Sequence[float],
    denominators: Sequence[float],
    *,
    n_boot: int = DEFAULT_N_BOOT,
    seed: int = DEFAULT_SEED,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Percentile bootstrap CI for mean(num)/mean(den) (e.g. BSS)."""
    num = _to_floats(numerators)
    den = _to_floats(denominators)
    if num.size == 0 or den.size == 0:
        return {
            "point_estimate": None,
            "ci_low": None,
            "ci_high": None,
            "n": 0,
            "n_boot": n_boot,
            "alpha": alpha,
        }
    rng = np.random.default_rng(seed)
    n = num.size
    idx = rng.integers(0, n, size=(n_boot, n))
    num_means = num[idx].mean(axis=1)
    den_means = den[idx].mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratios = np.where(den_means != 0, num_means / den_means, np.nan)
    ratios = ratios[~np.isnan(ratios)]
    if ratios.size == 0:
        lo = hi = 0.0
    else:
        lo, hi = np.quantile(ratios, [alpha / 2.0, 1.0 - alpha / 2.0])
    point = float(num.mean() / den.mean()) if den.mean() != 0 else 0.0
    return {
        "point_estimate": _round(point),
        "ci_low": _round(lo),
        "ci_high": _round(hi),
        "n": int(n),
        "n_boot": n_boot,
        "alpha": alpha,
    }


# ── paired permutation test (sign-flip) ──────────────────────────────────


def paired_permutation_test(
    diffs: Sequence[float],
    *,
    n_perm: int = DEFAULT_N_PERM,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Two-sided sign-flip permutation test on paired differences.

    Null: the per-pair differences are symmetric about zero (exchange-
    able signs). Statistic: mean diff. Includes the observed statistic
    in the null count (``+1`` / ``+1`` correction) so an all-positive
    diff can never yield p=0.
    """
    if len(diffs) == 0:
        return {"p_value": None, "statistic": None, "n_perm": n_perm}
    arr = _to_floats(diffs)
    observed = abs(arr.mean())
    rng = np.random.default_rng(seed)
    signs = rng.choice((-1.0, 1.0), size=(n_perm, arr.size))
    null_means = (arr[None, :] * signs).mean(axis=1)
    extreme = int(np.sum(np.abs(null_means) >= observed - 1e-15))
    p = (extreme + 1) / (n_perm + 1)
    return {
        "p_value": _round(min(p, 1.0)),
        "statistic": _round(arr.mean()),
        "n": int(arr.size),
        "n_perm": n_perm,
    }


# ── max drawdown bootstrap CI ────────────────────────────────────────────


def _max_drawdown(pnls: np.ndarray) -> float:
    running = peak = dd = 0.0
    for p in pnls:
        running += float(p)
        peak = max(peak, running)
        dd = max(dd, peak - running)
    return dd


def max_drawdown_bootstrap_ci(
    pnls: Sequence[float],
    *,
    n_boot: int = 1000,
    seed: int = DEFAULT_SEED,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Bootstrap upper confidence bound for max drawdown.

    P0-3 (review 5074730772): the observed max drawdown is itself a
    random-sample statistic — a bootstrap replicate can draw a LUCKIER
    path with a SMALLER drawdown, so ``[observed, upper quantile]`` is
    NOT a two-sided confidence interval and the observed value must
    not be presented as a confidence lower bound. We therefore report
    ``point_estimate`` (observed path drawdown) plus a one-sided
    ``upper_confidence_bound`` (bootstrap quantile) with the method/
    assumption stated explicitly. No ci_low/ci_high keys are emitted.
    """
    if len(pnls) == 0:
        return {
            "point_estimate": None,
            "upper_confidence_bound": None,
            "n": 0,
            "n_boot": n_boot,
            "alpha": alpha,
            "method": "iid bootstrap upper bound",
            "verdict": InsufficientEvidence,
        }
    arr = _to_floats(pnls)
    rng = np.random.default_rng(seed)
    n = arr.size
    idx = rng.integers(0, n, size=(n_boot, n))
    dds = np.array([_max_drawdown(row) for row in arr[idx]])
    point = _max_drawdown(arr)
    # One-sided upper quantile: "how much worse could i.i.d.
    # resampling luck have made the drawdown". The observed value is
    # a point estimate, NOT a confidence lower bound.
    hi = max(point, float(np.quantile(dds, 1.0 - alpha)))
    return {
        "point_estimate": _round(point),
        "upper_confidence_bound": _round(hi),
        "n": int(n),
        "n_boot": n_boot,
        "alpha": alpha,
        "method": "iid bootstrap upper bound",
        "assumption": (
            "i.i.d. resampling of settled P&L; one-sided upper "
            "quantile around the observed path drawdown — NOT a "
            "two-sided confidence interval"
        ),
    }


# ── forecast-skill significance (BSS / Brier / Log Loss) ─────────────────


def _brier(probs: dict[str, float], winning: str) -> float:
    outcomes = ("home", "draw", "away")
    return sum((probs[o] - (1.0 if o == winning else 0.0)) ** 2 for o in outcomes)


def _log_loss(probs: dict[str, float], winning: str) -> float:
    p = max(probs[winning], 1e-12)
    return -math.log(p)


def skill_significance(
    samples: Sequence[Any],
    *,
    seed: int = DEFAULT_SEED,
    n_boot: int = DEFAULT_N_BOOT,
    n_perm: int = DEFAULT_N_PERM,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Paired significance of AI-vs-market forecast skill.

    Accepts ``trader.promotion_metrics_v2.ForecastSample`` objects
    (read-only). Computes per-sample PAIRED differences —
    ``brier_market − brier_ai`` (improvement, >0 = AI better) and
    ``log_loss_market − log_loss_ai`` — then:

    - point estimate + percentile bootstrap CI;
    - two-sided sign-flip permutation p-value;
    - BSS via the ratio bootstrap on the same per-sample components.
    """
    n = len(samples)
    if n == 0:
        empty = statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
        return {
            "n": 0,
            "method": "paired bootstrap + permutation",
            "seed": seed,
            "brier_improvement": empty,
            "log_loss_improvement": empty,
            "bss": empty,
        }

    def _p_dict(sample: Any) -> dict[str, float]:
        return {
            "home": float(sample.p_home),
            "draw": float(sample.p_draw),
            "away": float(sample.p_away),
        }

    def _q_dict(sample: Any) -> dict[str, float]:
        return {
            "home": float(sample.q_home),
            "draw": float(sample.q_draw),
            "away": float(sample.q_away),
        }

    brier_diffs: list[float] = []
    ll_diffs: list[float] = []
    brier_mkt: list[float] = []
    for s in samples:
        p, q = _p_dict(s), _q_dict(s)
        brier_diffs.append(_brier(q, s.outcome) - _brier(p, s.outcome))
        ll_diffs.append(_log_loss(q, s.outcome) - _log_loss(p, s.outcome))
        brier_mkt.append(_brier(q, s.outcome))

    out: dict[str, Any] = {
        "n": n,
        "method": "paired bootstrap + permutation",
        "seed": seed,
    }
    for key, diffs in (
        ("brier_improvement", brier_diffs),
        ("log_loss_improvement", ll_diffs),
    ):
        boot = paired_bootstrap_ci(diffs, n_boot=n_boot, seed=seed, alpha=alpha)
        perm = paired_permutation_test(diffs, n_perm=n_perm, seed=seed)
        block = statistical_significance_block(
            point_estimate=boot["point_estimate"],
            ci=(boot["ci_low"], boot["ci_high"]),
            p_value=perm["p_value"],
            alpha=alpha,
        )
        block["n"] = n
        out[key] = block

    # BSS = (mean brier_market − mean brier_ai) / mean brier_market,
    # bootstrap over the same per-sample pairs (paired by construction).
    ratio = bootstrap_ratio_ci(
        brier_diffs, brier_mkt, n_boot=n_boot, seed=seed, alpha=alpha
    )
    # significance for BSS: CI excludes 0 on the positive side
    bss_significant = bool(ratio["ci_low"] is not None and ratio["ci_low"] > 0)
    out["bss"] = {
        "point_estimate": ratio["point_estimate"],
        "ci_low": ratio["ci_low"],
        "ci_high": ratio["ci_high"],
        "alpha": alpha,
        "significant": bss_significant,
        "verdict": (_VERDICT_SIGNIFICANT if bss_significant else InsufficientEvidence),
        "note": ("BSS ratio bootstrap; no separate p-value (CI-based decision)"),
    }
    return out


# ── paired trading significance (ROI / net P&L difference) ───────────────


def _aggregate_net_diff(
    base_pnl: np.ndarray, chal_pnl: np.ndarray
) -> float:
    """Report-caliber net P&L difference: sum(chal) − sum(base)."""
    return float(chal_pnl.sum() - base_pnl.sum())


def _aggregate_roi_diff(
    base_pnl: np.ndarray,
    chal_pnl: np.ndarray,
    base_stake: np.ndarray,
    chal_stake: np.ndarray,
) -> float:
    """Report-caliber ROI difference: aggregate pnl/stake per side.

    Returns NaN when either side's total stake is zero (no executed
    capital on that side ⇒ aggregate ROI undefined for the comparison).
    """
    bs = float(base_stake.sum())
    cs = float(chal_stake.sum())
    with np.errstate(divide="ignore", invalid="ignore"):
        if bs <= 0.0 or cs <= 0.0:
            return float("nan")
    return float(chal_pnl.sum() / cs - base_pnl.sum() / bs)


def paired_trading_significance(
    baseline_pnls: Sequence[float],
    challenger_pnls: Sequence[float],
    *,
    baseline_stakes: Sequence[float] | None = None,
    challenger_stakes: Sequence[float] | None = None,
    seed: int = DEFAULT_SEED,
    n_boot: int = DEFAULT_N_BOOT,
    n_perm: int = DEFAULT_N_PERM,
    alpha: float = DEFAULT_ALPHA,
) -> dict[str, Any]:
    """Paired-cohort significance for net P&L / ROI differences.

    P0-1 (review 5074730772): the statistics are the SAME AGGREGATE
    caliber as the head-to-head report (``_paper_trading_metrics``):

    - net P&L difference = sum(challenger_pnl) − sum(baseline_pnl);
    - ROI difference = sum(chal_pnl)/sum(chal_stake) −
      sum(base_pnl)/sum(base_stake) (aggregate, NOT mean of
      per-market returns — with unequal stakes the two can differ
      in magnitude and even in sign).

    ``baseline_pnls[i]`` / ``challenger_pnls[i]`` (and the matching
    stakes) must refer to the SAME resolved forward cohort (paired
    head-to-head); the paired cohort index is the resampling unit.
    Each bootstrap replicate re-computes BOTH aggregate statistics on
    the resampled cohort index set, so CIs live on the same scale as
    the point estimates.

    Permutation null: for each cohort, independently and with
    probability 1/2 the ENTIRE (pnl, stake) tuple is swapped between
    baseline and challenger, then the aggregate statistics are
    recomputed (never a per-market return sign-flip). Positive
    difference ⇒ challenger better.
    """
    if len(baseline_pnls) != len(challenger_pnls):
        raise ValueError(
            "paired sequences must have equal length "
            f"({len(baseline_pnls)} != {len(challenger_pnls)})"
        )
    n = len(baseline_pnls)
    if n == 0:
        empty = statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
        return {
            "n": 0,
            "method": "paired-cohort aggregate bootstrap + swap permutation",
            "seed": seed,
            "net_pnl_difference": empty,
            "roi_difference": dict(
                empty, note="no paired cohorts for a ROI comparison"
            ),
        }
    base = _to_floats(baseline_pnls)
    chal = _to_floats(challenger_pnls)
    has_stakes = (
        baseline_stakes is not None
        and challenger_stakes is not None
        and len(baseline_stakes) == n
        and len(challenger_stakes) == n
    )
    if (
        baseline_stakes is not None
        and challenger_stakes is not None
        and (len(baseline_stakes) != n or len(challenger_stakes) != n)
    ):
        raise ValueError(
            "stake sequences must match the paired pnl length "
            f"({len(baseline_stakes)}/{len(challenger_stakes)} != {n})"
        )
    bs = _to_floats(baseline_stakes) if has_stakes else np.zeros(n)
    cs = _to_floats(challenger_stakes) if has_stakes else np.zeros(n)

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    net_reps = chal[idx].sum(axis=1) - base[idx].sum(axis=1)
    net_point = _aggregate_net_diff(base, chal)
    net_lo, net_hi = np.quantile(net_reps, [alpha / 2.0, 1.0 - alpha / 2.0])

    # Permutation: swap the WHOLE (pnl, stake) tuple per cohort.
    swap_rng = np.random.default_rng(seed + 1)
    swaps = swap_rng.integers(0, 2, size=(n_perm, n)).astype(bool)
    perm_net = (
        np.where(swaps, base, chal).sum(axis=1)
        - np.where(swaps, chal, base).sum(axis=1)
    )
    extreme = int(np.sum(np.abs(perm_net) >= abs(net_point) - 1e-12))
    net_p = (extreme + 1) / (n_perm + 1)

    out: dict[str, Any] = {
        "n": n,
        "method": "paired-cohort aggregate bootstrap + swap permutation",
        "seed": seed,
        "net_pnl_difference": statistical_significance_block(
            point_estimate=net_point,
            ci=(float(net_lo), float(net_hi)),
            p_value=net_p,
            alpha=alpha,
        ),
    }

    if not has_stakes:
        empty = statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
        out["roi_difference"] = dict(
            empty,
            note=(
                "stakes not provided — aggregate ROI difference is "
                "undefined, not proxied by per-market means"
            ),
        )
        return out

    # Aggregate ROI difference per replicate (same caliber as the
    # report): NaN when a replicate has zero total stake on a side.
    chal_pnl_rep = chal[idx].sum(axis=1)
    base_pnl_rep = base[idx].sum(axis=1)
    chal_stake_rep = cs[idx].sum(axis=1)
    base_stake_rep = bs[idx].sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        roi_reps = (
            np.where(chal_stake_rep > 0, chal_pnl_rep / chal_stake_rep, np.nan)
            - np.where(base_stake_rep > 0, base_pnl_rep / base_stake_rep, np.nan)
        )
    roi_point = _aggregate_roi_diff(base, chal, bs, cs)
    valid = roi_reps[~np.isnan(roi_reps)]
    if not np.isnan(roi_point) and valid.size > 0:
        roi_lo, roi_hi = np.quantile(valid, [alpha / 2.0, 1.0 - alpha / 2.0])
        # Permutation p-value for the aggregate ROI difference:
        # swap full (pnl, stake) tuples, recompute both sides' ROI.
        b_pnl_s = np.where(swaps, chal, base)
        c_pnl_s = np.where(swaps, base, chal)
        b_stake_s = np.where(swaps, cs, bs)
        c_stake_s = np.where(swaps, bs, cs)
        with np.errstate(divide="ignore", invalid="ignore"):
            perm_roi = (
                np.where(
                    c_stake_s.sum(axis=1) > 0,
                    c_pnl_s.sum(axis=1) / c_stake_s.sum(axis=1),
                    np.nan,
                )
                - np.where(
                    b_stake_s.sum(axis=1) > 0,
                    b_pnl_s.sum(axis=1) / b_stake_s.sum(axis=1),
                    np.nan,
                )
            )
        valid_perm = perm_roi[~np.isnan(perm_roi)]
        extreme_roi = int(
            np.sum(np.abs(valid_perm) >= abs(roi_point) - 1e-12)
        )
        roi_p = (extreme_roi + 1) / (valid_perm.size + 1) if valid_perm.size else 1.0
        out["roi_difference"] = statistical_significance_block(
            point_estimate=roi_point,
            ci=(float(roi_lo), float(roi_hi)),
            p_value=roi_p,
            alpha=alpha,
        )
    else:
        empty = statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
        out["roi_difference"] = dict(
            empty,
            note=(
                "zero aggregate stake on at least one side — aggregate "
                "ROI difference undefined"
            ),
        )
    return out


# ── report integration helper ─────────────────────────────────────────────


def promotion_statistical_significance(
    forecast_samples: Sequence[Any],
    trading_records: Sequence[Any],
    *,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Full ``statistical_significance`` block for the promotion report.

    Combines forecast-skill significance (Brier / Log Loss / BSS
    improvement, market-paired) with a max-drawdown bootstrap CI over
    the settled trading ledger. Pure function of its inputs.
    """
    block = skill_significance(forecast_samples, seed=seed)
    pnls = (
        [float(record.realized_pnl) for record in trading_records]
        if trading_records
        else []
    )
    block["max_drawdown"] = max_drawdown_bootstrap_ci(pnls, seed=seed)
    return block


_ = Decimal  # Decimal kept imported for doc clarity / future provenance
