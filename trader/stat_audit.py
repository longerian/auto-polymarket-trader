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
    """Bootstrap CI for max drawdown of the ordered P&L path.

    Resamples the settled P&L sequence (i.i.d. bootstrap, same path
    length) and reports the percentile CI of the resampled max
    drawdown — replacing the single point estimate with uncertainty.
    """
    if len(pnls) == 0:
        return {
            "point_estimate": None,
            "ci_low": None,
            "ci_high": None,
            "n": 0,
            "n_boot": n_boot,
            "alpha": alpha,
            "verdict": InsufficientEvidence,
        }
    arr = _to_floats(pnls)
    rng = np.random.default_rng(seed)
    n = arr.size
    idx = rng.integers(0, n, size=(n_boot, n))
    dds = np.array([_max_drawdown(row) for row in arr[idx]])
    point = _max_drawdown(arr)
    # Drawdown uncertainty is ONE-SIDED by nature: the observed path
    # gives the floor, and the bootstrap upper quantile answers "how
    # much worse could resampling luck have made it". The percentile
    # bootstrap of drawdown is upward-biased, so we report
    # [observed, upper quantile] instead of a symmetric interval.
    hi = max(point, float(np.quantile(dds, 1.0 - alpha / 2.0)))
    lo = point
    return {
        "point_estimate": _round(point),
        "ci_low": _round(lo),
        "ci_high": _round(hi),
        "n": int(n),
        "n_boot": n_boot,
        "alpha": alpha,
        "method": "one-sided upper bootstrap",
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
    """Paired CI + permutation test for net P&L / ROI differences.

    ``baseline_pnls[i]`` and ``challenger_pnls[i]`` must refer to the
    SAME market/cohort (paired head-to-head). Positive difference ⇒
    challenger better.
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
            "method": "paired bootstrap + permutation",
            "seed": seed,
            "net_pnl_difference": empty,
            "roi_difference": empty,
        }
    base = _to_floats(baseline_pnls)
    chal = _to_floats(challenger_pnls)
    pnl_diffs = chal - base
    pnl_boot = paired_bootstrap_ci(pnl_diffs, n_boot=n_boot, seed=seed, alpha=alpha)
    pnl_perm = paired_permutation_test(pnl_diffs, n_perm=n_perm, seed=seed)
    out: dict[str, Any] = {
        "n": n,
        "method": "paired bootstrap + permutation",
        "seed": seed,
        "net_pnl_difference": statistical_significance_block(
            point_estimate=pnl_boot["point_estimate"],
            ci=(pnl_boot["ci_low"], pnl_boot["ci_high"]),
            p_value=pnl_perm["p_value"],
            alpha=alpha,
        ),
    }

    # ROI difference: mean per-market return difference, paired
    if (
        baseline_stakes is not None
        and challenger_stakes is not None
        and len(baseline_stakes) == n
        and len(challenger_stakes) == n
    ):
        bs = _to_floats(baseline_stakes)
        cs = _to_floats(challenger_stakes)
        base_ret = np.where(bs > 0, base / np.where(bs == 0, 1, bs), 0.0)
        chal_ret = np.where(cs > 0, chal / np.where(cs == 0, 1, cs), 0.0)
        roi_diffs = chal_ret - base_ret
    else:
        roi_diffs = pnl_diffs  # degenerate: stakes unknown ⇒ P&L proxy
    roi_boot = paired_bootstrap_ci(roi_diffs, n_boot=n_boot, seed=seed, alpha=alpha)
    roi_perm = paired_permutation_test(roi_diffs, n_perm=n_perm, seed=seed)
    out["roi_difference"] = statistical_significance_block(
        point_estimate=roi_boot["point_estimate"],
        ci=(roi_boot["ci_low"], roi_boot["ci_high"]),
        p_value=roi_perm["p_value"],
        alpha=alpha,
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
