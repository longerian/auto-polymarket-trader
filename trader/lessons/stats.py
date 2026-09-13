"""Pure-Python statistics for lesson confidence validation (#215).

No third-party numeric dependencies (scipy is NOT a project
dependency): every function below is implemented on the standard
library so validation results are exactly reproducible across
environments.

Contents:

- :func:`wilson_ci` — Wilson score interval for a binomial rate.
- :func:`binom_upper_tail` / :func:`binom_lower_tail` — exact
  binomial tail probabilities via log-gamma summation.
- :func:`beta_cdf` — regularized incomplete beta ``I_x(a, b)``
  (continued fraction), used for Beta-Binomial posterior shrinkage.
- :func:`normal_ci` / :func:`normal_posterior_gt` — normal-approx
  interval and posterior for continuous-effect metrics (ROI, edge).
- :func:`bh_adjust` — Benjamini-Hochberg FDR adjustment (#215 §4).
"""
from __future__ import annotations

import math
from collections.abc import Sequence

#: 95% two-sided z quantile.
Z_95 = 1.959963984540054


def wilson_ci(k: int, n: int, *, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval for ``k`` successes in ``n`` trials."""
    if n <= 0:
        return (0.0, 1.0)
    if k < 0 or k > n:
        raise ValueError(f"invalid successes k={k} for n={n}")
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = (
        z
        * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
        / denom
    )
    return (max(0.0, center - half), min(1.0, center + half))


def _log_choose(n: int, i: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)


def binom_upper_tail(k: int, n: int, p: float) -> float:
    """Exact ``P(X >= k)`` for ``X ~ Bin(n, p)`` (one-tailed)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if not 0.0 <= p <= 1.0:
        raise ValueError(f"p out of range: {p}")
    if p == 0.0:
        return 0.0 if k > 0 else 1.0
    if p == 1.0:
        return 1.0 if k <= n else 0.0
    q = 1.0 - p
    total = 0.0
    log_q = math.log(q)
    log_p = math.log(p)
    for i in range(k, n + 1):
        log_term = _log_choose(n, i) + i * log_p + (n - i) * log_q
        total += math.exp(log_term)
        if total > 1.0:
            return 1.0
    return min(1.0, total)


def binom_lower_tail(k: int, n: int, p: float) -> float:
    """Exact ``P(X <= k)`` for ``X ~ Bin(n, p)`` (one-tailed)."""
    if k >= n:
        return 1.0
    if k < 0:
        return 0.0
    return 1.0 - binom_upper_tail(k + 1, n, p)


def _betacf(a: float, b: float, x: float, *, max_iter: int = 300,
            eps: float = 3e-12) -> float:
    """Continued fraction for the incomplete beta (NR 6.4)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    """Regularized incomplete beta ``I_x(a, b)`` = Beta CDF at ``x``."""
    if a <= 0 or b <= 0:
        raise ValueError("beta params must be positive")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    front = math.exp(lbeta)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    # Symmetry: I_x(a,b) = 1 - I_{1-x}(b,a)
    front_sym = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + b * math.log(1.0 - x) + a * math.log(x)
    )
    return 1.0 - front_sym * _betacf(b, a, 1.0 - x) / b


def beta_posterior_gt(
    threshold: float,
    *,
    successes: int,
    n: int,
    prior_mean: float,
    prior_kappa: float,
) -> float:
    """``P(rate > threshold | data)`` under a Beta-Binomial model.

    Prior ``rate ~ Beta(prior_mean*kappa, (1-prior_mean)*kappa)``;
    shrinkage toward the prior mean protects small samples from
    extreme point estimates (issue #215 §3).
    """
    a = prior_mean * prior_kappa + successes
    b = (1.0 - prior_mean) * prior_kappa + (n - successes)
    return 1.0 - beta_cdf(threshold, a, b)


def beta_beta_diff_gt(
    threshold: float,
    a1: float,
    b1: float,
    a2: float,
    b2: float,
    *,
    grid: int = 2001,
) -> float:
    """``P(X - Y > threshold)`` for independent Beta posteriors.

    Deterministic Simpson-rule integration of the difference density
    over the shifted support; reproducible across environments.
    """
    if threshold <= -1.0:
        return 1.0
    if threshold >= 1.0:
        return 0.0
    lo = max(0.0, threshold)
    hi = min(1.0, 1.0 + threshold)
    if hi <= lo:
        return 0.0
    n_int = grid if grid % 2 == 1 else grid + 1
    step = (hi - lo) / (n_int - 1)
    total = 0.0
    for i in range(n_int):
        x = lo + i * step
        # density of Y = x - threshold under Beta(a2, b2) times
        # P(X > x) = 1 - BetaCDF(x; a1, b1)
        py = x - threshold
        if py <= 0.0 or py >= 1.0:
            weight = 0.0
        else:
            log_py = (
                (a2 - 1.0) * math.log(py)
                + (b2 - 1.0) * math.log(1.0 - py)
                + math.lgamma(a2 + b2) - math.lgamma(a2) - math.lgamma(b2)
            )
            weight = math.exp(log_py) * (1.0 - beta_cdf(x, a1, b1))
        coeff = 4.0 if i % 2 == 1 else (2.0 if 0 < i < n_int - 1 else 1.0)
        total += coeff * weight
    return min(1.0, max(0.0, total * step / 3.0))


def normal_ci(mean: float, se: float, *, z: float = Z_95) -> tuple[float, float]:
    """Two-sided normal-approximation interval."""
    return (mean - z * se, mean + z * se)


def normal_posterior_gt(
    threshold: float,
    *,
    sample_mean: float,
    se: float,
    prior_mean: float,
    prior_sd: float,
) -> float:
    """``P(effect > threshold | data)`` under a normal-normal model.

    Prior ``effect ~ N(prior_mean, prior_sd^2)`` — for economics
    metrics a mildly skeptical zero-centered prior keeps a short
    lucky streak from asserting a large edge.
    """
    if se <= 0:
        return 1.0 if sample_mean > threshold else 0.0
    prec_data = 1.0 / (se * se)
    prec_prior = 1.0 / (prior_sd * prior_sd)
    post_prec = prec_data + prec_prior
    post_mean = (prior_mean * prec_prior + sample_mean * prec_data) / post_prec
    post_sd = math.sqrt(1.0 / post_prec)
    z = (threshold - post_mean) / (post_sd * math.sqrt(2.0))
    return 0.5 * (1.0 - math.erf(z))


def bh_adjust(p_values: Sequence[float]) -> list[float]:
    """Benjamini-Hochberg adjusted q-values (step-up, monotone).

    Controls FDR at the same level the minimal q is compared against
    (issue #215 §4: batch exploratory hypotheses must record raw p,
    BH q and their batch id).
    """
    m = len(p_values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_values[i])
    q = [0.0] * m
    running_min = 1.0
    for rank in range(m, 0, -1):
        idx = order[rank - 1]
        val = min(1.0, p_values[idx] * m / rank)
        running_min = min(running_min, val)
        q[idx] = running_min
    return q
