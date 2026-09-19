"""Issue #231: KPI four-gate evaluation scorecard (READ-ONLY).

Evaluates the four scientific gates defined in issue #231 against
canonical settled samples — it NEVER writes to any ledger, never
mutates strategy parameters / calibration versions, and never enters
a production decision path. Its only side effect is writing report
artifacts under ``data/four-gates/`` when ``--report`` is passed.

Gates (issue #231):

- **Gate 0 — 数据真的进入模型**: input-consumption audit from replay
  bundles + capture-failure journals. A sample without a verifiable
  evidence chain (``capture_level=exact`` bundle with feature
  snapshot ``build_status=ok``) is classified in the Gate-0-FAILED
  cohort. Per issue semantics that cohort's Gate 1–3 numbers are
  reported for transparency but marked **uninterpretable** and can
  never feed a promotion decision.
- **Gate 1 — 概率跑赢市场**: multiclass Brier/LogLoss of the V2
  market-blind research probability (``p_raw``) vs the market implied
  probability (``q_mid``), paired t-test on per-sample Brier
  differences; ``n < 30`` verdicts ``INSUFFICIENT_SAMPLES``.
- **Gate 2 — 赚钱跑赢基准**: net-of-fee ROI (paper ledger
  ``realized_pnl / executed_cost``) vs the "blind buy the favorite"
  benchmark (favorite = argmax ``q_mid``, fee-inclusive cost at
  ``q_mid`` using the shared platform-fee model).
- **Gate 3 — 校准偏差 < 5pp**: probability-bucket calibration
  (predicted mean vs observed frequency per 10pp bin); PASS requires
  every eligible bin (≥5 samples) within 5 percentage points.

The scorecard supports arbitrary strategy cohorts (V1 / V2 / v1.2.0
shadow side-by-side); V1 has no independent probability distribution
(market-consensus strategy) so its Gate 1/3 verdicts are honestly
``NOT_EVALUABLE`` and its Gate 2 excess is zero by construction
(100% of V1 decisions bet the market favorite — issue #231 finding).
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from trader.dbpaths import guard_live_db, repo_root, resolve_db_path
from trader.performance_query import canonical_result_rows, SCOPE_PAPER

OUTCOMES = ("home", "draw", "away")

logger = logging.getLogger(__name__)

#: statistical significance floor (issue #231: n≥30 before any claim)
MIN_SAMPLES = 30
#: Gate 3 bucket width / tolerance
CALIBRATION_BIN_WIDTH = 0.1
CALIBRATION_MIN_BIN_SAMPLES = 5
CALIBRATION_TOLERANCE_PP = 5.0
#: paired-test two-sided alpha
SIGNIFICANCE_ALPHA = 0.05

VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_INSUFFICIENT = "INSUFFICIENT_SAMPLES"
VERDICT_NOT_EVALUABLE = "NOT_EVALUABLE"
VERDICT_UNINTERPRETABLE = "UNINTERPRETABLE_GATE0_FAILED"

COHORT_GATE0_OK = "gate0_ok"
COHORT_GATE0_FAILED = "gate0_failed"

#: producer→provenance wiring epoch (issue #281, G4): replay-bundle
#: capture was only wired end-to-end into the production decision path
#: when PR #275 (PR-C3, exact-retrieval wiring, merge commit f43074e,
#: preceded by PR #259 PR-C2 @ 52a4f59) merged on 2026-09-18. V2
#: decisions whose decision_ts is EARLIER than this constant can never
#: grow a verifiable replay bundle — their missing evidence is
#: structurally unrecoverable history, not a live capture gap. They
#: are reported as the ``pre_wiring_unrecoverable`` cohort and do NOT
#: dilute the post-wiring accumulable sample base.
WIRING_EPOCH = datetime.fromisoformat("2026-09-18T20:31:26+08:00")

#: Gate-0 cohort label for pre-wiring (structurally unrecoverable)
#: lineages — a segment of the gate0_failed cohort, counted separately
#: in the audit summary (issue #281 PR-A).
GATE0_REASON_PRE_WIRING = "pre_wiring_unrecoverable"

_CAPTURE_LEVEL_RANK = {"exact": 2, "assembled_partial": 1}

# -- Gate 0 ---------------------------------------------------------------

GATE0_REASON_OK = "ok"
GATE0_REASON_NO_EVIDENCE = "no_bundle_evidence"
GATE0_REASON_CAPTURE_NOT_EXACT = "capture_not_exact"
GATE0_REASON_BUILD_FAILED = "build_failed"


def _read_json(path: Path) -> Any:
    with path.open("rb") as handle:
        return json.loads(handle.read().decode("utf-8"))


@dataclass
class Gate0Record:
    """Gate-0 evidence state for one market decision lineage."""

    status: str  # ok / build_failed / capture_not_exact / journal:<codes> / no_bundle_evidence
    bundle_id: str | None = None
    capture_level: str | None = None
    feature_build_status: str | None = None
    research_regime: str | None = None
    feature_snapshot_path: Path | None = None
    reason_codes: tuple[str, ...] = ()
    #: capture-failure journal codes seen for a market that ALSO has a
    #: replay bundle — surfaced as a conflict count in the summary
    journal_reason_codes: tuple[str, ...] = ()

    @property
    def gate0_ok(self) -> bool:
        return self.status == GATE0_REASON_OK


def scan_gate0_evidence(
    bundles_root: Path,
    runs_dir: Path,
    *,
    journal_run_ids: set[str] | None = None,
) -> dict[str, Gate0Record]:
    """Scan replay bundles + capture-failure journals into a per-market index.

    Read-only filesystem walk. Keyed by ``market_id`` (str); when several
    bundles exist for one market the best capture level wins.

    ``journal_run_ids`` (#281 review P2-1): when given, ONLY the
    capture-failure journals of those runs contribute journal
    evidence — the per-market index aggregates journals across ALL
    runs by default, which would let another run's (or a canary
    run's) capture failure for the SAME market pollute a
    single-run Gate-0 verdict with a fake ``journal_gap`` / fake
    bundle∩journal conflict. Bundle evidence stays aggregated (best
    capture level wins) regardless. ``None`` keeps the historical
    aggregate-everything behavior for existing callers.
    """
    bundles_root = Path(bundles_root)
    runs_dir = Path(runs_dir)
    records: dict[str, Gate0Record] = {}
    journal: dict[str, list[str]] = {}

    bundle_root = bundles_root / "replay-bundles"
    if bundle_root.is_dir():
        for manifest_path in bundle_root.glob("*/manifest.json"):
            try:
                manifest = _read_json(manifest_path)
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, Mapping):
                continue
            market_id = str(manifest.get("market_id") or "")
            if not market_id:
                continue
            feature = manifest.get("feature_snapshot") or {}
            build_status = feature.get("build_status")
            payload_rel = feature.get("payload_path")
            snapshot_path = (
                manifest_path.parent / payload_rel if payload_rel else None
            )
            capture_level = str(manifest.get("capture_level") or "")
            if capture_level == "exact" and build_status == "ok":
                status = GATE0_REASON_OK
            elif build_status in ("build_failed", "partial"):
                status = GATE0_REASON_BUILD_FAILED
            else:
                status = GATE0_REASON_CAPTURE_NOT_EXACT
            record = Gate0Record(
                status=status,
                bundle_id=str(manifest.get("bundle_id") or manifest_path.parent.name),
                capture_level=capture_level or None,
                feature_build_status=build_status,
                research_regime=manifest.get("research_regime"),
                feature_snapshot_path=snapshot_path,
            )
            existing = records.get(market_id)
            if existing is None or _rank(record) > _rank(existing):
                records[market_id] = record

    capture_dir = runs_dir / "capture"
    if capture_dir.is_dir():
        for failures in capture_dir.glob("*/failures.jsonl"):
            if (
                journal_run_ids is not None
                and failures.parent.name not in journal_run_ids
            ):
                continue
            try:
                lines = failures.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            for line in lines:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                market_id = str(entry.get("market_id") or "")
                code = str(entry.get("reason_code") or "")
                if market_id and code:
                    journal.setdefault(market_id, []).append(code)

    for market_id, codes in journal.items():
        existing = records.get(market_id)
        unique = tuple(sorted(set(codes)))
        if existing is None:
            records[market_id] = Gate0Record(
                status=f"journal:{','.join(unique[:3])}",
                reason_codes=unique,
                journal_reason_codes=unique,
            )
        else:
            # bundle evidence AND journal failures for the same market:
            # keep the bundle-based status but surface the conflict
            existing.journal_reason_codes = tuple(
                sorted(set(existing.journal_reason_codes) | set(unique))
            )
    return records


def _rank(record: Gate0Record) -> int:
    return _CAPTURE_LEVEL_RANK.get(record.capture_level or "", 0)


#: feature fields audited for non-empty rate (issue #231 Gate 0 report)
FEATURE_AUDIT_FIELDS = (
    ("home.elo", ("home", "elo")),
    ("away.elo", ("away", "elo")),
    ("home.recent_form", ("home", "recent_form")),
    ("away.recent_form", ("away", "recent_form")),
    ("home.schedule", ("home", "schedule")),
    ("away.schedule", ("away", "schedule")),
    ("home.availability", ("home", "availability")),
    ("away.availability", ("away", "availability")),
    ("weather", ("weather",)),
)


def audit_feature_fields(
    records: Sequence[Gate0Record],
) -> dict[str, Any]:
    """Non-empty rate + freshness of the audited feature fields.

    Only bundles carrying a feature-snapshot payload contribute; the
    honest ``present``/``fresh`` counts are reported per field with the
    contributing snapshot count so an empty tree reads as 0/0, never as
    a fabricated 100%.
    """
    total = 0
    fresh_total = 0
    present: Counter[str] = Counter()
    fresh: Counter[str] = Counter()
    for record in records:
        path = record.feature_snapshot_path
        if record.feature_build_status != "ok" or path is None or not path.is_file():
            continue
        try:
            payload = _read_json(path)
        except (OSError, ValueError):
            continue
        if not isinstance(payload, Mapping):
            continue
        total += 1
        any_fresh = False
        for name, parts in FEATURE_AUDIT_FIELDS:
            node: Any = payload
            for part in parts:
                node = node.get(part) if isinstance(node, Mapping) else None
            if not isinstance(node, Mapping):
                continue
            if node.get("value") is not None:
                present[name] += 1
                if node.get("status") == "fresh":
                    fresh[name] += 1
                    any_fresh = True
        if any_fresh:
            fresh_total += 1
    return {
        "snapshots_audited": total,
        "snapshots_with_any_fresh_field": fresh_total,
        "fields": {
            name: {
                "present": present[name],
                "fresh": fresh[name],
                "non_empty_rate": round(present[name] / total, 4) if total else None,
            }
            for name, _ in FEATURE_AUDIT_FIELDS
        },
    }


def gate0_summary(records: Mapping[str, Gate0Record]) -> dict[str, Any]:
    counts = Counter(rec.status for rec in records.values())
    fixtures = sum(
        1 for rec in records.values() if rec.feature_build_status == "ok"
    )
    return {
        "lineages_audited": len(records),
        "gate0_ok_count": counts.get(GATE0_REASON_OK, 0),
        "snapshot_build_ok_count": fixtures,
        "journal_bundle_conflicts": sum(
            1
            for rec in records.values()
            if rec.bundle_id is not None and rec.journal_reason_codes
        ),
        "failure_reason_distribution": dict(counts),
        "feature_field_audit": audit_feature_fields(list(records.values())),
    }


# -- Gate 1 / 3 metrics -----------------------------------------------------


def brier_score(probs: Mapping[str, float], winning: str) -> float:
    """Multiclass Brier score (sum of squared errors over outcomes)."""
    return sum(
        (float(probs.get(o, 0.0)) - (1.0 if o == winning else 0.0)) ** 2
        for o in OUTCOMES
    )


def log_loss(probs: Mapping[str, float], winning: str, eps: float = 1e-15) -> float:
    p = min(max(float(probs.get(winning, 0.0)), eps), 1.0 - eps)
    return -math.log(p)


def _log_beta(a: float, b: float) -> float:
    return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (NR 6.4)."""
    tiny = 1e-30
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 300):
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
        if abs(delta - 1.0) < 1e-10:
            break
    return h


def _betai(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(-_log_beta(a, b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def paired_t_test(diffs: Sequence[float]) -> dict[str, Any]:
    """Two-sided paired t-test, exact p-value via the incomplete beta."""
    n = len(diffs)
    if n < 2:
        return {"n": n, "mean_diff": None, "t_stat": None, "p_value": None}
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    sd = math.sqrt(var)
    if sd == 0.0:
        p_value = 1.0 if mean == 0.0 else 0.0
        return {"n": n, "mean_diff": mean, "t_stat": None, "p_value": p_value}
    t_stat = mean / (sd / math.sqrt(n))
    nu = n - 1
    p_value = _betai(nu / 2.0, 0.5, nu / (nu + t_stat * t_stat))
    return {
        "n": n,
        "mean_diff": mean,
        "t_stat": round(t_stat, 6),
        "p_value": round(p_value, 6),
    }


@dataclass(frozen=True)
class ForecastSample:
    """One settled V2 forecast event (canonical forecast_ledger row)."""

    market_id: str
    lineage_key: str
    decision_ts: str
    settled_at: str
    p_raw: dict[str, float]
    p_calibrated: dict[str, float]
    q_mid: dict[str, float]
    outcome: str
    research_regime: str | None = None


def evaluate_gate1(
    samples: Sequence[ForecastSample], *, min_samples: int = MIN_SAMPLES
) -> dict[str, Any]:
    """Gate 1: research probability vs market implied (Brier/LogLoss)."""
    n = len(samples)
    if n == 0:
        return {"gate": 1, "n": 0, "verdict": VERDICT_INSUFFICIENT}
    brier_model = sum(brier_score(s.p_raw, s.outcome) for s in samples) / n
    brier_market = sum(brier_score(s.q_mid, s.outcome) for s in samples) / n
    ll_model = sum(log_loss(s.p_raw, s.outcome) for s in samples) / n
    ll_market = sum(log_loss(s.q_mid, s.outcome) for s in samples) / n
    diffs = [
        brier_score(s.q_mid, s.outcome) - brier_score(s.p_raw, s.outcome)
        for s in samples
    ]
    test = paired_t_test(diffs)
    result = {
        "gate": 1,
        "n": n,
        "brier_model": round(brier_model, 6),
        "brier_market": round(brier_market, 6),
        "log_loss_model": round(ll_model, 6),
        "log_loss_market": round(ll_market, 6),
        "paired_brier_test": test,
        "note": (
            "model probability = p_raw (market-blind research forecast); "
            "market = q_mid snapshot at decision time"
        ),
    }
    if n < min_samples:
        result["verdict"] = VERDICT_INSUFFICIENT
        result["insufficient_reason"] = f"n={n} < {min_samples}"
        return result
    significant = (
        test["p_value"] is not None
        and test["p_value"] < SIGNIFICANCE_ALPHA
        and (test["mean_diff"] or 0.0) > 0.0
    )
    result["verdict"] = VERDICT_PASS if significant else VERDICT_FAIL
    return result


def evaluate_gate3(
    samples: Sequence[ForecastSample],
    *,
    min_samples: int = MIN_SAMPLES,
    bin_width: float = CALIBRATION_BIN_WIDTH,
    min_bin: int = CALIBRATION_MIN_BIN_SAMPLES,
    tolerance_pp: float = CALIBRATION_TOLERANCE_PP,
) -> dict[str, Any]:
    """Gate 3: calibration bias < 5pp in probability buckets.

    Each settled event contributes three (predicted, observed) pairs
    (home/draw/away); buckets with at least ``min_bin`` pairs are
    eligible. The sample-size floor counts *independent markets*
    (one settled event per market_id), not outcome pairs — three pairs
    per market would otherwise let 10 markets masquerade as n=30.
    """
    markets = {s.market_id for s in samples}
    buckets: dict[int, list[int]] = {}
    for s in samples:
        for o in OUTCOMES:
            p = min(max(s.p_calibrated.get(o, 0.0), 0.0), 1.0)
            idx = min(int(p / bin_width), int(1.0 / bin_width) - 1)
            buckets.setdefault(idx, []).append(1 if o == s.outcome else 0)
    n = sum(len(v) for v in buckets.values())
    bin_stats = []
    for idx in sorted(buckets):
        obs = buckets[idx]
        pred_mid = (idx + 0.5) * bin_width
        freq = sum(obs) / len(obs)
        bin_stats.append(
            {
                "bin": [round(idx * bin_width, 2), round((idx + 1) * bin_width, 2)],
                "predicted_mid": round(pred_mid, 3),
                "observed_frequency": round(freq, 4),
                "samples": len(obs),
                "deviation_pp": round(abs(freq - pred_mid) * 100, 2),
                "eligible": len(obs) >= min_bin,
            }
        )
    eligible = [b for b in bin_stats if b["eligible"]]
    result = {
        "gate": 3,
        "n_pairs": n,
        "n_markets": len(markets),
        "bins": bin_stats,
        "tolerance_pp": tolerance_pp,
        "min_bin_samples": min_bin,
    }
    if n < min_samples or len(markets) < min_samples or not eligible:
        result["verdict"] = VERDICT_INSUFFICIENT
        if len(markets) < min_samples <= n:
            result["insufficient_reason"] = (
                f"independent markets={len(markets)} < {min_samples} "
                f"(n_pairs={n} counts 3 pairs per market)"
            )
        return result
    worst = max(b["deviation_pp"] for b in eligible)
    result["max_deviation_pp"] = worst
    result["verdict"] = (
        VERDICT_PASS if worst < tolerance_pp else VERDICT_FAIL
    )
    return result


# -- Gate 2 ----------------------------------------------------------------


@dataclass(frozen=True)
class PaperRow:
    market_id: str
    realized_pnl: float
    executed_cost: float


def favorite_benchmark_pnl(cost: float, hit: bool) -> float:
    """Settled pnl per share staked on the blind favorite.

    Buy one share of the argmax-``q_mid`` outcome at its mid price
    (``cost``) — the price the paper pipeline's fill model would quote
    — and settle at $1 (``hit``) or $0. Single shared implementation
    used by Gate 2 so the benchmark math cannot drift.
    """
    return (1.0 - cost) if hit else -cost


def evaluate_gate2(
    paper_rows: Sequence[PaperRow],
    favorite_hit: Mapping[str, bool],
    favorite_cost: Mapping[str, float],
    *,
    min_samples: int = MIN_SAMPLES,
) -> dict[str, Any]:
    """Gate 2: net ROI vs the blind-favorite benchmark.

    ``favorite_hit``/``favorite_cost`` come from the forecast snapshot
    per market: cost = favorite ``q_mid``; hit ⇒ payout 1 per share.
    """
    matched = [
        row for row in paper_rows if row.market_id in favorite_hit
    ]
    n = len(matched)
    if n == 0:
        return {
            "gate": 2,
            "n": 0,
            "verdict": VERDICT_INSUFFICIENT,
            "insufficient_reason": "no settled paper rows matched forecast markets",
        }
    strategy_pnl = sum(row.realized_pnl for row in matched)
    strategy_cost = sum(row.executed_cost for row in matched)
    bench_pnl = sum(
        favorite_benchmark_pnl(
            favorite_cost[row.market_id], favorite_hit[row.market_id]
        )
        for row in matched
    )
    bench_cost = sum(favorite_cost[row.market_id] for row in matched)
    strategy_roi = strategy_pnl / strategy_cost if strategy_cost else 0.0
    bench_roi = bench_pnl / bench_cost if bench_cost else 0.0
    result = {
        "gate": 2,
        "n": n,
        "strategy_roi": round(strategy_roi, 6),
        "favorite_benchmark_roi": round(bench_roi, 6),
        "excess_roi": round(strategy_roi - bench_roi, 6),
        "note": (
            "net-of-fee paper ROI = realized_pnl / executed_cost "
            "(paper fees charged at fill time by the platform-fee model); "
            "benchmark buys the argmax q_mid favorite at q_mid"
        ),
    }
    if n < min_samples:
        result["verdict"] = VERDICT_INSUFFICIENT
        result["insufficient_reason"] = f"n={n} < {min_samples}"
        return result
    # paired significance on per-market ROI differences: PASS requires
    # positive excess that survives a two-sided paired test, not just a
    # positive point estimate (P2-2)
    diffs = []
    for row in matched:
        s_roi = (
            row.realized_pnl / row.executed_cost if row.executed_cost else 0.0
        )
        cost = favorite_cost[row.market_id]
        b_roi = (
            favorite_benchmark_pnl(cost, favorite_hit[row.market_id]) / cost
            if cost
            else 0.0
        )
        diffs.append(s_roi - b_roi)
    test = paired_t_test(diffs)
    result["paired_roi_test"] = test
    significant = (
        test["p_value"] is not None
        and test["p_value"] < SIGNIFICANCE_ALPHA
        and (test["mean_diff"] or 0.0) > 0.0
    )
    result["verdict"] = (
        VERDICT_PASS
        if strategy_roi > 0.0
        and strategy_roi > bench_roi
        and significant
        else VERDICT_FAIL
    )
    return result


# -- Scorecard assembly ------------------------------------------------------


def build_v2_scorecard(
    *,
    label: str,
    forecast_samples: Sequence[ForecastSample],
    paper_rows: Sequence[PaperRow],
    gate0_records: Mapping[str, Gate0Record],
    min_samples: int = MIN_SAMPLES,
) -> dict[str, Any]:
    """Assemble the four-gate scorecard for one strategy cohort.

    Cohort semantics (issue #231): Gate 1–3 are evaluated on the
    Gate-0-OK cohort for promotion purposes; the Gate-0-FAILED cohort's
    numbers are reported with ``UNINTERPRETABLE_GATE0_FAILED`` and
    ``promotion_eligible: false``.
    """
    ok_samples = [
        s for s in forecast_samples
        if gate0_records.get(s.market_id, _no_evidence(s.market_id)).gate0_ok
    ]
    # identity-based partitioning (issue #281 review P3-1): O(n) via
    # id-sets instead of O(n²) list membership; ForecastSample is an
    # eq-dataclass (unhashable), and each ledger row is a distinct
    # object, so id() is the correct discriminator.
    ok_ids = {id(s) for s in ok_samples}
    failed_samples = [s for s in forecast_samples if id(s) not in ok_ids]
    # issue #281 PR-A (G4): pre-wiring lineages are structurally
    # unrecoverable (no bundle capture existed before the wiring
    # epoch) — counted separately inside the gate0_failed cohort so
    # the post-wiring accumulable base is not diluted by history that
    # can never grow evidence.
    pre_wiring_samples = [s for s in failed_samples if is_pre_wiring(s.decision_ts)]
    pre_wiring_ids = {id(s) for s in pre_wiring_samples}
    post_wiring_gap_samples = [
        s for s in failed_samples if id(s) not in pre_wiring_ids
    ]
    favorite_hit = {s.market_id: _favorite_hit(s) for s in forecast_samples}
    favorite_cost = {
        s.market_id: max(float(s.q_mid.get(o, 0.0)) for o in OUTCOMES)
        for s in forecast_samples
    }
    ok_markets = {s.market_id for s in ok_samples}
    ok_paper = [r for r in paper_rows if r.market_id in ok_markets]
    failed_paper = [r for r in paper_rows if r.market_id not in ok_markets]

    ok_gate1 = evaluate_gate1(ok_samples, min_samples=min_samples)
    ok_gate2 = evaluate_gate2(
        ok_paper, favorite_hit, favorite_cost, min_samples=min_samples
    )
    ok_gate3 = evaluate_gate3(ok_samples, min_samples=min_samples)

    failed_gate1 = evaluate_gate1(failed_samples, min_samples=min_samples)
    failed_gate2 = evaluate_gate2(
        failed_paper, favorite_hit, favorite_cost, min_samples=min_samples
    )
    failed_gate3 = evaluate_gate3(failed_samples, min_samples=min_samples)
    for block in (failed_gate1, failed_gate2, failed_gate3):
        block["verdict"] = VERDICT_UNINTERPRETABLE
        block["promotion_eligible"] = False
        block["note"] = (
            "Gate 0 failed for this cohort — per issue #231 these "
            "numbers cannot explain or promote anything; shown for "
            "transparency only"
        )

    summary = gate0_summary(
        {m: gate0_records.get(m, _no_evidence(m)) for m in
         {s.market_id for s in forecast_samples}}
    )
    # issue #281: pre-wiring cohort reporting — separate count + note,
    # accumulable base excludes the unrecoverable history.
    pre_wiring_markets = {s.market_id for s in pre_wiring_samples}
    summary[GATE0_REASON_PRE_WIRING] = {
        "count": len(pre_wiring_markets),
        "wiring_epoch": WIRING_EPOCH.isoformat(),
        "wiring_ref": (
            "PR #275 merge f43074e (2026-09-18), "
            "preceded by PR #259 @ 52a4f59"
        ),
        "note": (
            "decisions made before the producer→provenance wiring "
            "epoch; bundle evidence is structurally unrecoverable and "
            "does not dilute the post-wiring accumulable sample base"
        ),
    }
    summary["accumulable_lineage_base"] = (
        summary["lineages_audited"] - len(pre_wiring_markets)
    )
    promotion_gate0 = (
        summary["lineages_audited"] > 0
        and summary["gate0_ok_count"] == summary["lineages_audited"]
    )
    return {
        "strategy": label,
        "generated_at": datetime.now(UTC).isoformat(),
        "min_samples": min_samples,
        "gate0_audit": summary,
        "cohorts": {
            COHORT_GATE0_OK: {
                "sample_count": len(ok_samples),
                "gate1": ok_gate1,
                "gate2": ok_gate2,
                "gate3": ok_gate3,
            },
            COHORT_GATE0_FAILED: {
                "sample_count": len(failed_samples),
                "pre_wiring_unrecoverable_count": len(pre_wiring_samples),
                "post_wiring_evidence_gap_count": len(post_wiring_gap_samples),
                "gate1": failed_gate1,
                "gate2": failed_gate2,
                "gate3": failed_gate3,
            },
        },
        "promotion": {
            # 实盘切换条件 (issue #231): Gate 0 全部通过 + Gate 1/2 达标
            "gate0_all_passed": promotion_gate0,
            "gate1": ok_gate1["verdict"],
            "gate2": ok_gate2["verdict"],
            "gate3_monitor": ok_gate3["verdict"],
            "promotion_ready": bool(
                promotion_gate0
                and ok_gate1["verdict"] == VERDICT_PASS
                and ok_gate2["verdict"] == VERDICT_PASS
            ),
            "note": (
                "promotion additionally requires 连续 30 场结算达标 and "
                "explicit human authorization (issue #231)"
            ),
        },
    }


def _no_evidence(market_id: str) -> Gate0Record:
    return Gate0Record(status=GATE0_REASON_NO_EVIDENCE)


def parse_decision_ts(decision_ts: str | None) -> datetime | None:
    """Parse a decision timestamp; tz-AWARE results only (#281 P3-2).

    Same-source parsing as :func:`is_pre_wiring` (PR #282 review
    semantics): naive/unparseable/missing timestamps return ``None``
    rather than a silently offset-assumed datetime, so callers (e.g.
    the first-run selection sort in scripts/verify_gate0_first_run)
    never mis-order mixed timezone suffixes via naive string
    comparison.
    """
    if not decision_ts:
        return None
    try:
        parsed = datetime.fromisoformat(str(decision_ts))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def is_pre_wiring(decision_ts: str) -> bool:
    """True iff the decision predates the wiring epoch (issue #281).

    Boundary semantics: ``decision_ts == WIRING_EPOCH`` counts as
    POST-wiring (a decision at exactly the merge instant had the wiring
    available). Unparseable/missing timestamps count as post-wiring —
    the honest default is the stricter "true gap" cohort, never a
    silent escape into the unrecoverable bucket.

    Timezone-NAIVE timestamps are likewise refused (issue #281 review
    P2): assuming the epoch's tz (+08) would misclassify naive-UTC
    inputs within ±8h of the epoch, so naive inputs fall through to
    the same stricter post-wiring true-gap default instead of a
    silently assumed offset.
    """
    parsed = parse_decision_ts(decision_ts)
    if parsed is None:
        return False
    return parsed < WIRING_EPOCH


def _favorite_hit(sample: ForecastSample) -> bool:
    favorite = max(OUTCOMES, key=lambda o: float(sample.q_mid.get(o, 0.0)))
    return favorite == sample.outcome


def build_v1_archival_card(
    *, label: str, rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """V1 archival scoring (read-only): no independent probability
    distribution exists — Gate 1/3 NOT_EVALUABLE, Gate 2 excess is zero
    by construction (V1 always bet the market favorite)."""
    n = len(rows)
    hits = sum(1 for r in rows if r.get("decision_hit"))
    cumulative = sum(float(r["decision_return_per_share"]) for r in rows)
    return {
        "strategy": label,
        "generated_at": datetime.now(UTC).isoformat(),
        "sample_count": n,
        "scope_note": (
            "canonical final projection (last lineage per decision); the "
            "472-figure in issue #231 counts all analyzable lineages"
        ),
        "hit_count": hits,
        "hit_rate": round(hits / n, 4) if n else None,
        "decision_cumulative_return_per_share": round(cumulative, 4),
        "gate1": {
            "verdict": VERDICT_NOT_EVALUABLE,
            "note": "V1 emits no independent probability distribution "
            "(market-consensus); Brier vs market is undefined",
        },
        "gate2": {
            "verdict": VERDICT_NOT_EVALUABLE,
            "note": "100% of V1 decisions bet the market favorite "
            "(issue #231 audit) — excess vs favorite benchmark is 0 "
            "by construction",
        },
        "gate3": {
            "verdict": VERDICT_NOT_EVALUABLE,
            "note": "no probability distribution to calibrate",
        },
        "promotion": {"promotion_ready": False},
    }


# -- Loaders (read-only) -----------------------------------------------------


def _ro_connect(path: Path) -> sqlite3.Connection:
    path = guard_live_db(path)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_prob_column(raw: Any) -> dict[str, float]:
    data = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    missing = [o for o in OUTCOMES if o not in data]
    if missing:
        raise ValueError(
            f"probability column missing outcome key(s): {','.join(missing)}"
        )
    return {o: float(data[o]) for o in OUTCOMES}


def load_v2_forecast_samples(ledgers_db: Path) -> list[ForecastSample]:
    """Settled forecast_ledger rows → normalized samples (read-only)."""
    conn = _ro_connect(Path(ledgers_db))
    try:
        rows = conn.execute(
            "SELECT market_id, lineage_key, decision_ts, settled_at, "
            "p_raw, p_calibrated, q_mid, outcome, provenance "
            "FROM forecast_ledger "
            "WHERE settled_at IS NOT NULL AND outcome IS NOT NULL "
            "ORDER BY settled_at"
        ).fetchall()
    finally:
        conn.close()
    samples = []
    skipped = 0
    for row in rows:
        regime = None
        try:
            provenance = json.loads(row["provenance"])
            regime = provenance.get("research_regime")
        except (ValueError, TypeError):
            pass
        try:
            p_raw = _parse_prob_column(row["p_raw"])
            p_calibrated = _parse_prob_column(row["p_calibrated"])
            q_mid = _parse_prob_column(row["q_mid"])
        except (ValueError, TypeError) as exc:
            skipped += 1
            logger.warning(
                "skipping settled forecast %s (market %s): %s",
                row["lineage_key"],
                row["market_id"],
                exc,
            )
            continue
        samples.append(
            ForecastSample(
                market_id=str(row["market_id"]),
                lineage_key=str(row["lineage_key"]),
                decision_ts=str(row["decision_ts"]),
                settled_at=str(row["settled_at"]),
                p_raw=p_raw,
                p_calibrated=p_calibrated,
                q_mid=q_mid,
                outcome=str(row["outcome"]),
                research_regime=regime,
            )
        )
    if skipped:
        logger.warning(
            "load_v2_forecast_samples: skipped %d malformed row(s) "
            "(incomplete H/D/A probability keys)",
            skipped,
        )
    return samples


V2_STRATEGY_KEY = "football_1x2_edge_sized"
V1_STRATEGY_KEY = "football_1x2_bounded_loss"


def load_v2_paper_rows(trader_db: Path) -> list[PaperRow]:
    """Settled V2 paper rows via the canonical SCOPE_PAPER projection."""
    conn = _ro_connect(Path(trader_db))
    try:
        rows = canonical_result_rows(
            conn,
            scope=SCOPE_PAPER,
            strategy_key=V2_STRATEGY_KEY,
        )
    finally:
        conn.close()
    return [
        PaperRow(
            market_id=str(r["market_id"]),
            realized_pnl=float(r["realized_pnl"]),
            executed_cost=float(r["executed_cost"]),
        )
        for r in rows
        if r["realized_pnl"] is not None and r["executed_cost"] is not None
    ]


def load_v1_final_rows(trader_db: Path) -> tuple[dict[str, Any], ...]:
    """Settled V1 final production decisions (archival, read-only)."""
    conn = _ro_connect(Path(trader_db))
    try:
        return canonical_result_rows(
            conn,
            scope="final",
            strategy_key=V1_STRATEGY_KEY,
        )
    finally:
        conn.close()


# -- Markdown rendering -------------------------------------------------------


def _fmt_pct(value: Any) -> str:
    return "n/a" if value is None else f"{value * 100:.2f}%"


def render_markdown(scorecards: Sequence[Mapping[str, Any]]) -> str:
    lines: list[str] = ["# Four-Gate Evaluation Scorecard (issue #231)", ""]
    lines.append(
        f"_generated {datetime.now(UTC).isoformat()} — READ-ONLY evaluation, "
        "no production path touched_"
    )
    for card in scorecards:
        lines += ["", f"## {card.get('strategy', '?')}", ""]
        if card.get("gate0_audit") is not None:
            audit = card["gate0_audit"]
            lines += [
                "### Gate 0 — 数据真的进入模型",
                "",
                f"- lineages audited: **{audit['lineages_audited']}**, "
                f"gate0 ok: **{audit['gate0_ok_count']}**, "
                f"snapshot build ok: {audit['snapshot_build_ok_count']}",
                f"- failure reasons: "
                f"{audit['failure_reason_distribution'] or '{}'}",
            ]
            pre = audit.get(GATE0_REASON_PRE_WIRING)
            if pre:
                lines += [
                    f"- pre-wiring unrecoverable cohort: "
                    f"**{pre['count']}** lineage(ies) decided before "
                    f"{pre['wiring_epoch']} ({pre['wiring_ref']}) — "
                    "structurally unrecoverable, excluded from the "
                    f"accumulable base "
                    f"(accumulable lineages: "
                    f"{audit.get('accumulable_lineage_base', 'n/a')})",
                ]
            lines += [
                f"- journal/bundle conflicts: "
                f"{audit.get('journal_bundle_conflicts', 0)} "
                "(markets with both exact-bundle evidence and capture-failure "
                "journal entries)",
                f"- feature field audit over "
                f"{audit['feature_field_audit']['snapshots_audited']} "
                "snapshot(s):",
            ]
            for name, stats in audit["feature_field_audit"]["fields"].items():
                lines.append(
                    f"  - {name}: non-empty "
                    f"{_fmt_pct(stats['non_empty_rate'])} "
                    f"({stats['present']}), fresh {stats['fresh']}"
                )
            lines.append("")
        for cohort, blocks in (card.get("cohorts") or {}).items():
            lines += [
                f"### Cohort: `{cohort}` "
                f"(n={blocks.get('sample_count')})",
                "",
            ]
            if blocks.get("pre_wiring_unrecoverable_count"):
                lines += [
                    f"- pre-wiring unrecoverable: "
                    f"{blocks['pre_wiring_unrecoverable_count']}, "
                    f"post-wiring evidence gap: "
                    f"{blocks.get('post_wiring_evidence_gap_count', 'n/a')} "
                    "(issue #281 — only the latter can still grow "
                    "evidence)",
                ]
            for gate_name in ("gate1", "gate2", "gate3"):
                block = blocks.get(gate_name) or {}
                lines.append(
                    f"- **{gate_name.upper()}**: `{block.get('verdict')}`"
                    + (
                        f" — Brier model {block.get('brier_model')} vs "
                        f"market {block.get('brier_market')}, "
                        f"p={block['paired_brier_test']['p_value']}"
                        if gate_name == "gate1"
                        and block.get("paired_brier_test")
                        else ""
                    )
                    + (
                        f" — ROI {block.get('strategy_roi')} vs favorite "
                        f"{block.get('favorite_benchmark_roi')} "
                        f"(excess {block.get('excess_roi')})"
                        if gate_name == "gate2"
                        and block.get("strategy_roi") is not None
                        else ""
                    )
                    + (
                        f" — max deviation {block.get('max_deviation_pp')}pp"
                        if gate_name == "gate3"
                        and block.get("max_deviation_pp") is not None
                        else ""
                    )
                )
            lines.append("")
        if card.get("gate0_audit") is not None:
            promotion = card.get("promotion") or {}
            lines += [
                "### Promotion",
                "",
                f"- gate0 all passed: `{promotion.get('gate0_all_passed')}`",
                f"- gate1: `{promotion.get('gate1')}` · "
                f"gate2: `{promotion.get('gate2')}` · "
                f"gate3 monitor: `{promotion.get('gate3_monitor')}`",
                f"- **promotion_ready: `{promotion.get('promotion_ready')}`** "
                f"({promotion.get('note', '')})",
                "",
            ]
        if card.get("sample_count") is not None:
            lines += [
                f"- settled samples: **{card['sample_count']}**, "
                f"hit rate: {_fmt_pct(card.get('hit_rate'))}",
                f"- gate1: `{card['gate1']['verdict']}` ({card['gate1']['note']})",
                f"- gate2: `{card['gate2']['verdict']}` ({card['gate2']['note']})",
                f"- gate3: `{card['gate3']['verdict']}`",
            ]
    return "\n".join(lines) + "\n"


# -- CLI ---------------------------------------------------------------------


def default_ledgers_db() -> Path:
    return repo_root() / "data" / "strategy-v2" / "ledgers.db"


def default_runs_dir() -> Path:
    return repo_root() / "runs"


def default_report_dir() -> Path:
    return repo_root() / "data" / "four-gates"


def _atomic_write(path: Path, text: str) -> None:
    """Write via tmp file + ``os.replace`` so readers never see a
    torn/partial artifact (P3-7)."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def run_cli(args: Any) -> int:
    """``trader.py four-gates`` entry point (read-only)."""
    trader_db = Path(
        args.db
        if getattr(args, "db", None)
        else resolve_db_path(None)
    )
    ledgers_db = Path(
        args.ledgers_db
        if getattr(args, "ledgers_db", None)
        else default_ledgers_db()
    )
    runs_dir = Path(getattr(args, "runs_dir", None) or default_runs_dir())
    bundles_root = Path(getattr(args, "bundles_root", None) or repo_root() / "data")

    gate0_records = scan_gate0_evidence(bundles_root, runs_dir)

    v2_samples = load_v2_forecast_samples(ledgers_db)
    v2_paper = load_v2_paper_rows(trader_db)
    v2_card = build_v2_scorecard(
        label="V2 (football_1x2_edge_sized, market-blind)",
        forecast_samples=v2_samples,
        paper_rows=v2_paper,
        gate0_records=gate0_records,
    )

    v1_rows = load_v1_final_rows(trader_db)
    v1_card = build_v1_archival_card(
        label="V1 (football_1x2_bounded_loss, archived)", rows=v1_rows
    )

    scorecards = [v2_card, v1_card]
    markdown = render_markdown(scorecards)

    if getattr(args, "report", False):
        report_dir = Path(
            getattr(args, "report_dir", None) or default_report_dir()
        )
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        json_path = report_dir / f"scorecard-{stamp}.json"
        md_path = report_dir / f"report-{stamp}.md"
        scorecard_json = json.dumps(scorecards, indent=2, ensure_ascii=False)
        _atomic_write(json_path, scorecard_json + "\n")
        _atomic_write(md_path, markdown)
        _atomic_write(
            report_dir / "scorecard-latest.json",
            json_path.read_text(encoding="utf-8"),
        )
        _atomic_write(report_dir / "report-latest.md", markdown)
        print(f"report written: {md_path}")
        print(f"scorecard json: {json_path}")

    if getattr(args, "json", False):
        print(json.dumps(scorecards, indent=2, ensure_ascii=False))
    else:
        print(markdown)
    return 0
