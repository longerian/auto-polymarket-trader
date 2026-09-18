"""Issue #253: V2 研究链路接入经验闭环 (lesson registry / hindsight).

Covers the two consumption points plus the market-blind hard guard:

1. Lesson-context injection into the V2 T-24 research envelope
   (whitelist projection, support annotation, refuted/price-content
   exclusion, fail-open missing registry, envelope stays
   market-blind).
2. V2 shadow retrospective (settled forecast ledger) → structured
   lesson events through ``LessonRegistry.create_lesson`` (register
   is the only machine ingest), idempotent re-emission, low-n /
   no-signal suppression, and the settlement-hook wiring (fail-open).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.ledgers import LedgerStore
from trader.lessons.hindsight_v2 import (
    HINDSIGHT_N_MIN,
    build_hindsight_lessons,
    emit_v2_hindsight_lessons,
)
from trader.lessons.injection import (
    LESSON_CONTEXT_NOTE,
    project_lesson_market_blind,
    retrieve_lesson_context,
    statement_is_market_blind,
)
from trader.lessons.registry import LessonRegistry
from trader.lessons.spec import (
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)
from trader.market_blind import (
    MarketBlindnessViolation,
    assert_market_blind,
    build_t24_envelope_v2,
)
from trader.pipeline_v2 import settle_v2_market

NOW = "2026-09-18T00:00:00+00:00"


# ── fixtures ──────────────────────────────────────────────────────────────


def _lesson(
    lesson_id: str,
    *,
    statement: str = "draw rate above peers",
    league: str | None = None,
    min_effect: float = 0.03,
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league=league),
            metric="draw_rate",
            comparator=Comparator(type="constant", value=0.25),
            direction="greater",
            min_effect=min_effect,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _registry(tmp_path: Path, *lessons: Lesson) -> Path:
    root = tmp_path / "lesson-registry"
    registry = LessonRegistry(root)
    for lesson in lessons:
        registry.create_lesson(lesson)
    return root


def _candidate() -> SimpleNamespace:
    return SimpleNamespace(
        candidate_key="epl-ars-che",
        competition="eng.1",
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_utc=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        question="Arsenal vs Chelsea: who wins?",
        market_id="m-001",
        rules="90 minute result",
    )


_PROBS = {"home": "0.55", "draw": "0.25", "away": "0.20"}


def _settled_ledger(
    tmp_path: Path, *, n: int, hits: int
) -> LedgerStore:
    """Forecast ledger with ``n`` settled rows, first ``hits`` winning."""
    store = LedgerStore(tmp_path / "ledgers" / "ledgers.db")
    ts = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    for i in range(n):
        fid = store.record_forecast(
            market_id=f"m-{i:03d}",
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=1,
            lineage_key=f"run-1:m-{i:03d}",
            p_raw=_PROBS,
            p_calibrated=_PROBS,
            calibration_version="identity-v0",
            provenance={"strategy": "football_1x2_bounded_loss"},
            q_mid=_PROBS,
            best_bid=_PROBS,
            best_ask=_PROBS,
            spread=_PROBS,
            selected_outcome="home",
        )
        store.settle_forecast(
            forecast_id=fid,
            winning_outcome="home" if i < hits else "away",
        )
    return store


# ── injection: whitelist projection + annotations ────────────────────────


def test_projection_whitelists_fields_and_annotates_raw_as_reference() -> (
    None
):
    entry = {
        "lesson_id": "L001",
        "statement": "eng.1 draw rate above peers",
        "lesson_type": "rate_comparison",
        "support_status": "raw",
        "freshness_status": "fresh",
        "valid_until": None,
        "hypothesis": {
            "population": {"league": "eng.1"},
            "metric": "draw_rate",
            "direction": "greater",
            "min_effect": 0.03,
        },
        # sensitive extras that must NOT survive the projection:
        "last_validation": {"gate": "SUPPORTED"},
        "actionability": {"strategy_keys": ("x",)},
    }
    projected = project_lesson_market_blind(entry)
    assert projected is not None
    assert set(projected) == {
        "lesson_id",
        "lesson_type",
        "statement",
        "league",
        "metric",
        "direction",
        "min_effect",
        "probability_bucket",
        "condition",
        "support_status",
        "freshness_status",
        "valid_until",
        "reference_only",
    }
    assert projected["league"] == "eng.1"
    # raw lesson ⇒ 参考性
    assert projected["reference_only"] is True
    assert "last_validation" not in projected
    assert "actionability" not in projected
    # the projection itself passes the market-blind key deny-list
    assert_market_blind(projected)


def test_projection_supported_lesson_is_not_reference_only() -> None:
    projected = project_lesson_market_blind(
        {
            "lesson_id": "L002",
            "statement": "model overconfident on draws",
            "lesson_type": "model_calibration",
            "support_status": "supported",
            "freshness_status": "fresh",
            "valid_until": "2027-01-01T00:00:00+00:00",
            "hypothesis": {
                "population": {"league": None},
                "metric": "calibration_error",
                "direction": "less",
                "min_effect": 0.03,
            },
        }
    )
    assert projected is not None
    assert projected["reference_only"] is False
    assert projected["support_status"] == "supported"


def test_projection_excludes_refuted_and_price_statements() -> None:
    assert (
        project_lesson_market_blind(
            {
                "lesson_id": "L003",
                "statement": "refuted lesson",
                "lesson_type": "rate_comparison",
                "support_status": "refuted",
                "hypothesis": {"population": {}, "metric": "draw_rate"},
            }
        )
        is None
    )
    assert (
        project_lesson_market_blind(
            {
                "lesson_id": "L004",
                "statement": "model trails when the spread widens",
                "lesson_type": "rate_comparison",
                "support_status": "supported",
                "hypothesis": {"population": {}, "metric": "draw_rate"},
            }
        )
        is None
    )
    assert statement_is_market_blind("draw rate above peers") is True
    assert statement_is_market_blind("enter at odds 2.5") is False
    assert statement_is_market_blind("q_mid implies a draw") is False


def test_statement_market_blind_bare_english_price_words() -> None:
    """#253 PR review P1: bare price/quote/mid must fail closed.

    The deny-list keys existed but the regex only matched composed
    forms (``market price``); the bare words slipped through.
    """
    # every bare English price word, one assertion per word
    assert statement_is_market_blind("home win price around 0.60") is False
    assert statement_is_market_blind("prices drift late") is False
    assert statement_is_market_blind("the quote moved after news") is False
    assert statement_is_market_blind("the quotes favour the home side") is False
    assert statement_is_market_blind("the mid was 0.55") is False
    assert statement_is_market_blind("model trails when the mids widen") is False
    # composed forms still caught
    assert statement_is_market_blind("market price is stale") is False
    assert statement_is_market_blind("market quote widens") is False


def test_statement_market_blind_word_boundaries_no_overreach() -> None:
    """Bare-mid \b must NOT swallow midfield/middle/midweek."""
    assert statement_is_market_blind("middle of the table teams draw more") is True
    assert statement_is_market_blind("midfield pressing lifts draw rate") is True
    assert statement_is_market_blind("midweek fixtures rotate squads") is True
    assert statement_is_market_blind("draw rate above peers") is True


def test_statement_market_blind_chinese_price_words() -> None:
    """#253 PR review P1: 中文价格词一律拦（\b 对 CJK 无效）."""
    assert statement_is_market_blind("赔率2.5") is False
    assert statement_is_market_blind("盘口偏主队") is False
    assert statement_is_market_blind("价格接近公允") is False
    assert statement_is_market_blind("水位下降后模型偏离") is False
    assert statement_is_market_blind("均价约0.6") is False
    assert statement_is_market_blind("水价偏高时平局更多") is False
    # 中文非价格表述仍放行
    assert statement_is_market_blind("主场平局率高于同侪") is True


def test_statement_market_blind_r2_residual_vocabulary() -> None:
    """#268 R2 复审：market-blind 词表长尾残留绕过收紧.

    只扩词表：新增中文 市价/报价/欧赔/亚盘/盤口 与带空格变体
    （水 位/赔 率/价 格），English 扩展 priced/pricing/quoting/
    quoted 及 bids（对齐 asks）。
    全半角分隔符变体（水-位/价_格）留长尾，不在本修复范围。
    """
    # CJK additions, one assertion per word
    assert statement_is_market_blind("市价0.6") is False
    assert statement_is_market_blind("报价偏高") is False
    assert statement_is_market_blind("欧赔1.85") is False
    assert statement_is_market_blind("亚盘升盘") is False
    assert statement_is_market_blind("盤口偏主") is False
    # spaced CJK variants (原无空格形式保持兼容)
    assert statement_is_market_blind("水 位偏高") is False
    assert statement_is_market_blind("赔 率回落") is False
    assert statement_is_market_blind("价 格接近公允") is False
    # English inflection extensions
    assert statement_is_market_blind("priced at 0.55") is False
    assert statement_is_market_blind("pricing model trails") is False
    assert statement_is_market_blind("quoting the market") is False
    assert statement_is_market_blind("quoted 0.55") is False
    assert statement_is_market_blind("bids narrow") is False
    # no overreach: benign CJK/English statements still pass
    assert statement_is_market_blind("评价很高") is True
    assert statement_is_market_blind("无价之宝") is True
    assert statement_is_market_blind("middle of the table") is True
    assert statement_is_market_blind("midfield pressing") is True


def test_retrieve_filters_by_league_and_orders_supported_first(
    tmp_path: Path,
) -> None:
    root = _registry(
        tmp_path,
        _lesson("L-a", league="eng.1"),
        _lesson("L-b", league="esp.1"),  # other league → excluded
        _lesson("L-c", league=None),  # league-agnostic → included
    )
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    ids = [item["lesson_id"] for item in wiring["lessons"]]
    assert ids == ["L-a", "L-c"]
    assert wiring["excluded"]["league"] == 1


def test_retrieve_missing_registry_fails_open(tmp_path: Path) -> None:
    wiring = retrieve_lesson_context(
        tmp_path / "nope", league="eng.1", now=NOW
    )
    assert wiring["status"] == "unavailable"
    assert wiring["lessons"] == []


def test_retrieve_tampered_registry_returns_registry_error(
    tmp_path: Path,
) -> None:
    """Tampered event log → status=unavailable + registry_error reason.

    Never raises out of retrieve (fail-open: the delegation proceeds
    without the lesson block).
    """
    root = _registry(tmp_path, _lesson("L-tamper", league="eng.1"))
    events = root / "lesson-events.jsonl"
    events.write_text(
        events.read_text(encoding="utf-8") + "{not json\n",
        encoding="utf-8",
    )
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["lessons"] == []
    assert str(wiring["reason"]).startswith("registry_error:")


def test_retrieve_league_match_is_case_insensitive(tmp_path: Path) -> None:
    root = _registry(tmp_path, _lesson("L-case", league="ENG.1"))
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    assert [item["lesson_id"] for item in wiring["lessons"]] == ["L-case"]
    assert wiring["excluded"]["league"] == 0


def test_retrieve_empty_registry_yields_no_injectable_lessons(
    tmp_path: Path,
) -> None:
    """Events file exists but has zero events → no_injectable_lessons."""
    root = tmp_path / "lesson-registry"
    root.mkdir()
    (root / "lesson-events.jsonl").write_text("", encoding="utf-8")
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["reason"] == "no_injectable_lessons"
    assert wiring["lessons"] == []


def test_retrieve_counts_refuted_lessons_in_excluded(tmp_path: Path) -> None:
    """refuted lessons are counted in excluded['refuted'], not injected."""
    root = _registry(
        tmp_path,
        _lesson("L-good", league="eng.1"),
        _lesson("L-bad", league="eng.1", min_effect=0.05),
    )
    from trader.lessons.registry import LessonRegistry

    registry = LessonRegistry(root)
    registry.append_event(
        "lesson_refuted",
        lesson_id="L-bad",
        payload={"validation_id": "v-refute"},
        at=NOW,
    )
    registry.rebuild_projection(now=NOW)
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    assert [item["lesson_id"] for item in wiring["lessons"]] == ["L-good"]
    assert wiring["excluded"]["refuted"] == 1


# ── injection: envelope wiring stays market-blind ────────────────────────


def test_envelope_carries_lesson_context_and_stays_market_blind(
    tmp_path: Path,
) -> None:
    root = _registry(tmp_path, _lesson("L-a", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        lesson_context=wiring,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["lesson_context_status"] == "ok"
    assert envelope["lesson_context_note"] == LESSON_CONTEXT_NOTE
    assert envelope["lesson_context"]["lessons"][0]["lesson_id"] == "L-a"
    assert envelope["lesson_context"]["lessons"][0]["reference_only"] is True
    # hard guard: the FULL envelope (lessons included) passes the
    # market-blind deny-list scan
    assert_market_blind(envelope)


def test_envelope_without_lesson_wiring_is_unchanged(tmp_path: Path) -> None:
    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert "lesson_context" not in envelope
    assert "lesson_context_status" not in envelope


def test_envelope_rejects_lesson_leak_fail_closed(tmp_path: Path) -> None:
    # a wiring payload carrying a forbidden market key must fail the
    # envelope build (defense in depth behind attach_lesson_context)
    with pytest.raises(MarketBlindnessViolation):
        build_t24_envelope_v2(
            run_id="run-1",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            time_budget_seconds=300,
            lesson_context={
                "status": "ok",
                "lessons": [{"lesson_id": "L-x", "q_mid": "0.5"}],
            },
        )


# ── hindsight: settled ledger → lesson events ────────────────────────────


def test_hindsight_emits_model_calibration_lesson(tmp_path: Path) -> None:
    # 40 settled samples, 32 hits, mean own-forecast p=0.55 ⇒
    # calibration_error = +0.25 (underconfident, ≥ 0.03 floor)
    store = _settled_ledger(tmp_path, n=40, hits=32)
    registry_root = tmp_path / "lesson-registry"
    report = emit_v2_hindsight_lessons(registry_root, store.path, as_of=NOW)
    assert len(report["created"]) == 1
    lesson_id = report["created"][0]

    registry = LessonRegistry(registry_root)
    entries = registry.lesson_entries(now=NOW)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["lesson_id"] == lesson_id
    assert entry["lesson_type"] == "model_calibration"
    assert entry["origin"] == "v2-hindsight-shadow"
    # raw hypothesis until the #215 validators run — the retrospective
    # never self-certifies support
    assert entry["support_status"] == "raw"
    assert entry["hypothesis"]["direction"] == "greater"
    # market-blind hygiene: the frozen statement carries NO market
    # vocabulary (it cites only the model's own numbers)
    from trader.lessons.injection import statement_is_market_blind

    assert statement_is_market_blind(entry["statement"]) is True


def test_hindsight_is_idempotent(tmp_path: Path) -> None:
    store = _settled_ledger(tmp_path, n=40, hits=32)
    registry_root = tmp_path / "lesson-registry"
    first = emit_v2_hindsight_lessons(registry_root, store.path, as_of=NOW)
    assert first["created"]
    second = emit_v2_hindsight_lessons(registry_root, store.path, as_of=NOW)
    assert second["created"] == []
    assert second["skipped"] == first["created"]
    # exactly one lesson_created event in the SSOT log
    lines = (registry_root / "lesson-events.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    created = [
        json.loads(line)
        for line in lines
        if json.loads(line)["event_type"] == "lesson_created"
    ]
    assert len(created) == 1


def test_hindsight_suppressed_below_n_or_effect(tmp_path: Path) -> None:
    # below n_min
    store_small = _settled_ledger(tmp_path / "a", n=HINDSIGHT_N_MIN - 1, hits=30)
    assert build_hindsight_lessons(store_small.path) == []
    # well calibrated (|error| < 0.03): 40 samples, mean p=0.55 ⇒
    # hit_rate must be within [0.52, 0.58]
    store_flat = _settled_ledger(tmp_path / "b", n=40, hits=22)
    assert build_hindsight_lessons(store_flat.path) == []


def test_settle_v2_market_triggers_hindsight_fail_open(
    tmp_path: Path,
) -> None:
    store = _settled_ledger(
        tmp_path / "c", n=HINDSIGHT_N_MIN, hits=HINDSIGHT_N_MIN
    )
    # one more unsettled market to settle through the hook path
    ts = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)
    store.record_forecast(
        market_id="m-999",
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=1,
        lineage_key="run-1:m-999",
        p_raw=_PROBS,
        p_calibrated=_PROBS,
        calibration_version="identity-v0",
        provenance={"strategy": "football_1x2_bounded_loss"},
        q_mid=_PROBS,
        best_bid=_PROBS,
        best_ask=_PROBS,
        spread=_PROBS,
        selected_outcome="home",
    )
    registry_root = tmp_path / "lesson-registry-hk"
    settled = settle_v2_market(
        store,
        market_id="m-999",
        winning_outcome="home",
        lesson_registry_root=registry_root,
    )
    assert settled["forecast"]
    events_file = registry_root / "lesson-events.jsonl"
    assert events_file.exists()
    created = [
        json.loads(line)
        for line in events_file.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["event_type"] == "lesson_created"
    ]
    assert len(created) == 1


def test_settle_v2_market_hindsight_failure_never_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _settled_ledger(
        tmp_path / "d", n=HINDSIGHT_N_MIN, hits=HINDSIGHT_N_MIN
    )
    ts = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)
    store.record_forecast(
        market_id="m-998",
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=1,
        lineage_key="run-1:m-998",
        p_raw=_PROBS,
        p_calibrated=_PROBS,
        calibration_version="identity-v0",
        provenance={"strategy": "football_1x2_bounded_loss"},
        q_mid=_PROBS,
        best_bid=_PROBS,
        best_ask=_PROBS,
        spread=_PROBS,
        selected_outcome="home",
    )
    # a broken registry root (tampered log) must NOT raise out of
    # settlement — the hook is fail-open by contract
    bad_root = tmp_path / "bad-registry"
    bad_root.mkdir()
    (bad_root / "lesson-events.jsonl").write_text(
        "not-json\n", encoding="utf-8"
    )
    settled = settle_v2_market(
        store,
        market_id="m-998",
        winning_outcome="home",
        lesson_registry_root=bad_root,
    )
    assert settled["forecast"]  # settlement succeeded regardless
