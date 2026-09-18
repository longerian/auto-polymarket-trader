"""#253: V2 shadow retrospective → structured lesson events.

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
"""

from __future__ import annotations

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

#: Origin marker for lessons produced by this module.
HINDSIGHT_ORIGIN = "v2-hindsight-shadow"

#: Deterministic lesson-id prefix + fingerprint slice.
_LESSON_ID_PREFIX = "v2cal"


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


def build_hindsight_lessons(
    ledgers_db: str | Path,
    *,
    n_min: int = HINDSIGHT_N_MIN,
    min_effect: float = HINDSIGHT_MIN_EFFECT,
    as_of: str | None = None,
) -> list[Lesson]:
    """Pure function: settled V2 samples → candidate lessons.

    Computes the strategy-wide shadow calibration statistics over
    settled forecast rows:

    - ``n`` settled samples, ``hits`` where the frozen
      ``selected_outcome`` won;
    - ``mean_p`` = mean p_calibrated(selected_outcome);
    - ``calibration_error`` = hit_rate - mean_p (positive ⇒ the model
      was UNDERconfident on its own top pick);
    - mean model Brier score over the settled distribution.

    A lesson is emitted only when ``n >= n_min`` AND
    ``|calibration_error| >= min_effect`` — the retrospective never
    freezes a "no detectable miscalibration" hypothesis (that is the
    null, not a lesson).
    """
    import json
    from statistics import fmean

    samples = _settled_v2_samples(ledgers_db)
    if len(samples) < n_min:
        return []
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
    hit_rate = hits / n
    mean_p = fmean(ps)
    calibration_error = hit_rate - mean_p
    if abs(calibration_error) < min_effect:
        return []
    as_of_iso = as_of or _now_iso()
    direction = "greater" if calibration_error > 0 else "less"
    discovery_window = (
        (min(decision_ts_list), max(decision_ts_list))
        if decision_ts_list
        else None
    )
    statement = (
        f"V2 shadow retrospective over {n} settled forecast-ledger "
        f"samples: model hit rate on its frozen selected_outcome was "
        f"{hit_rate:.3f} vs mean own-forecast probability "
        f"{mean_p:.3f} — the model was "
        f"{'underconfident' if direction == 'greater' else 'overconfident'} "
        f"by {abs(calibration_error):.3f} (mean model Brier "
        f"{fmean(briers):.3f}; market benchmarks excluded by the "
        f"market-blind lesson contract, #253)."
    )

    def _spec() -> HypothesisSpec:
        return HypothesisSpec(
            population=Population(),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction=direction,  # type: ignore[arg-type]
            min_effect=min_effect,
            n_min=n_min,
            params={"source": "v2_forecast_ledger"},
        )

    _fp = hypothesis_fingerprint(
        Lesson(
            lesson_id=f"{_LESSON_ID_PREFIX}-placeholder",
            statement=statement,
            lesson_type=LessonType.MODEL_CALIBRATION,
            hypothesis=_spec(),
            discovery=Discovery(
                source=HINDSIGHT_ORIGIN,
                cutoff=as_of_iso,
                discovery_window=discovery_window,
            ),
            created_at=as_of_iso,
        )
    )
    lesson_id = f"{_LESSON_ID_PREFIX}-{_fp[-12:]}"
    return [
        Lesson(
            lesson_id=lesson_id,
            statement=statement,
            lesson_type=LessonType.MODEL_CALIBRATION,
            hypothesis=_spec(),
            discovery=Discovery(
                source=HINDSIGHT_ORIGIN,
                cutoff=as_of_iso,
                discovery_window=discovery_window,
            ),
            origin=HINDSIGHT_ORIGIN,
            created_at=as_of_iso,
        )
    ]


def emit_v2_hindsight_lessons(
    registry_root: str | Path,
    ledgers_db: str | Path,
    *,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Emit hindsight lessons into the registry (idempotent).

    Returns a report dict ``{"created": [...], "skipped": [...],
    "reason": ...}``. Idempotency: a lesson whose
    ``hypothesis_fingerprint`` already exists in the event log is
    skipped (the registry would reject it anyway — structural dedup
    is a #215 contract — but we skip BEFORE appending so the emission
    is a clean no-op, not an error).

    Fail-open at the CALLER (settlement hook): registry/ledger errors
    propagate here and are caught by the pipeline hook so the
    retrospective can never block settlement.
    """
    from trader.lessons.registry import LessonRegistry

    registry = LessonRegistry(Path(registry_root))
    lessons = build_hindsight_lessons(ledgers_db, as_of=as_of)
    report: dict[str, Any] = {
        "created": [],
        "skipped": [],
        "candidates": len(lessons),
    }
    if not lessons:
        report["reason"] = "below_threshold_or_no_samples"
        return report
    existing_fingerprints = {
        event["payload"].get("hypothesis_fingerprint")
        for event in registry._load_events()
        if event["event_type"] == "lesson_created"
    }
    for lesson in lessons:
        fp = hypothesis_fingerprint(lesson)
        if fp in existing_fingerprints:
            report["skipped"].append(lesson.lesson_id)
            continue
        registry.create_lesson(lesson)
        report["created"].append(lesson.lesson_id)
    return report


__all__ = [
    "HINDSIGHT_MIN_EFFECT",
    "HINDSIGHT_N_MIN",
    "HINDSIGHT_ORIGIN",
    "build_hindsight_lessons",
    "emit_v2_hindsight_lessons",
]
