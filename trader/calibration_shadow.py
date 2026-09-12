"""Issue #135 Phase 2: probability-calibrator SHADOW pipeline (per #181).

READ-ONLY, reporting-only shadow evaluation of probability calibration
(isotonic / Platt) over settled ``forecast_ledger`` samples. This module
NEVER writes to any ledger or production DB, never touches
``trader.calibration.IdentityCalibrator``, ``blend_p_trade``,
``pipeline_v2``, λ, sizing or the scheduler. Fitted parameters are
persisted ONLY inside the shadow report JSON, explicitly marked
``shadow only, not wired``.

Implementation constraints (#181 / #138 precedent):
- pure numpy, zero new dependencies (follows ``trader/stat_audit.py``);
- deterministic: fixed seed everywhere, no wall-clock content in the
  report — identical DB input produces byte-identical JSON;
- hermetic evaluation core: everything below ``load_settled_samples``
  is a pure function of plain data, no DB / network / Wolfram / MCP;
- time-order aware: expanding-window CV only, never a random shuffle
  split (#181 §5);
- regime hard constraints (#181 §6/§5):
  * ``REGIME_B_BOUNDARY`` splits samples by ``decision_ts``;
  * Regime A (before the boundary) may only produce a PIPELINE
    DRY-RUN — every significance block is disarmed to
    ``dry-run only, no significance claims`` and can never be read
    as GO (stat_audit ``InsufficientEvidence`` contract);
  * Regime B (current settled n=0) must fail safe as
    ``n=0, insufficient`` while the pipeline itself stays functional;
  * A+B mixed fitting is rejected fail-closed.

Calibration target semantics: we fit ONE unified curve of
``p_raw(selected_outcome) → P(hit | selected_outcome)`` rather than
per-outcome (H/D/A) curves. Rationale (docstring contract): with the
current settled sample budget (~47 rows) per-outcome curves would have
~15 samples each — far too few to fit, and the three class
probabilities share the same [0,1] "probability of being right"
semantics, so pooling is the only statistically defensible day-0
choice. A per-outcome split is deferred until the settled budget
grows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np

from trader.stat_audit import (
    DEFAULT_ALPHA,
    InsufficientEvidence,
    bootstrap_ratio_ci,
    paired_bootstrap_ci,
    paired_permutation_test,
    statistical_significance_block,
)

#: Global fixed seed — identical inputs produce identical reports.
#: Change ONLY with a calibration_version bump.
SHADOW_SEED = 20260912

#: Issue #181 §6: regime B starts at this decision_ts (UTC, inclusive).
#: FALLBACK ONLY — the canonical SSOT is the ``[research_regimes]``
#: registry in config.toml (#181 §5/§6); this constant keeps the
#: hermetic evaluation core importable without a config file and is
#: drift-guarded against the registry by test.
REGIME_B_BOUNDARY = datetime(2026, 9, 12, 7, 15, 0, tzinfo=UTC)
REGIME_B_BOUNDARY_ISO = "2026-09-12T07:15:00+00:00"

#: Ordered default boundary list (name, effective). "A" is implicit
#: (everything before the first boundary). Same fallback semantics as
#: REGIME_B_BOUNDARY above.
DEFAULT_BOUNDARIES: list[tuple[str, datetime]] = [("B", REGIME_B_BOUNDARY)]

CALIBRATION_VERSION_ISOTONIC = "shadow-isotonic-v1"
CALIBRATION_VERSION_PLATT = "shadow-platt-v1"

#: Canonical Regime A disclaimer — mandated wording, never a GO.
REGIME_A_DISCLAIMER = (
    "regime: A (archived / insufficient baseline — pipeline dry-run "
    "only, no significance claims)"
)
REGIME_B_INSUFFICIENT = "n=0, insufficient"

#: Dry-run verdict forced onto every Regime A significance block.
_DRY_RUN_VERDICT = "dry-run only, no significance claims"

#: Expanding-window CV floor (#181 §5): a fold needs this many prior
#: chronological samples before it may be scored.
MIN_TRAIN_SAMPLES = 20
CV_TEST_FOLD = 5

_EPS = 1e-12
REPORT_SCHEMA_VERSION = 1


# ── sample model ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CalibSample:
    """One settled forecast_ledger row, reduced for calibration.

    ``p`` is the selected outcome's raw probability, ``y`` is 1.0 iff
    the selected outcome won, ``q`` is the decision-time market
    midpoint for the same outcome (frozen at Market Join time), and
    ``confidence`` is max(p_raw) over H/D/A.
    """

    lineage_key: str
    market_id: str
    decision_ts: str
    regime: str  # "A" | "B"
    p: float  # p_raw[selected_outcome]
    y: float  # hit indicator for selected_outcome
    q: float  # q_mid[selected_outcome]
    confidence: float  # max(p_raw)


def _parse_ts(raw: str) -> datetime:
    ts = datetime.fromisoformat(raw)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return ts


def regime_of(
    decision_ts: str,
    boundaries: list[tuple[str, datetime]] | None = None,
) -> str:
    """Regime segmentation by decision_ts (#181 §6).

    ``boundaries`` is an ordered (name, effective) list; a sample is
    the regime of the LAST boundary whose effective instant is <=
    decision_ts, defaulting to "A" before the first boundary. The
    canonical list comes from the config.toml ``[research_regimes]``
    registry (see ``load_boundaries``).
    """
    if boundaries is None:
        boundaries = DEFAULT_BOUNDARIES
    ts = _parse_ts(decision_ts)
    regime = "A"
    for name, effective in boundaries:
        if ts >= effective:
            regime = name
    return regime


def load_boundaries(config: Any) -> list[tuple[str, datetime]]:
    """Load the regime boundary registry from an AppConfig (SSOT).

    Fail-closed: names must be unique and non-"A" (A is implicit),
    effective instants must be strictly increasing, and — drift guard —
    any ``strategy_v2.research_regime_b_effective`` must exactly match
    the registry's "B" boundary (pipeline_v2 still consumes the
    strategy_v2 field; the two must never diverge).
    """
    registry = config.research_regimes.boundaries
    boundaries: list[tuple[str, datetime]] = []
    names: set[str] = set()
    for entry in registry:
        if entry.name == "A":
            raise ValueError(
                'research regime name "A" is implicit (pre-first-'
                'boundary); do not declare it in the registry'
            )
        if entry.name in names:
            raise ValueError(f"duplicate regime name: {entry.name}")
        names.add(entry.name)
        boundaries.append((entry.name, _parse_ts(entry.effective)))
    for (_, earlier), (_, later) in zip(boundaries, boundaries[1:]):
        if later <= earlier:
            raise ValueError(
                "research regime boundaries must be strictly "
                "increasing in effective time"
            )
    v2_field = config.strategy_v2.research_regime_b_effective
    b_map = dict(boundaries)
    if "B" in b_map:
        if v2_field is None:
            raise ValueError(
                "drift: [research_regimes] declares regime B but "
                "strategy_v2.research_regime_b_effective is unset"
            )
        if _parse_ts(v2_field) != b_map["B"]:
            raise ValueError(
                "drift: strategy_v2.research_regime_b_effective "
                f"({v2_field}) != registry B boundary "
                f"({b_map['B'].isoformat()})"
            )
    return boundaries


def _assert_single_regime(samples: list[CalibSample]) -> None:
    regimes = {s.regime for s in samples}
    if len(regimes) > 1:
        raise ValueError(
            "mixed-regime fitting is forbidden (#181 §6): got regimes "
            f"{sorted(regimes)} — fit each regime separately"
        )


# ── isotonic regression (PAVA), pure numpy ───────────────────────────────


def pava_fit(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pool-Adjacent-Violators isotonic fit (non-decreasing).

    Returns ``(knots_x, knots_y)`` — the compressed step/interpolation
    points such that linear interpolation between them (clipped at the
    ends) is the least-squares non-decreasing fit of ``y | x``.
    Deterministic; no randomness.
    """
    order = np.argsort(x, kind="stable")
    xs = x[order].astype(float)
    ys = y[order].astype(float)

    # aggregate duplicate x by mean (weighted by count)
    ux, inverse, counts = np.unique(xs, return_inverse=True, return_counts=True)
    uy = np.zeros(ux.size)
    np.add.at(uy, inverse, ys)
    uy /= counts

    # PAVA over the unique-x blocks
    vals = uy.copy()
    w = counts.astype(float)
    levels = [0]  # stack of block start indices (grow one at a time)
    for i in range(1, ux.size):
        levels.append(i)
        while len(levels) > 1 and vals[levels[-2]] > vals[levels[-1]]:
            j, k = levels[-2], levels[-1]
            wj = w[j] + w[k]
            merged = (w[j] * vals[j] + w[k] * vals[k]) / wj
            vals[j], w[j] = merged, wj
            levels.pop()  # merged block starts at j
    # expand merged blocks back to per-unique-x fitted values:
    # levels holds the ascending block start indices; each block
    # [s, next_start) carries the pooled value vals[s].
    starts = list(levels)
    fitted = np.empty(ux.size)
    for b, s in enumerate(starts):
        e = starts[b + 1] if b + 1 < len(starts) else ux.size
        fitted[s:e] = vals[s]
    return ux, fitted


def pava_predict(
    knots_x: np.ndarray, knots_y: np.ndarray, x: np.ndarray
) -> np.ndarray:
    """Deterministic isotonic prediction: linear interpolation, clipped."""
    x = np.asarray(x, dtype=float)
    out = np.interp(x, knots_x, knots_y)
    return np.clip(out, 0.0, 1.0)


# ── Platt scaling (deterministic Newton), pure numpy ─────────────────────


def platt_fit(
    x: np.ndarray, y: np.ndarray, *, max_iter: int = 200, tol: float = 1e-10
) -> tuple[float, float]:
    """Platt scaling ``P(y=1) = sigmoid(a*x + b)`` via full Newton.

    Deterministic by construction: zero initialization (no random
    init), convex objective, no randomness anywhere. Returns (a, b).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    a, b = 0.0, 0.0
    for _ in range(max_iter):
        z = np.clip(a * x + b, -30.0, 30.0)
        p = 1.0 / (1.0 + np.exp(-z))
        # gradient of negative log-likelihood
        ga = float(np.sum((p - y) * x))
        gb = float(np.sum(p - y))
        # Hessian (positive-definite for logistic loss)
        w = p * (1.0 - p)
        haa = float(np.sum(w * x * x)) + 1e-12
        hab = float(np.sum(w * x))
        hbb = float(np.sum(w)) + 1e-12
        det = haa * hbb - hab * hab
        if abs(det) < 1e-30:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a -= da
        b -= db
        if abs(da) < tol and abs(db) < tol:
            break
    return float(a), float(b)


def platt_predict(a: float, b: float, x: np.ndarray) -> np.ndarray:
    z = np.clip(a * np.asarray(x, dtype=float) + b, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-z))


# ── metrics (single-outcome caliber: selected-outcome p vs hit) ──────────


def brier_score(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return (np.asarray(p, float) - np.asarray(y, float)) ** 2


def log_loss_score(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, float), _EPS, 1.0 - _EPS)
    return -(np.asarray(y, float) * np.log(p) + (1 - np.asarray(y, float)) * np.log(1 - p))


def expected_calibration_error(
    p: np.ndarray, y: np.ndarray, *, n_bins: int = 10
) -> float:
    """ECE: sample-weighted |mean confidence − mean accuracy| per bin."""
    p = np.asarray(p, float)
    y = np.asarray(y, float)
    if p.size == 0:
        return float("nan")
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1], right=True), 0, n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        mask = idx == b
        if not np.any(mask):
            continue
        ece += mask.sum() / p.size * abs(p[mask].mean() - y[mask].mean())
    return float(ece)


def binned_calibration(
    p: np.ndarray, y: np.ndarray, *, n_bins: int = 10
) -> list[dict[str, Any]]:
    """Per-bin diagnostics: n, mean_p, mean_y, |gap| — for the report."""
    p = np.asarray(p, float)
    y = np.asarray(y, float)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1], right=True), 0, n_bins - 1)
    out: list[dict[str, Any]] = []
    for b in range(n_bins):
        mask = idx == b
        n = int(mask.sum())
        out.append(
            {
                "bin": b,
                "low": round(float(edges[b]), 4),
                "high": round(float(edges[b + 1]), 4),
                "n": n,
                "mean_p": round(float(p[mask].mean()), 6) if n else None,
                "mean_y": round(float(y[mask].mean()), 6) if n else None,
                "abs_gap": (
                    round(float(abs(p[mask].mean() - y[mask].mean())), 6)
                    if n
                    else None
                ),
            }
        )
    return out


# ── expanding-window CV (time-order aware, #181 §5) ──────────────────────


def expanding_window_splits(
    n: int, *, min_train: int = MIN_TRAIN_SAMPLES, fold: int = CV_TEST_FOLD
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Chronological expanding-window (train_idx, test_idx) splits.

    Samples are indexed in decision_ts order (caller's responsibility).
    No shuffling, no randomness: fold k tests rows
    ``[min_train + k*fold, min_train + (k+1)*fold)`` trained on all
    strictly earlier rows.
    """
    if n <= min_train:
        return []
    splits: list[tuple[np.ndarray, np.ndarray]] = []
    start = min_train
    while start < n:
        end = min(start + fold, n)
        splits.append((np.arange(0, start), np.arange(start, end)))
        start = end
    return splits


# ── significance blocks (stat_audit reuse + regime gating) ───────────────


def _disarm_regime_a(block: dict[str, Any]) -> dict[str, Any]:
    """Force a Regime A significance block into dry-run wording.

    Point estimates stay (descriptive), but ``significant`` is forced
    False and the verdict is the mandated dry-run disclaimer — a
    Regime A block can NEVER be read as GO (#181 §6).
    """
    block = dict(block)
    block["significant"] = False
    block["verdict"] = _DRY_RUN_VERDICT
    block["disclaimer"] = REGIME_A_DISCLAIMER
    return block


def improvement_block(
    diffs: list[float], *, regime: str, alpha: float = DEFAULT_ALPHA
) -> dict[str, Any]:
    """Brier/LogLoss improvement block: paired bootstrap CI + permutation p."""
    if not diffs:
        return statistical_significance_block(
            point_estimate=None, ci=None, p_value=None, alpha=alpha
        )
    boot = paired_bootstrap_ci(diffs, seed=SHADOW_SEED, alpha=alpha)
    perm = paired_permutation_test(diffs, seed=SHADOW_SEED)
    block = statistical_significance_block(
        point_estimate=boot["point_estimate"],
        ci=(boot["ci_low"], boot["ci_high"]),
        p_value=perm["p_value"],
        alpha=alpha,
    )
    block["n"] = len(diffs)
    if regime == "A":
        block = _disarm_regime_a(block)
    return block


# ── regime report ────────────────────────────────────────────────────────


def _lineage_hash(keys: list[str]) -> str:
    return hashlib.sha256("\n".join(sorted(keys)).encode("utf-8")).hexdigest()


def _fit_evaluate(
    samples: list[CalibSample], *, method: str
) -> dict[str, Any] | None:
    """Fit one calibrator on ONE regime's samples and evaluate it.

    Returns ``None`` when there is nothing to do (n=0 fail-safe).
    Pure function of ``samples`` — deterministic, no wall clock.
    """
    _assert_single_regime(samples)
    n = len(samples)
    if n == 0:
        return None
    ordered = sorted(samples, key=lambda s: (s.decision_ts, s.lineage_key))
    p = np.array([s.p for s in ordered])
    y = np.array([s.y for s in ordered])
    q = np.array([s.q for s in ordered])
    conf = np.array([s.confidence for s in ordered])
    regime = ordered[0].regime

    # in-sample fit (shadow pipeline dry-run caliber)
    if method == "isotonic":
        kx, ky = pava_fit(p, y)
        p_cal = pava_predict(kx, ky, p)
        params: dict[str, Any] = {
            "knots_x": [round(float(v), 6) for v in kx],
            "knots_y": [round(float(v), 6) for v in ky],
        }
    else:
        a, b = platt_fit(p, y)
        p_cal = platt_predict(a, b, p)
        params = {"a": round(a, 8), "b": round(b, 8)}

    brier_pre = brier_score(p, y)
    brier_post = brier_score(p_cal, y)
    ll_pre = log_loss_score(p, y)
    ll_post = log_loss_score(p_cal, y)

    # paired significance: improvement > 0 = calibration helps
    brier_block = improvement_block(
        (brier_pre - brier_post).tolist(), regime=regime
    )
    ll_block = improvement_block(
        (ll_pre - ll_post).tolist(), regime=regime
    )
    bss = bootstrap_ratio_ci(
        (brier_pre - brier_post).tolist(),
        brier_pre.tolist(),
        seed=SHADOW_SEED,
    )
    # NOTE: reference is the RAW forecast (brier_pre), not the market
    # midpoint — this measures skill improvement FROM calibration, so
    # the block is named bss_vs_raw_forecast (the ledger's
    # market_brier_score stays available for a future market-referenced
    # block once Regime B cohorts mature).
    bss_block = {
        "point_estimate": bss["point_estimate"],
        "ci_low": bss["ci_low"],
        "ci_high": bss["ci_high"],
        "significant": False,
        "verdict": InsufficientEvidence,
        "note": "BSS ratio bootstrap; CI-based decision",
    }
    if regime == "A":
        bss_block = _disarm_regime_a(bss_block)

    # expanding-window CV (time-order aware)
    cv_splits = expanding_window_splits(n)
    cv_rows: list[dict[str, Any]] = []
    for train_idx, test_idx in cv_splits:
        if method == "isotonic":
            kx, ky = pava_fit(p[train_idx], y[train_idx])
            pred = pava_predict(kx, ky, p[test_idx])
        else:
            a, b = platt_fit(p[train_idx], y[train_idx])
            pred = platt_predict(a, b, p[test_idx])
        cv_rows.append(
            {
                "train_n": int(train_idx.size),
                "test_n": int(test_idx.size),
                "test_start_ts": ordered[int(test_idx[0])].decision_ts,
                "brier_raw": round(float(brier_score(p[test_idx], y[test_idx]).mean()), 8),
                "brier_cal": round(float(brier_score(pred, y[test_idx]).mean()), 8),
            }
        )
    cv_block = {
        "method": "expanding-window (chronological, no shuffle)",
        "min_train": MIN_TRAIN_SAMPLES,
        "fold": CV_TEST_FOLD,
        "n_folds": len(cv_rows),
        "folds": cv_rows,
        "sufficient": bool(cv_rows),
        "verdict": (
            "evaluated" if cv_rows else InsufficientEvidence
        ),
    }
    if regime == "A" and cv_rows:
        # descriptive-only fold metrics, but keep the dry-run wording
        # consistent so no CV output can be read as a GO (#181 §6)
        cv_block["disclaimer"] = REGIME_A_DISCLAIMER

    return {
        "regime": regime,
        "n": n,
        "fit_window": {
            "decision_ts_min": ordered[0].decision_ts,
            "decision_ts_max": ordered[-1].decision_ts,
        },
        "method": method,
        "params": params,
        "param_status": "shadow only, not wired",
        "metrics_in_sample": {
            "brier_raw": round(float(brier_pre.mean()), 8),
            "brier_calibrated": round(float(brier_post.mean()), 8),
            "log_loss_raw": round(float(ll_pre.mean()), 8),
            "log_loss_calibrated": round(float(ll_post.mean()), 8),
        },
        "bss_vs_raw_forecast": bss_block,
        "brier_improvement": brier_block,
        "log_loss_improvement": ll_block,
        "ece": {
            "raw": round(expected_calibration_error(p, y), 8),
            "calibrated": round(expected_calibration_error(p_cal, y), 8),
            "by_probability_bin_raw": binned_calibration(p, y),
            "by_confidence_bin_raw": binned_calibration(conf, y),
        },
        "cv": cv_block,
        "lineage_hash": _lineage_hash([s.lineage_key for s in ordered]),
        "lineage_keys": [s.lineage_key for s in ordered],
    }


def build_report(
    *,
    samples: list[CalibSample],
    db_path: str,
    calibration_version: str = CALIBRATION_VERSION_ISOTONIC,
    boundaries: list[tuple[str, datetime]] | None = None,
) -> dict[str, Any]:
    """Full shadow report (pure function of samples — deterministic)."""
    if boundaries is None:
        boundaries = DEFAULT_BOUNDARIES
    method = "isotonic" if "isotonic" in calibration_version else "platt"
    regime_names = ["A"] + [name for name, _ in boundaries]
    by_regime: dict[str, list[CalibSample]] = {
        name: [] for name in regime_names
    }
    for s in samples:
        by_regime[s.regime].append(s)

    regime_a = _fit_evaluate(by_regime["A"], method=method)
    if regime_a is not None:
        regime_a["status"] = (
            "pipeline dry-run only, no significance claims"
        )
        regime_a["disclaimer"] = REGIME_A_DISCLAIMER
    else:
        regime_a = {"regime": "A", "n": 0, "status": REGIME_B_INSUFFICIENT}

    report: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "report": "calibration-shadow",
        "calibration_version": calibration_version,
        "shadow_only": True,
        "wired_to_production": False,
        "param_status": "shadow only, not wired",
        "seed": SHADOW_SEED,
        "db_path": str(db_path),
        "regime_b_boundary": REGIME_B_BOUNDARY_ISO,
        # self-describing: the full boundary registry used for this
        # report (SSOT: config.toml [research_regimes])
        "research_regimes": [
            {"name": name, "effective": eff.isoformat()}
            for name, eff in boundaries
        ],
        "n_settled_total": len(samples),
        "method": method,
        "target_semantics": (
            "unified single curve: p_raw(selected_outcome) -> "
            "P(hit | selected_outcome); pooled across H/D/A — sample "
            "budget (~47 settled) is far too small for per-outcome "
            "curves (~15 each) and the three class probabilities share "
            "the same [0,1] hit-probability semantics"
        ),
        "regime_A": regime_a,
    }

    for name in regime_names[1:]:
        rows = by_regime[name]
        if rows:
            block = _fit_evaluate(rows, method=method)
            block["status"] = "live-regime shadow fit"
        else:
            block = {
                "regime": name,
                "n": 0,
                "status": REGIME_B_INSUFFICIENT,
                "verdict": InsufficientEvidence,
                "note": (
                    f"no settled Regime {name} samples yet — pipeline "
                    "supports the regime, report fails safe to n=0, "
                    "insufficient"
                ),
            }
        report[f"regime_{name}"] = block
    return report


# ── read-only ledger access ───────────────────────────────────────────────


def load_settled_samples(
    db_path: str | Path,
    boundaries: list[tuple[str, datetime]] | None = None,
) -> list[CalibSample]:
    """READ-ONLY load of settled forecast_ledger rows.

    Opens SQLite read-only (mode=ro URI); never writes. Only
    rows with a settled ``outcome`` AND a frozen ``selected_outcome``
    are usable calibration samples.
    """
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"ledgers db not found: {path}")
    uri = f"file:{path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT lineage_key, market_id, decision_ts,
                   selected_outcome, outcome, p_raw, q_mid
            FROM forecast_ledger
            WHERE outcome IS NOT NULL AND selected_outcome IS NOT NULL
            ORDER BY decision_ts, lineage_key
            """
        ).fetchall()
    finally:
        conn.close()

    samples: list[CalibSample] = []
    for r in rows:
        p_raw = json.loads(r["p_raw"])
        q_mid = json.loads(r["q_mid"])
        sel = r["selected_outcome"]
        hit = 1.0 if r["outcome"] == sel else 0.0
        samples.append(
            CalibSample(
                lineage_key=r["lineage_key"],
                market_id=r["market_id"],
                decision_ts=r["decision_ts"],
                regime=regime_of(r["decision_ts"], boundaries),
                p=float(Decimal(str(p_raw[sel]))),
                y=hit,
                q=float(Decimal(str(q_mid[sel]))),
                confidence=float(
                    max(Decimal(str(v)) for v in p_raw.values())
                ),
            )
        )
    return samples


# ── CLI ──────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m trader.calibration_shadow",
        description=(
            "Issue #135 Phase 2: probability-calibrator SHADOW report "
            "(read-only; params are shadow-only, not wired)"
        ),
    )
    parser.add_argument(
        "--db",
        default="data/strategy-v2/ledgers.db",
        help="ledgers.db path (opened read-only)",
    )
    parser.add_argument(
        "--out",
        default="reports/calibration_shadow_report.json",
        help="output report JSON path",
    )
    parser.add_argument(
        "--method",
        choices=["isotonic", "platt"],
        default="isotonic",
        help="calibration method (shadow only)",
    )
    parser.add_argument(
        "--config",
        default="config.toml",
        help=(
            "config path for the [research_regimes] boundary registry "
            "(SSOT; fail-closed if missing/unreadable)"
        ),
    )
    args = parser.parse_args(argv)

    from trader.config import load_config

    config = load_config(args.config)  # fail-closed on missing/invalid
    boundaries = load_boundaries(config)

    version = (
        CALIBRATION_VERSION_ISOTONIC
        if args.method == "isotonic"
        else CALIBRATION_VERSION_PLATT
    )
    samples = load_settled_samples(args.db, boundaries)
    report = build_report(
        samples=samples,
        db_path=args.db,
        calibration_version=version,
        boundaries=boundaries,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(f"calibration shadow report ({version})")
    print(f"  db (read-only): {args.db}")
    print(f"  settled samples: {report['n_settled_total']}")
    for key in ("regime_A", "regime_B"):
        blk = report[key]
        status = blk.get("status", "?")
        print(f"  {key}: n={blk.get('n', 0)} — {status}")
        if blk.get("regime") == "A" and blk.get("n"):
            print(f"    {REGIME_A_DISCLAIMER}")
    print(f"  params: shadow only, not wired")
    for name, effective in boundaries:
        print(f"  regime {name}: effective {effective.isoformat()}")
    print(f"  report: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
