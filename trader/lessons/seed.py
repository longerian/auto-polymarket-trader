"""Seed lessons bootstrapped from lessons-learned.md (2026-08 state).

Per #215 §10 (data-source boundary): K League (kor.1) and Brasileirão
(bra.1) are OUTSIDE the football-data warehouse coverage
(E0/E1/D1/SP1/I1/F1). Their lessons are registered honestly and will
validate to INCONCLUSIVE with ``reason=source_not_available`` — that
IS the fail-closed correct outcome; no data dependency is silently
expanded for acceptance.
"""
from __future__ import annotations

from datetime import UTC, datetime

from trader.lessons.spec import (
    Comparator,
    Condition,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)

_DISCOVERY_REVIEWS = "production-review"

EUROPEAN_PEERS = ("eng.1", "ger.1", "esp.1", "ita.1", "fra.1")


def _lesson(
    lesson_id: str,
    statement: str,
    lesson_type: LessonType,
    hypothesis: HypothesisSpec,
    cutoff: str,
    *,
    origin: str = "lessons-learned.md",
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=lesson_type,
        hypothesis=hypothesis,
        discovery=Discovery(source=_DISCOVERY_REVIEWS, cutoff=cutoff),
        origin=origin,
        # P3-3 (review): dynamic date — a hardcoded created_at lies
        # about when the seed actually entered the registry.
        created_at=datetime.now(UTC).isoformat(),
    )


def seed_lessons() -> list[Lesson]:
    return [
        _lesson(
            "L001",
            "K联赛平局率显著高于欧洲五大联赛基准",
            LessonType.RATE_COMPARISON,
            HypothesisSpec(
                population=Population(league="kor.1", peer_leagues=EUROPEAN_PEERS),
                metric="draw_rate",
                comparator=Comparator(type="peer_leagues"),
                direction="greater",
                min_effect=0.03,
            ),
            "2026-08-08T00:00:00+00:00",
        ),
        _lesson(
            "L002",
            "巴甲平局率显著高于欧洲五大联赛基准",
            LessonType.RATE_COMPARISON,
            HypothesisSpec(
                population=Population(league="bra.1", peer_leagues=EUROPEAN_PEERS),
                metric="draw_rate",
                comparator=Comparator(type="peer_leagues"),
                direction="greater",
                min_effect=0.03,
            ),
            "2026-08-10T00:00:00+00:00",
        ),
        _lesson(
            "L003",
            "p_trade 0.40–0.50 区间预测系统性高估（realized 低于 forecast）",
            LessonType.MODEL_CALIBRATION,
            HypothesisSpec(
                population=Population(probability_bucket=(0.40, 0.50)),
                metric="calibration_error",
                comparator=Comparator(type="constant", value=0.0),
                direction="less",
                min_effect=0.03,
            ),
            "2026-08-11T00:00:00+00:00",
        ),
        _lesson(
            "L004",
            "0.60–0.75 概率区间预测未系统性高估"
            "（realized 不低于 forecast + 2pp，校准误差方向 greater）",
            LessonType.MODEL_CALIBRATION,
            HypothesisSpec(
                population=Population(probability_bucket=(0.60, 0.75)),
                # P2-2 (final review): the frozen spec must match the
                # validator's semantics — model_calibration tests the
                # calibration residual (realized hit-rate minus mean
                # forecast p), never a raw hit-rate vs a constant like
                # the old "hit_rate_vs_constant" 0.60 comparator. The
                # claim is re-frozen in calibration-error terms.
                metric="calibration_error",
                comparator=Comparator(type="constant", value=0.0),
                direction="greater",
                min_effect=0.02,
            ),
            "2026-08-11T00:00:00+00:00",
        ),
        _lesson(
            "L005",
            "football warehouse final_score 观测满足 PIT provenance 契约"
            "（observed_at <= fetched_at）",
            LessonType.PROCESS_INVARIANT,
            HypothesisSpec(
                population=Population(league="eng.1"),
                metric="pit_provenance",
                comparator=Comparator(type="constant", value=0.0),
                direction="greater",
                min_effect=0.01,
                params={"invariant": "warehouse_pit_provenance"},
            ),
            "2026-09-13T00:00:00+00:00",
            origin="issue#215 process contract",
        ),
        _lesson(
            "L006",
            "双方上一赛季平局率均 >30% 时，比赛平局率高于联赛 baseline"
            "（同联赛非条件对照，仓库覆盖域：eng.1）",
            LessonType.CONDITIONAL_RATE,
            HypothesisSpec(
                population=Population(league="eng.1"),
                condition=Condition(
                    kind="both_teams_prior_draw_rate_gt", threshold=0.30
                ),
                metric="draw_rate",
                # P2-1 (convergence review): the frozen statement
                # compares the conditional subset against the SAME
                # league's baseline — the comparator is the league's
                # own non-conditional complement (same_league_complement),
                # NOT European peers. statement / fingerprint /
                # validator now answer the same question.
                comparator=Comparator(type="same_league_complement"),
                direction="greater",
                min_effect=0.03,
            ),
            "2026-08-10T00:00:00+00:00",
            origin="lessons-learned.md #1 观察假设（仓库覆盖域版本）",
        ),
    ]
