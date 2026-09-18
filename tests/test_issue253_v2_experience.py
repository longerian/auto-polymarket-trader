"""Issue #253: v2 (edge_sized_v2) experience-loop wiring.

Three regression surfaces:

1. lesson retrieval + market-blind prompt injection
   (``research_lesson_context`` → ``experience_context``);
2. v2 shadow-review lesson events into the #215 registry
   (``emit_v2_shadow_lesson_event``);
3. market-blind guards on both paths (whitelist projection, lexical
   statement scan, envelope assert, event payload assert).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from trader.lessons.registry import LessonRegistry
from trader.lessons.spec import (
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)
from trader.lessons.v2_experience import (
    INJECTABLE_LESSON_FIELDS,
    V2_SHADOW_REVIEW_ORIGIN_PREFIX,
    emit_v2_shadow_lesson_event,
    research_lesson_context,
)
from trader.market_blind import (
    FORBIDDEN_MARKET_CONTEXT_KEYS,
    assert_market_blind,
    build_t24_envelope_v2,
)

_NOW = "2026-09-18T00:00:00+00:00"


def _make_supported_registry(
    root: Path,
    *,
    lesson_id: str = "L901",
    league: str | None = "eng.1",
    statement: str = "英超平局率基准观察（测试 lesson）",
) -> LessonRegistry:
    registry = LessonRegistry(root)
    lesson = Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league=league),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues", value=None),
            direction="greater",
            min_effect=0.03,
            n_min=30,
            revalidate_every_days=365,
        ),
        discovery=Discovery(source="test", cutoff="2026-08-01"),
        created_at=_NOW,
    )
    registry.create_lesson(lesson)
    registry.record_validation(
        {
            "lesson_id": lesson_id,
            "validation_id": "V001",
            "computed_at": _NOW,
            "gate": "SUPPORTED",
            "batch_id": "batch-t",
            "stats": {"n": 100, "q_value": 0.01},
        }
    )
    registry.rebuild_projection()
    return registry


def _candidate(competition: str = "epl") -> SimpleNamespace:
    return SimpleNamespace(
        candidate_key="epl-ars-che",
        competition=competition,
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_utc=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        question="Arsenal vs Chelsea: who wins?",
        market_id="m-001",
        rules="90 minute result",
    )


# ── 1. retrieval + injection ───────────────────────────────────────────────


def test_research_lesson_context_retrieves_league_supported_lessons(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lesson-registry"
    _make_supported_registry(root)
    context = research_lesson_context(root, "epl", now=_NOW)
    assert context is not None
    assert context["selection"] == "league:eng.1"
    assert len(context["lessons"]) == 1
    injected = context["lessons"][0]
    assert injected["lesson_id"] == "L901"
    assert set(injected) <= set(INJECTABLE_LESSON_FIELDS)
    # league-scoped: another league's competition retrieves nothing
    assert research_lesson_context(root, "bun", now=_NOW) is None
    # unknown competition / missing registry: fail-open None
    assert research_lesson_context(root, "ufc", now=_NOW) is None
    assert (
        research_lesson_context(tmp_path / "missing", "epl", now=_NOW) is None
    )


def test_t24_envelope_v2_carries_experience_context(tmp_path: Path) -> None:
    root = tmp_path / "lesson-registry"
    _make_supported_registry(root)
    context = research_lesson_context(root, "epl", now=_NOW)
    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        lesson_context=context,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["experience_context"]["selection"] == "league:eng.1"
    assert_market_blind(envelope)
    # the envelope builder stays None-safe without lessons
    _, plain = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research2",
        time_budget_seconds=300,
    )
    plain_env = json.loads(plain.read_text(encoding="utf-8").split("\n", 1)[1])
    assert "experience_context" not in plain_env


# ── 2. v2 shadow-review lesson events ─────────────────────────────────────


def _settled_row(market_outcome: str = "home") -> dict:
    return {
        "p_raw": {"home": "0.5", "draw": "0.3", "away": "0.2"},
        "outcome": market_outcome,
        "settled_at": "2026-09-17T18:30:00+00:00",
    }


def test_emit_v2_shadow_lesson_event_appends_registry_event(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lesson-registry"
    registry = _make_supported_registry(root)
    event = emit_v2_shadow_lesson_event(
        root,
        market_id="m-42",
        settled_forecast_rows=[_settled_row()],
        now=_NOW,
    )
    assert event is not None
    assert event["event_type"] == "lesson_created"
    assert event["lesson_id"].startswith("LV2-")

    lines = (root / "lesson-events.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    appended = json.loads(lines[-1])
    assert appended == event
    lesson = appended["payload"]["lesson"]
    assert lesson["origin"] == f"{V2_SHADOW_REVIEW_ORIGIN_PREFIX}:m-42"
    assert lesson["lesson_type"] == "model_calibration"
    assert lesson["hypothesis"]["params"]["v2_market_id"] == "m-42"
    # projection rebuilt and includes the new lesson
    entries = registry.lesson_entries(now=_NOW)
    assert any(e["lesson_id"] == appended["lesson_id"] for e in entries)

    # idempotent: re-settling the same market emits nothing new
    assert (
        emit_v2_shadow_lesson_event(
            root,
            market_id="m-42",
            settled_forecast_rows=[_settled_row()],
            now=_NOW,
        )
        is None
    )
    # a different market still emits (fingerprint discriminated by params)
    assert (
        emit_v2_shadow_lesson_event(
            root,
            market_id="m-43",
            settled_forecast_rows=[_settled_row("draw")],
            now=_NOW,
        )
        is not None
    )
    # nothing settled → None
    assert (
        emit_v2_shadow_lesson_event(
            root,
            market_id="m-44",
            settled_forecast_rows=[{"p_raw": _settled_row()["p_raw"]}],
            now=_NOW,
        )
        is None
    )


# ── 3. market-blind guards ────────────────────────────────────────────────


def test_leaky_statement_is_excluded_from_injection(tmp_path: Path) -> None:
    root = tmp_path / "lesson-registry"
    _make_supported_registry(
        root,
        statement="该联赛 best_ask 均值 0.55，市场隐含概率偏高（泄漏样例）",
    )
    context = research_lesson_context(root, "epl", now=_NOW)
    assert context is None, "leaky lesson must be dropped (no lessons left)"


def test_injected_text_and_event_payload_carry_no_market_price_fields(
    tmp_path: Path,
) -> None:
    root = tmp_path / "lesson-registry"
    _make_supported_registry(root)
    context = research_lesson_context(root, "epl", now=_NOW)
    assert context is not None
    serialized = json.dumps(context, ensure_ascii=False).lower()
    for key in FORBIDDEN_MARKET_CONTEXT_KEYS:
        if len(key) >= 2:
            assert key not in serialized, key

    event = emit_v2_shadow_lesson_event(
        root,
        market_id="m-77",
        settled_forecast_rows=[
            {
                "p_raw": {"home": "0.5", "draw": "0.3", "away": "0.2"},
                "outcome": "home",
                "settled_at": "2026-09-17T18:30:00+00:00",
                # decision-time market fields present in the ledger row
                # must NEVER reach the lesson event
                "q_mid": {"home": "0.55", "draw": "0.28", "away": "0.17"},
                "best_bid": {"home": "0.54"},
                "best_ask": {"home": "0.56"},
                "spread": {"home": "0.02"},
                "market_brier_score": "0.19",
            }
        ],
        now=_NOW,
    )
    assert event is not None
    event_text = json.dumps(event, ensure_ascii=False).lower()
    for key in FORBIDDEN_MARKET_CONTEXT_KEYS:
        if len(key) >= 2:
            assert key not in event_text, key
    assert "0.55" not in event_text  # no market quote VALUE either
    assert_market_blind(event)
