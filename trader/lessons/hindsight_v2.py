"""#253/#269: V2 shadow retrospective → structured lesson events.

The V2 影子复盘 (shadow retrospective: settled ``forecast_ledger``
Brier / calibration analysis — the same settled-sample surface the
shadow calibrator in ``trader/calibration_shadow.py`` reads) must
feed its findings back into the lesson registry (#215) so the
experience loop closes: hindsight findings become machine-readable
lessons that the NEXT round of V2 T-24 research delegations can
retrieve (``trader/lessons/injection.py``).

Contract guards:

- ``LessonRegistry.create_lesson`` is the ONLY machine ingest entry —
  this module never writes ``lesson-events.jsonl`` directly (#215
  hard boundary). Emission happens through the registry, which
  hash-chains and enforces structural dedup.
- Emitted lessons are RAW hypotheses (``lesson_created`` events,
  support_status=raw until the #215 validators run) — the shadow
  retrospective never self-certifies a lesson as supported.
- market-blind hygiene: the frozen hypothesis/statement carries ONLY
  the model's own forecast-performance numbers (Brier / calibration
  error of ``p_calibrated``). Market-side benchmarks
  (``market_brier_score``, q_mid, prices) are structurally excluded
  so the lesson can later round-trip into the market-blind research
  prompt without leaking decision-time market information.
- Strategy-wide population: the forecast ledger carries no league
  column, so the emitted hypothesis population is league-agnostic
  (``league=None``) — it matches EVERY candidate in retrieval.

#269 additions:

- **Regime-aware statistics**: settled samples are segmented by the
  research-regime boundary registry (SSOT: config.toml
  ``[research_regimes]``, consumed via
  ``trader.calibration_shadow.load_boundaries``; the module-level
  ``DEFAULT_BOUNDARIES`` fallback is drift-guarded by test). A
  lesson is computed and frozen PER REGIME — never across regime
  boundaries, where different research inputs make the samples
  incomparable and would freeze self-contradictory lessons.
- **Supersede-on-material-shift**: when the latest hindsight
  generation for a regime shows a calibration error that moved by at
  least ``SUPERSEDE_DELTA`` (signed, so a direction FLIP also
  supersedes), a NEW lesson generation is registered (carrying
  ``supersedes``) and the old one is annotated via
  ``LessonRegistry.supersede_lesson`` — the old record is never
  deleted or rewritten, the full chain stays in the append-only log,
  and the injection side only ever surfaces the chain tail.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.lessons.spec import (
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
    hypothesis_fingerprint,
)

#: Minimum settled-sample budget before a hindsight lesson may be
#: emitted (aligned with the #215 default ``n_min`` floor).
HINDSIGHT_N_MIN = 30

#: Minimum absolute calibration error (|hit_rate - mean_p|) before a
#: hypothesis is worth freezing — below this the shadow retrospective
#: is indistinguishable from "well calibrated" noise.
HINDSIGHT_MIN_EFFECT = 0.03

#: #269: minimum SIGNED change in calibration_error vs the current
#: chain tail before a new lesson generation supersedes the old one.
#:
#: Rationale: the sampling noise of a hit-rate estimate is roughly
#: ``0.5 / sqrt(n)`` (worst-case p(1-p)); at the #215 default
#: ``n_min = 30`` that is ≈0.09, at n = 100 it is 0.05. Requiring a
#: 0.05 signed shift means: (a) at n ≈ 100 a shift is ~1σ — large
#: enough to be more than resampling noise; (b) at small n we
#: UNDER-supersede (conservative: fewer, more meaningful chain
#: events); (c) it is comfortably above the 0.03 emission floor so a
#: newly-qualifying lesson near the floor does not immediately
#: re-chain, while the issue's motivating case (0.05 → 0.20) clears
#: it 3×. Signed comparison means an underconfident → overconfident
#: flip (e.g. +0.05 → −0.06) supersedes too — opposite-direction
#: lessons in the same regime would otherwise contradict each other.
SUPERSEDE_DELTA = 0.05

#: Origin marker for lessons produced by this module.
HINDSIGHT_ORIGIN = "v2-hindsight-shadow"

#: Deterministic lesson-id prefix + fingerprint slice.
_LESSON_ID_PREFIX = "v2cal"

#: Legacy pre-#269 statements froze the magnitude as
#: ``"... by 0.250 (mean model Brier ..."`` — the only recoverable
#: magnitude for chain tails created before ``observed_stats``
#: existed. Strict on purpose: anything unparsable → no supersede
#: (keep the old lesson rather than act on a guess).
_LEGACY_MAGNITUDE_PATTERN = re.compile(
    r"by ([0-9]+\.[0-9]+) \(mean model Brier"
)


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _settled_v2_samples(ledgers_db: str | Path) -> list[dict[str, Any]]:
    """Settled forecast rows (the V2 pipeline is the only writer)."""
    from trader.ledgers import LedgerStore

    store = LedgerStore(Path(ledgers_db))
    return [
        row
        for row in store.forecast_records()
        if row.get("outcome") is not None
        and row.get("selected_outcome") is not None
        and row.get("brier_score") is not None
    ]


def resolve_regime_boundaries(
    boundaries: list[tuple[str, datetime]] | None = None,
) -> list[tuple[str, datetime]]:
    """#269: resolve the regime-boundary SSOT for segmentation.

    Explicit ``boundaries`` win (tests / callers with a loaded
    config). Otherwise the config.toml ``[research_regimes]``
    registry is loaded via ``load_boundaries`` (fail-closed drift
    guard vs ``strategy_v2.research_regime_b_effective``); if no
    config is reachable (exotic cwd, hermetic harness) the
    drift-guarded ``DEFAULT_BOUNDARIES`` fallback keeps the module
    importable and deterministic.
    """
    if boundaries is not None:
        return boundaries
    try:
        from trader.calibration_shadow import load_boundaries
        from trader.config import load_config

        return load_boundaries(load_config("config.toml"))
    except Exception as exc:  # noqa: BLE001 — fallback only, never block
        # P2 (review): keep the fail-open DEFAULT_BOUNDARIES fallback
        # but never silently — ops must be able to see that the
        # config-resolution path degraded.
        import logging

        logging.getLogger(__name__).warning(
            "resolve_regime_boundaries: config 解析失败降级 "
            "DEFAULT_BOUNDARIES (%s: %s)",
            type(exc).__name__,
            exc,
        )
        from trader.calibration_shadow import DEFAULT_BOUNDARIES

        return list(DEFAULT_BOUNDARIES)


def _regime_stats(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-regime settled-sample statistics (pure)."""
    import json
    from statistics import fmean

    hits = 0
    ps: list[float] = []
    briers: list[float] = []
    decision_ts_list: list[str] = []
    for row in samples:
        selected = str(row["selected_outcome"])
        if selected == str(row["outcome"]):
            hits += 1
        p_cal = row["p_calibrated"]
        if isinstance(p_cal, str):
            p_cal = json.loads(p_cal)
        ps.append(float(p_cal[selected]))
        briers.append(float(Decimal(str(row["brier_score"]))))
        decision_ts_list.append(str(row["decision_ts"]))
    n = len(samples)
    return {
        "n": n,
        "hits": hits,
        "hit_rate": hits / n,
        "mean_p": fmean(ps),
        "mean_model_brier": fmean(briers),
        "decision_ts_min": (
            min(decision_ts_list) if decision_ts_list else None
        ),
        "decision_ts_max": (
            max(decision_ts_list) if decision_ts_list else None
        ),
    }


def build_hindsight_lessons(
    ledgers_db: str | Path,
    *,
    n_min: int = HINDSIGHT_N_MIN,
    min_effect: float = HINDSIGHT_MIN_EFFECT,
    as_of: str | None = None,
    boundaries: list[tuple[str, datetime]] | None = None,
) -> list[Lesson]:
    """Pure function: settled V2 samples → candidate lessons.

    #269: samples are segmented by research regime
    (``regime_of(decision_ts)`` — never mixed across regime
    boundaries) and one candidate lesson is produced PER REGIME that
    clears both floors:

    - ``n >= n_min`` settled samples inside the regime;
    - ``|calibration_error| >= min_effect`` where
      ``calibration_error = hit_rate - mean p_calibrated``
      (positive ⇒ the model was UNDERconfident on its own top pick).

    The regime label is frozen into ``hypothesis.params["regime"]``
    so the #215 structural fingerprint discriminates regimes (two
    regime-scoped lessons are different hypotheses), and the
    observed snapshot is recorded in ``observed_stats`` (advisory,
    not part of the fingerprint).
    """
    from trader.calibration_shadow import regime_of

    resolved = resolve_regime_boundaries(boundaries)
    by_regime: dict[str, list[dict[str, Any]]] = {}
    for row in _settled_v2_samples(ledgers_db):
        regime = regime_of(str(row["decision_ts"]), resolved)
        by_regime.setdefault(regime, []).append(row)
    as_of_iso = as_of or _now_iso()
    lessons: list[Lesson] = []
    for regime in sorted(by_regime):
        stats = _regime_stats(by_regime[regime])
        if stats["n"] < n_min:
            continue
        calibration_error = stats["hit_rate"] - stats["mean_p"]
        if abs(calibration_error) < min_effect:
            continue
        direction = "greater" if calibration_error > 0 else "less"
        discovery_window = (
            (stats["decision_ts_min"], stats["decision_ts_max"])
            if stats["decision_ts_min"]
            else None
        )
        statement = (
            f"V2 shadow retrospective (research regime {regime}) over "
            f"{stats['n']} settled forecast-ledger samples: model hit "
            f"rate on its frozen selected_outcome was "
            f"{stats['hit_rate']:.3f} vs mean own-forecast probability "
            f"{stats['mean_p']:.3f} — the model was "
            f"{'underconfident' if direction == 'greater' else 'overconfident'} "
            f"by {abs(calibration_error):.3f} (mean model Brier "
            f"{stats['mean_model_brier']:.3f}; market benchmarks excluded "
            f"by the market-blind lesson contract, #253)."
        )
        observed_stats = {
            "regime": regime,
            "n": stats["n"],
            "hits": stats["hits"],
            "hit_rate": stats["hit_rate"],
            "mean_p": stats["mean_p"],
            "calibration_error": calibration_error,
            "mean_model_brier": stats["mean_model_brier"],
        }

        def _spec(params: dict[str, Any]) -> HypothesisSpec:
            return HypothesisSpec(
                population=Population(),
                metric="calibration_error",
                comparator=Comparator(type="constant", value=0.0),
                direction=direction,  # type: ignore[arg-type]
                min_effect=min_effect,
                n_min=n_min,
                params=params,
            )

        def _lesson(params: dict[str, Any]) -> Lesson:
            return Lesson(
                lesson_id="placeholder",
                statement=statement,
                lesson_type=LessonType.MODEL_CALIBRATION,
                hypothesis=_spec(params),
                discovery=Discovery(
                    source=HINDSIGHT_ORIGIN,
                    cutoff=as_of_iso,
                    discovery_window=discovery_window,
                ),
                origin=HINDSIGHT_ORIGIN,
                created_at=as_of_iso,
                observed_stats=observed_stats,
            )

        # Base fingerprint: regime-scoped structural hypothesis. The
        # deterministic lesson_id/fingerprint derivation stays pure —
        # chain_seq disambiguation (collision with a historical,
        # already-superseded generation of the same regime/direction)
        # is resolved by the EMIT side, never here.
        base = _lesson({"source": "v2_forecast_ledger", "regime": regime})
        fp = hypothesis_fingerprint(base)
        lesson_id = f"{_LESSON_ID_PREFIX}-{fp[-12:]}"
        lessons.append(base.model_copy(update={"lesson_id": lesson_id}))
    return lessons


def _tail_signed_error(lesson_payload: dict[str, Any]) -> float | None:
    """Signed calibration_error of an existing hindsight lesson.

    #269 lessons carry ``observed_stats``. Legacy pre-#269 lessons
    only froze the magnitude inside the statement — recovered via a
    STRICT regex on our own frozen format; anything unparsable
    returns None (the caller then declines to supersede: keep the
    old lesson rather than act on a guess).
    """
    observed = lesson_payload.get("observed_stats") or {}
    err = observed.get("calibration_error")
    if isinstance(err, (int, float)):
        return float(err)
    match = _LEGACY_MAGNITUDE_PATTERN.search(
        str(lesson_payload.get("statement") or "")
    )
    if match is None:
        return None
    sign = (
        1.0
        if (lesson_payload.get("hypothesis") or {}).get("direction")
        == "greater"
        else -1.0
    )
    return sign * float(match.group(1))


def _hindsight_chain_tail(
    events: list[dict[str, Any]], *, regime: str
) -> dict[str, Any] | None:
    """Latest non-superseded hindsight lesson for ``regime``.

    Legacy pre-#269 lessons carry no ``params["regime"]`` (they were
    computed cross-regime); they count as tails of EVERY regime so
    the first regime-scoped generation can supersede them instead of
    leaving stale cross-regime snapshots alive forever.
    """
    superseded = {
        e["lesson_id"]
        for e in events
        if e["event_type"] == "lesson_superseded"
    }
    tail: dict[str, Any] | None = None
    for event in events:
        if event["event_type"] != "lesson_created":
            continue
        lesson = event["payload"]["lesson"]
        if lesson.get("origin") != HINDSIGHT_ORIGIN:
            continue
        params = (lesson.get("hypothesis") or {}).get("params") or {}
        if params.get("source") != "v2_forecast_ledger":
            continue
        lesson_regime = params.get("regime")
        if lesson_regime is not None and lesson_regime != regime:
            continue
        if lesson["lesson_id"] in superseded:
            continue
        tail = lesson
    return tail


def emit_v2_hindsight_lessons(
    registry_root: str | Path,
    ledgers_db: str | Path,
    *,
    as_of: str | None = None,
    boundaries: list[tuple[str, datetime]] | None = None,
) -> dict[str, Any]:
    """Emit hindsight lessons into the registry (idempotent, #269).

    Returns a report dict ``{"created": [...], "skipped": [...],
    "superseded": {old: new, ...}, "candidates": n, "reason": ...}``.

    Idempotency (same settled data ⇒ clean no-op):

    - a candidate whose ``hypothesis_fingerprint`` already exists is
      skipped BEFORE any append;
    - a candidate whose fingerprint equals the current chain tail's
      fingerprint is by construction the same generation (the band
      logic below guarantees within-fingerprint error movement is
      < SUPERSEDE_DELTA), so re-running on unchanged data never
      re-chains.

    Supersede (#269): when the current regime chain tail exists and
    the SIGNED calibration error moved by ≥ ``SUPERSEDE_DELTA``
    (direction flips included), a new generation is created
    (``supersedes`` frozen on the lesson) and the tail is annotated
    via ``LessonRegistry.supersede_lesson`` — append-only audit
    chain, old records never deleted or rewritten.

    Fail-open at the CALLER (settlement hook): registry/ledger errors
    propagate here and are caught by the pipeline hook so the
    retrospective can never block settlement.
    """
    from trader.lessons.registry import LessonRegistry

    registry = LessonRegistry(Path(registry_root))
    lessons = build_hindsight_lessons(
        ledgers_db, as_of=as_of, boundaries=boundaries
    )
    report: dict[str, Any] = {
        "created": [],
        "skipped": [],
        # P3-b (review): per-lesson machine-readable skip reason
        # (skipped_existing_fingerprint / skipped_delta_below_threshold
        # / unparsable_legacy_tail) — report layer only, the event
        # stream is untouched.
        "skip_reasons": {},
        "superseded": {},
        "candidates": len(lessons),
    }
    if not lessons:
        report["reason"] = "below_threshold_or_no_samples"
        return report
    for lesson in lessons:
        events = registry._load_events()
        existing = {
            event["payload"].get("hypothesis_fingerprint")
            for event in events
            if event["event_type"] == "lesson_created"
        }
        regime = str(lesson.hypothesis.params["regime"])
        tail = _hindsight_chain_tail(events, regime=regime)
        new_error = float(lesson.observed_stats["calibration_error"])  # type: ignore[index]
        if tail is not None:
            tail_error = _tail_signed_error(tail)
            if tail_error is None:
                # legacy snapshot with unrecoverable magnitude: keep
                # the old lesson, never supersede on a guess.
                # P3-a (review): surface the permanent skip so ops can
                # spot the deadlock risk instead of a silent no-op.
                report["skipped"].append(lesson.lesson_id)
                report["skip_reasons"][lesson.lesson_id] = (
                    "unparsable_legacy_tail"
                )
                report["reason"] = "unparsable_legacy_tail"
                continue
            if abs(new_error - tail_error) < SUPERSEDE_DELTA:
                report["skipped"].append(lesson.lesson_id)
                report["skip_reasons"][lesson.lesson_id] = (
                    "skipped_existing_fingerprint"
                    if hypothesis_fingerprint(lesson) in existing
                    else "skipped_delta_below_threshold"
                )
                continue
        # fingerprint collision can only be with a SUPERSEDED older
        # generation (same regime+direction, error cycled back into
        # an old band): disambiguate deterministically with the
        # smallest free chain_seq so the registry's structural dedup
        # stays satisfied while the chain keeps growing.
        candidate = lesson
        seq = 1
        while hypothesis_fingerprint(candidate) in existing:
            seq += 1
            candidate = lesson.model_copy(
                update={
                    "hypothesis": lesson.hypothesis.model_copy(
                        update={
                            "params": {
                                **lesson.hypothesis.params,
                                "chain_seq": seq,
                            }
                        }
                    )
                }
            )
        if seq > 1:
            fp = hypothesis_fingerprint(candidate)
            candidate = candidate.model_copy(
                update={"lesson_id": f"{_LESSON_ID_PREFIX}-{fp[-12:]}"}
            )
        if tail is not None:
            candidate = candidate.model_copy(
                update={"supersedes": tail["lesson_id"]}
            )
        registry.create_lesson(candidate)
        report["created"].append(candidate.lesson_id)
        if candidate.supersedes:
            registry.supersede_lesson(
                tail["lesson_id"],  # type: ignore[index]
                superseded_by=candidate.lesson_id,
                reason="calibration_magnitude_shift",
                evidence={
                    "regime": regime,
                    "old_calibration_error": tail_error,  # type: ignore[has-type]
                    "new_calibration_error": new_error,
                    "delta": abs(new_error - tail_error),  # type: ignore[has-type]
                    "threshold": SUPERSEDE_DELTA,
                },
                at=candidate.created_at,
            )
            report["superseded"][tail["lesson_id"]] = candidate.lesson_id  # type: ignore[index]
    return report


__all__ = [
    "HINDSIGHT_MIN_EFFECT",
    "HINDSIGHT_N_MIN",
    "HINDSIGHT_ORIGIN",
    "SUPERSEDE_DELTA",
    "build_hindsight_lessons",
    "emit_v2_hindsight_lessons",
    "resolve_regime_boundaries",
]
