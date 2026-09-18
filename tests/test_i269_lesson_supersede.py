"""Issue #269: lesson supersede/refresh + regime-aware hindsight.

Covers the three contract surfaces:

1. Registry supersede mechanics (``lesson_superseded`` event, audit
   chain preserved, projection annotations, fail-closed double
   supersede, dereference/evolution-evidence/injection/lifecycle
   all drop superseded generations).
2. Regime-aware hindsight: settled samples are segmented by the
   research-regime boundary registry — one lesson per regime, never
   mixed across the boundary.
3. Supersede-on-material-shift emission: a signed calibration-error
   move ≥ ``SUPERSEDE_DELTA`` vs the chain tail registers a NEW
   generation (``supersedes`` frozen) and annotates the old one;
   unchanged / small shifts are clean no-ops (idempotency); error
   cycling back into an old band re-chains via deterministic
   ``chain_seq`` disambiguation.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.ledgers import LedgerStore
from trader.lessons.hindsight_v2 import (
    SUPERSEDE_DELTA,
    build_hindsight_lessons,
    emit_v2_hindsight_lessons,
)
from trader.lessons.injection import retrieve_lesson_context
from trader.lessons.lifecycle import due_lesson_ids
from trader.lessons.registry import LessonRegistry, RegistryError
from trader.lessons.spec import (
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
    hypothesis_fingerprint,
)
from trader.lessons.validators import ValidationContext

NOW = "2026-09-18T00:00:00+00:00"
REGIME_B_BOUNDARY = datetime(2026, 9, 12, 7, 15, 0, tzinfo=UTC)
BOUNDARIES = [("B", REGIME_B_BOUNDARY)]
TS_REGIME_A = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
TS_REGIME_B = datetime(2026, 9, 13, 12, 0, tzinfo=UTC)

_PROBS = {"home": "0.55", "draw": "0.25", "away": "0.20"}


# ── fixtures ──────────────────────────────────────────────────────────────


def _ledger(
    tmp_path: Path,
    samples: list[tuple[datetime, bool]],
    *,
    p_home: str = "0.55",
) -> LedgerStore:
    """Settled forecast ledger; each sample is (decision_ts, won_top_pick)."""
    store = LedgerStore(tmp_path / "ledgers.db")
    probs = {"home": p_home, "draw": "0.25", "away": "0.20"}
    for i, (ts, won) in enumerate(samples):
        fid = store.record_forecast(
            market_id=f"m-{i:04d}",
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=1,
            lineage_key=f"run-1:m-{i:04d}",
            p_raw=probs,
            p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"strategy": "football_1x2_bounded_loss"},
            q_mid=probs,
            best_bid=probs,
            best_ask=probs,
            spread=probs,
            selected_outcome="home",
        )
        store.settle_forecast(
            forecast_id=fid,
            winning_outcome="home" if won else "away",
        )
    return store


def _samples_regime_a(n: int, hits: int) -> list[tuple[datetime, bool]]:
    return [(TS_REGIME_A, i < hits) for i in range(n)]


def _samples_regime_b(n: int, hits: int) -> list[tuple[datetime, bool]]:
    return [(TS_REGIME_B, i < hits) for i in range(n)]


def _lesson(lesson_id: str, *, league: str | None = None, seq: int = 1) -> Lesson:
    # ``seq`` varies a structural field so distinct lessons in one
    # registry never collide on hypothesis_fingerprint (mirrors the
    # hindsight ``chain_seq`` disambiguation).
    return Lesson(
        lesson_id=lesson_id,
        statement="eng.1 draw rate above peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league=league),
            metric="draw_rate",
            comparator=Comparator(type="constant", value=0.25),
            direction="greater",
            min_effect=0.03 * seq,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _event_counts(root: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in (root / "lesson-events.jsonl").read_text(
        encoding="utf-8"
    ).splitlines():
        et = json.loads(line)["event_type"]
        counts[et] = counts.get(et, 0) + 1
    return counts


# ── registry: supersede event + projection ───────────────────────────────


def test_supersede_lesson_appends_event_and_annotates_projection(
    tmp_path: Path,
) -> None:
    registry = LessonRegistry(tmp_path)
    registry.create_lesson(_lesson("L-old"))
    registry.create_lesson(_lesson("L-new", seq=2))

    event = registry.supersede_lesson(
        "L-old",
        superseded_by="L-new",
        reason="test-shift",
        evidence={"delta": 0.2},
        at=NOW,
    )
    assert event["event_type"] == "lesson_superseded"
    assert event["payload"]["superseded_by"] == "L-new"

    entries = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}
    assert entries["L-old"]["superseded_by"] == "L-new"
    assert entries["L-new"]["superseded_by"] is None
    # both records survive — append-only audit chain, nothing deleted
    assert set(entries) == {"L-old", "L-new"}


def test_supersede_is_fail_closed(tmp_path: Path) -> None:
    registry = LessonRegistry(tmp_path)
    registry.create_lesson(_lesson("L-a"))
    registry.create_lesson(_lesson("L-b", seq=2))
    with pytest.raises(RegistryError):  # unknown lessons
        registry.supersede_lesson(
            "L-nope", superseded_by="L-b", reason="x", evidence={}, at=NOW
        )
    with pytest.raises(RegistryError):
        registry.supersede_lesson(
            "L-a", superseded_by="L-nope", reason="x", evidence={}, at=NOW
        )
    with pytest.raises(RegistryError):  # self-supersede
        registry.supersede_lesson(
            "L-a", superseded_by="L-a", reason="x", evidence={}, at=NOW
        )
    registry.supersede_lesson(
        "L-a", superseded_by="L-b", reason="x", evidence={}, at=NOW
    )
    with pytest.raises(RegistryError):  # double supersede
        registry.supersede_lesson(
            "L-a",
            superseded_by="L-b",
            reason="again",
            evidence={},
            at=NOW,
        )


def test_superseded_lesson_is_not_usable_evidence(tmp_path: Path) -> None:
    registry = LessonRegistry(tmp_path)
    old = _lesson("L-old")
    registry.create_lesson(old)
    registry.create_lesson(_lesson("L-new", seq=2))
    registry.supersede_lesson(
        "L-old", superseded_by="L-new", reason="r", evidence={}, at=NOW
    )
    entry = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}[
        "L-old"
    ]
    assert entry["superseded_by"] == "L-new"
    assert entry["usable_as_evolution_evidence"] is False


def test_dereference_superseded_lesson_fails_closed(tmp_path: Path) -> None:
    registry = LessonRegistry(tmp_path)
    registry.create_lesson(_lesson("L-old"))
    registry.create_lesson(_lesson("L-new", seq=2))
    registry.supersede_lesson(
        "L-old", superseded_by="L-new", reason="r", evidence={}, at=NOW
    )
    ok, reason = registry.dereference_lesson_ref(
        "L-old", validation_id="V001", validation_hash="sha256:x"
    )
    assert ok is False
    assert reason == "superseded_lesson_reference"


def test_injection_skips_superseded_and_injects_chain_tail(
    tmp_path: Path,
) -> None:
    registry = LessonRegistry(tmp_path)
    registry.create_lesson(_lesson("L-gen1", league="eng.1"))
    registry.create_lesson(
        _lesson("L-gen2", league="eng.1", seq=2).model_copy(
            update={"supersedes": "L-gen1"}
        )
    )
    registry.supersede_lesson(
        "L-gen1",
        superseded_by="L-gen2",
        reason="magnitude_shift",
        evidence={},
        at=NOW,
    )
    wiring = retrieve_lesson_context(tmp_path, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    assert [item["lesson_id"] for item in wiring["lessons"]] == ["L-gen2"]
    assert wiring["excluded"]["superseded"] == 1


def test_lifecycle_never_queues_superseded_lessons(tmp_path: Path) -> None:
    registry = LessonRegistry(tmp_path)
    registry.create_lesson(_lesson("L-dead"))
    registry.create_lesson(_lesson("L-alive", seq=2))
    registry.supersede_lesson(
        "L-dead", superseded_by="L-alive", reason="r", evidence={}, at=NOW
    )
    ctx = ValidationContext(now=NOW)
    due, _ = due_lesson_ids(registry, ctx, now=NOW)
    assert due == ["L-alive"]


# ── regime-aware hindsight ───────────────────────────────────────────────


def test_hindsight_segments_by_regime_no_cross_mixing(tmp_path: Path) -> None:
    # regime A: 40 samples, 32 hits (err +0.25); regime B: 30
    # samples, 12 hits (err = 0.40 - 0.55 = -0.15, overconfident)
    store = _ledger(
        tmp_path,
        _samples_regime_a(40, 32) + _samples_regime_b(30, 12),
    )
    lessons = build_hindsight_lessons(
        store.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(lessons) == 2
    by_regime = {
        lesson.hypothesis.params["regime"]: lesson for lesson in lessons
    }
    assert set(by_regime) == {"A", "B"}
    # per-regime stats never mixed: A keeps its own n / direction
    assert by_regime["A"].observed_stats["n"] == 40
    assert by_regime["A"].hypothesis.direction == "greater"
    assert by_regime["B"].observed_stats["n"] == 30
    assert by_regime["B"].hypothesis.direction == "less"
    # regime frozen into the structural fingerprint: two regimes are
    # two distinct hypotheses
    assert hypothesis_fingerprint(by_regime["A"]) != hypothesis_fingerprint(
        by_regime["B"]
    )
    # statements name their regime and stay market-blind
    from trader.lessons.injection import statement_is_market_blind

    for lesson in lessons:
        assert f"research regime {lesson.hypothesis.params['regime']}" in (
            lesson.statement
        )
        assert statement_is_market_blind(lesson.statement) is True


def test_hindsight_regime_below_n_min_is_silent(tmp_path: Path) -> None:
    # regime B has only 5 samples — no B lesson even though A clears
    store = _ledger(
        tmp_path, _samples_regime_a(40, 32) + _samples_regime_b(5, 0)
    )
    lessons = build_hindsight_lessons(
        store.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert [lesson.hypothesis.params["regime"] for lesson in lessons] == ["A"]


# ── supersede-on-material-shift emission ─────────────────────────────────


def test_hindsight_supersedes_on_magnitude_shift(tmp_path: Path) -> None:
    # gen1: err = 0.80 - 0.55 = +0.25
    store_v1 = _ledger(tmp_path / "v1", _samples_regime_a(40, 32))
    root = tmp_path / "registry"
    first = emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(first["created"]) == 1
    gen1 = first["created"][0]

    # gen2: 80 samples, 72 hits → err = 0.90 - 0.55 = +0.35 (Δ+0.10)
    store_v2 = _ledger(tmp_path / "v2", _samples_regime_a(80, 72))
    second = emit_v2_hindsight_lessons(
        root, store_v2.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(second["created"]) == 1
    gen2 = second["created"][0]
    assert gen2 != gen1
    assert second["superseded"] == {gen1: gen2}

    registry = LessonRegistry(root)
    entries = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}
    # audit chain: old record kept, annotated; new carries supersedes
    assert entries[gen1]["superseded_by"] == gen2
    assert entries[gen2]["supersedes"] == gen1
    assert entries[gen2]["superseded_by"] is None
    # injection surfaces ONLY the chain tail
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert [item["lesson_id"] for item in wiring["lessons"]] == [gen2]
    assert wiring["excluded"]["superseded"] == 1


def test_hindsight_supersede_is_idempotent(tmp_path: Path) -> None:
    store = _ledger(tmp_path / "led", _samples_regime_a(40, 32))
    root = tmp_path / "registry"
    first = emit_v2_hindsight_lessons(
        root, store.path, as_of=NOW, boundaries=BOUNDARIES
    )
    before = _event_counts(root)
    # same settled data, same registry: clean no-op, no duplicate
    # lesson_created AND no duplicate lesson_superseded
    for _ in range(2):
        again = emit_v2_hindsight_lessons(
            root, store.path, as_of=NOW, boundaries=BOUNDARIES
        )
        assert again["created"] == []
        assert again["superseded"] == {}
        assert again["skipped"] == first["created"]
    assert _event_counts(root) == before


def test_hindsight_small_shift_does_not_supersede(tmp_path: Path) -> None:
    # gen1 err = +0.25; gen2 err = +0.2125 (Δ = 0.0375 < 0.05)
    store_v1 = _ledger(tmp_path / "v1", _samples_regime_a(40, 32))
    root = tmp_path / "registry"
    emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    store_v2 = _ledger(tmp_path / "v2", _samples_regime_a(80, 61))
    second = emit_v2_hindsight_lessons(
        root, store_v2.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert second["created"] == []
    assert second["superseded"] == {}
    assert _event_counts(root).get("lesson_superseded", 0) == 0


def test_hindsight_direction_flip_supersedes(tmp_path: Path) -> None:
    # gen1: +0.25 underconfident → gen2: 40 samples 12 hits →
    # err = 0.30 - 0.55 = -0.25 overconfident (signed Δ = 0.50)
    store_v1 = _ledger(tmp_path / "v1", _samples_regime_a(40, 32))
    root = tmp_path / "registry"
    first = emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    store_v2 = _ledger(tmp_path / "v2", _samples_regime_a(40, 12))
    second = emit_v2_hindsight_lessons(
        root, store_v2.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(second["created"]) == 1
    gen2 = second["created"][0]
    assert second["superseded"] == {first["created"][0]: gen2}
    registry = LessonRegistry(root)
    entry = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}[
        gen2
    ]
    assert entry["hypothesis"]["direction"] == "less"


def test_hindsight_error_cycle_rechains_via_chain_seq(
    tmp_path: Path,
) -> None:
    # err cycles 0.25 → 0.10 → back to 0.25: the final generation's
    # fingerprint collides with gen1 (same regime+direction) — the
    # deterministic chain_seq disambiguation must keep the chain
    # growing instead of silently skipping.
    root = tmp_path / "registry"
    store_a = _ledger(tmp_path / "a", _samples_regime_a(40, 32))  # +0.25
    store_b = _ledger(tmp_path / "b", _samples_regime_a(40, 26))  # +0.10
    first = emit_v2_hindsight_lessons(
        root, store_a.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(first["created"]) == 1
    second = emit_v2_hindsight_lessons(
        root, store_b.path, as_of=NOW, boundaries=BOUNDARIES
    )
    third = emit_v2_hindsight_lessons(
        root, store_a.path, as_of=NOW, boundaries=BOUNDARIES
    )
    gen2 = second["created"][0]
    assert third["superseded"] == {gen2: third["created"][0]}
    counts = _event_counts(root)
    assert counts["lesson_created"] == 3
    assert counts["lesson_superseded"] == 2
    # only the tail is injectable; both ancestors excluded
    wiring = retrieve_lesson_context(root, league=None, now=NOW)
    assert [item["lesson_id"] for item in wiring["lessons"]] == (
        third["created"]
    )
    assert wiring["excluded"]["superseded"] == 2


def test_hindsight_regimes_chain_independently(tmp_path: Path) -> None:
    # regime A tail moving does NOT touch the regime B chain
    root = tmp_path / "registry"
    store_v1 = _ledger(
        tmp_path / "v1",
        _samples_regime_a(40, 32) + _samples_regime_b(30, 12),
    )
    first = emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(first["created"]) == 2
    # regime A worsens (err +0.25 → +0.45), regime B unchanged
    store_v2 = _ledger(
        tmp_path / "v2",
        _samples_regime_a(40, 40) + _samples_regime_b(30, 12),
    )
    second = emit_v2_hindsight_lessons(
        root, store_v2.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert len(second["created"]) == 1
    assert len(second["superseded"]) == 1
    assert _event_counts(root)["lesson_superseded"] == 1


def test_supersede_delta_is_above_emission_floor() -> None:
    # design invariant: the shift threshold must exceed the 0.03
    # emission floor so a freshly-qualifying near-floor lesson does
    # not immediately re-chain, and be ≤ 1σ at n=100 (0.5/√100).
    assert 0.03 < SUPERSEDE_DELTA <= 0.05


# ── review fixes: P2 fallback warning + P3 skip-reason granularity ───────


def test_resolve_regime_boundaries_fallback_warns(
    monkeypatch, caplog
) -> None:
    # P2 (review): config load failure must degrade to the
    # drift-guarded DEFAULT_BOUNDARIES fail-open fallback — but NOT
    # silently: a warning with the exception is logged.
    import logging

    import trader.lessons.hindsight_v2 as hv
    from trader.calibration_shadow import DEFAULT_BOUNDARIES

    def _boom(*_a, **_k):
        raise RuntimeError("config kaboom")

    monkeypatch.setattr("trader.config.load_config", _boom)
    with caplog.at_level(logging.WARNING, logger="trader.lessons.hindsight_v2"):
        resolved = hv.resolve_regime_boundaries()
    assert resolved == list(DEFAULT_BOUNDARIES)
    warnings = [
        r for r in caplog.records
        if r.name == "trader.lessons.hindsight_v2"
        and r.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "DEFAULT_BOUNDARIES" in warnings[0].getMessage()
    assert "config kaboom" in warnings[0].getMessage()


def _legacy_tail_lesson(lesson_id: str) -> Lesson:
    # pre-#269 hindsight snapshot: no observed_stats, no regime, and
    # a statement that does NOT match the strict legacy magnitude
    # regex → the signed error is permanently unrecoverable.
    return Lesson(
        lesson_id=lesson_id,
        statement="legacy cross-regime calibration snapshot (no numbers)",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.03,
            params={"source": "v2_forecast_ledger"},
        ),
        discovery=Discovery(
            source="v2-hindsight-shadow", cutoff="2026-01-01T00:00:00+00:00"
        ),
        origin="v2-hindsight-shadow",
        created_at=NOW,
    )


def test_hindsight_unparsable_legacy_tail_annotates_reason(
    tmp_path: Path,
) -> None:
    # P3-a (review): an unparsable legacy tail is permanently
    # skipped (behavior unchanged) but the report must say so.
    root = tmp_path / "registry"
    registry = LessonRegistry(root)
    registry.create_lesson(_legacy_tail_lesson("v2cal-legacy"))

    store = _ledger(tmp_path / "led", _samples_regime_a(40, 32))  # +0.25
    report = emit_v2_hindsight_lessons(
        root, store.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert report["reason"] == "unparsable_legacy_tail"
    assert report["skip_reasons"] and all(
        r == "unparsable_legacy_tail" for r in report["skip_reasons"].values()
    )
    # no supersede event appended; old lesson kept as-is
    assert _event_counts(root).get("lesson_superseded", 0) == 0
    entries = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}
    assert entries["v2cal-legacy"]["superseded_by"] is None


def test_hindsight_skip_reasons_distinguish_causes(tmp_path: Path) -> None:
    # P3-b (review): skip reasons are machine-separable — identical
    # re-run (fingerprint already present) vs. a genuinely new but
    # below-threshold shift.
    root = tmp_path / "registry"
    store_v1 = _ledger(tmp_path / "v1", _samples_regime_a(40, 32))  # +0.25
    emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    # identical re-run → fingerprint already exists
    again = emit_v2_hindsight_lessons(
        root, store_v1.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert again["created"] == []
    assert all(
        r == "skipped_existing_fingerprint"
        for r in again["skip_reasons"].values()
    )
    # near-threshold shift (Δ = 0.0375 < 0.05) with a chain_seq'd
    # tail → a genuinely below-threshold skip (fresh fingerprint)
    tail = Lesson(
        lesson_id="v2cal-seq9",
        statement="regime A calibration snapshot",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.03,
            params={
                "source": "v2_forecast_ledger",
                "regime": "A",
                "chain_seq": 9,
            },
        ),
        discovery=Discovery(
            source="v2-hindsight-shadow", cutoff="2026-01-01T00:00:00+00:00"
        ),
        origin="v2-hindsight-shadow",
        created_at=NOW,
        observed_stats={"regime": "A", "calibration_error": 0.25},
    )
    root2 = tmp_path / "registry2"
    LessonRegistry(root2).create_lesson(tail)
    store_v2 = _ledger(tmp_path / "v2", _samples_regime_a(40, 32))  # +0.25
    shifted = emit_v2_hindsight_lessons(
        root2, store_v2.path, as_of=NOW, boundaries=BOUNDARIES
    )
    assert shifted["created"] == []
    assert all(
        r == "skipped_delta_below_threshold"
        for r in shifted["skip_reasons"].values()
    )
