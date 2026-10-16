"""#302 PR-D3: domain_insight lesson 注入 V2 T-24 研究 prompt.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test (``trader/lessons/injection.py`` + Regime C 检查单):

1. 投影白名单边界：domain_insight 只投影 DOMAIN_INSIGHT_LESSON_FIELDS，
   team_profile / participants / confidence_basis / evidence_chain
   （含 market_id）一律不泄出；n_market 只以链长计数出现。
2. market-blind 独立复验：注入层再拦一道价格词（defense in depth，
   即便 PR-D2 契约层已 fail-closed），违规整条拒绝。
3. 检索匹配：league 走 #271 canonical 映射（alias → code）；
   scene 可判定则精确匹配，判不了（None）只按 league；raw /
   inconclusive 默认不注入（excluded["domain_support"]）。
4. flag OFF 零注入零 provenance 变化：wiring=None 时 envelope 字节
   不变、provenance 形状与 #270 Phase A 完全一致（无 lesson_refs）。
5. cap 纪律：与统计类同块注入、同一 cap，超限按 support 强度排序
   截断（reference_only=False 先于 True，同强度按 lesson_id 排序）。
6. provenance：注入发生时记录每条 lesson 的 id/type/support
   （metadata ONLY，无 statement、无价格/概率材料）。
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from trader.lessons.injection import (
    DOMAIN_INSIGHT_LESSON_FIELDS,
    INJECTABLE_SUPPORT_STATUSES,
    LESSON_CONTEXT_NOTE,
    attach_lesson_context,
    lesson_ledger_provenance,
    project_lesson_market_blind,
    retrieve_lesson_context,
    statement_is_market_blind,
)
from trader.lessons.registry import LessonRegistry
from trader.lessons.spec import (
    Comparator,
    Discovery,
    DomainInsightHypothesis,
    DomainInsightLesson,
    DomainInsightValidation,
    DomainJudgement,
    DomainScenario,
    EvidenceChainItem,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)
from trader.market_blind import assert_market_blind, build_t24_envelope_v2

NOW = "2026-09-22T00:00:00+00:00"


# ── fixtures ──────────────────────────────────────────────────────────────


def _domain_lesson(
    lesson_id: str,
    *,
    league: str = "ger.1",
    scene: str = "rotation_heavy_week",
    direction: str = "draw_risk_underestimated",
    statement: str = (
        "德甲轮换周：大轮换方 vs 连胜不变阵方，赛前看似均势实则"
        "方差收窄，平局出现频率系统性偏高"
    ),
    evidence_count: int = 2,
) -> DomainInsightLesson:
    return DomainInsightLesson(
        lesson_id=lesson_id,
        hypothesis=DomainInsightHypothesis(
            scenario=DomainScenario(
                league=league,
                scene=scene,
            ),
            judgement=DomainJudgement(
                direction=direction,
                statement=statement,
                confidence_basis="fine_margins",
            ),
            evidence_chain=tuple(
                EvidenceChainItem(
                    market_id=f"398932{i}",
                    pre_match_claim_ref=f"sha256:pre:{i}",
                    post_match_claim_ref=f"sha256:post:{i}",
                    source_reliability="official_match_report",
                )
                for i in range(evidence_count)
            ),
            validation=DomainInsightValidation(method="scenario_cohort"),
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _stat_lesson(
    lesson_id: str,
    *,
    league: str | None = None,
    statement: str = "draw rate above peers",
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
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _registry(
    tmp_path: Path,
    lessons: list[tuple[str, Lesson | DomainInsightLesson, bool]],
) -> Path:
    """Build a registry; ``supported=True`` stamps SUPPORTED events.

    The validation events are appended directly (mirror of the #215
    event shapes) so the projection carries support_status=supported
    plus last_supporting_validation for valid_until/validated_at.
    """
    root = tmp_path / "lesson-registry"
    registry = LessonRegistry(root)
    for lesson_id, lesson, supported in lessons:
        if isinstance(lesson, DomainInsightLesson):
            registry.create_domain_insight_lesson(lesson)
        else:
            registry.create_lesson(lesson)
        if supported:
            registry.append_event(
                "validation_completed",
                lesson_id=lesson_id,
                payload={
                    "validation_id": f"v-{lesson_id}",
                    "validation_hash": "sha256:x",
                    "gate": "SUPPORTED",
                    "batch_id": None,
                    "q_value": None,
                    "completed_at": NOW,
                },
                at=NOW,
            )
            registry.append_event(
                "lesson_supported",
                lesson_id=lesson_id,
                payload={"validation_id": f"v-{lesson_id}"},
                at=NOW,
            )
    return root


def _domain_entry(**overrides: object) -> dict[str, object]:
    """Raw projection-shaped domain entry (unit-level, no registry)."""
    entry: dict[str, object] = json.loads(
        _domain_lesson("DI-unit-001").model_dump_json()
    )
    # 注入层不过契约校验（那是 registry ingest 的职责）——单测里
    # 直接塞入敏感字段，验证投影白名单不泄出。
    entry["hypothesis"]["scenario"]["team_profile"] = (  # type: ignore[index]
        "unchanged_xi_on_win_streak"
    )
    entry["hypothesis"]["scenario"]["participants"] = [  # type: ignore[index]
        "Köln",
        "Werder Bremen",
    ]
    entry["support_status"] = "supported"
    entry["freshness_status"] = "fresh"
    entry["valid_until"] = "2027-03-01T00:00:00+00:00"
    entry["last_supporting_validation"] = {
        "validation_id": "v-1",
        "gate": "SUPPORTED",
        "completed_at": NOW,
    }
    entry.update(overrides)
    return entry


def _candidate() -> SimpleNamespace:
    return SimpleNamespace(
        candidate_key="ger-1-fca-b04",
        competition="Bundesliga",
        home_team="FC Augsburg",
        away_team="Borussia Mönchengladbach",
        kickoff_utc=datetime(2026, 9, 26, 13, 30, tzinfo=UTC),
        question="Augsburg vs Gladbach: who wins?",
        market_id="m-001",
        rules="90 minute result",
    )


# ── 1. projection whitelist boundary ─────────────────────────────────────


def test_projection_domain_whitelist_boundary() -> None:
    projected = project_lesson_market_blind(_domain_entry())
    assert projected is not None
    assert set(projected) == set(DOMAIN_INSIGHT_LESSON_FIELDS) | {"reference_only"}
    assert projected["league"] == "ger.1"
    assert projected["scene"] == "rotation_heavy_week"
    assert projected["direction"] == "draw_risk_underestimated"
    assert projected["n_market"] == 2
    assert projected["validated_at"] == NOW
    assert projected["support_status"] == "supported"
    # 只有 SUPPORTED 可注入——reference_only 恒为 False
    assert projected["reference_only"] is False
    # 敏感字段绝不泄出：team_profile / participants / market_id /
    # confidence_basis / evidence_chain / discovery / origin
    blob = json.dumps(projected)
    for leaked in (
        "team_profile",
        "participants",
        "market_id",
        "3989320",
        "confidence_basis",
        "fine_margins",
        "evidence_chain",
        "discovery",
        "origin",
        "source_reliability",
        "hypothesis_fingerprint",
    ):
        assert leaked not in blob, leaked
    # projection itself passes the market-blind key deny-list
    assert_market_blind(projected)


def test_projection_domain_statement_reverified_market_blind() -> None:
    """注入层独立复验（defense in depth）：价格词 → 整条拒绝。"""
    for bad in (
        "盘口偏主队时平局更多",
        "spread widens on rotation weeks",
        "priced at 0.55 the draw is cheap",
    ):
        assert statement_is_market_blind(bad) is False
        assert (
            project_lesson_market_blind(
                _domain_entry(
                    hypothesis=json.loads(
                        _domain_lesson("DI-unit-bad", statement=bad).model_dump_json()
                    )["hypothesis"]
                )
            )
            is None
        )


def test_projection_domain_only_supported_injectable() -> None:
    for support in ("raw", "inconclusive", "refuted"):
        assert (
            project_lesson_market_blind(_domain_entry(support_status=support)) is None
        ), support
    # supported 必须在注入白名单词表内（本就如此——回归锚点）
    assert "supported" in INJECTABLE_SUPPORT_STATUSES


def test_projection_domain_empty_statement_rejected() -> None:
    assert (
        project_lesson_market_blind(
            _domain_entry(hypothesis={"scenario": {"league": "ger.1"}})
        )
        is None
    )


# ── 2. retrieval: league mapping / scene / support gate ─────────────────


def test_retrieve_domain_matches_via_league_alias_mapping(tmp_path: Path) -> None:
    root = _registry(tmp_path, [("DI-001", _domain_lesson("DI-001"), True)])
    # "Bundesliga" (Polymarket human-readable) → ger.1 (#271)
    wiring = retrieve_lesson_context(root, league="Bundesliga", now=NOW)
    assert wiring["status"] == "ok"
    assert wiring["league_canonical"] == "ger.1"
    assert [item["lesson_id"] for item in wiring["lessons"]] == ["DI-001"]
    # 不匹配的 league → 干净跳过，不注入
    wiring_off = retrieve_lesson_context(root, league="Premier League", now=NOW)
    assert wiring_off["status"] == "unavailable"
    assert wiring_off["excluded"]["league"] == 1


def test_retrieve_domain_scene_match_and_league_only_fallback(
    tmp_path: Path,
) -> None:
    root = _registry(
        tmp_path,
        [
            ("DI-rot", _domain_lesson("DI-rot", scene="rotation_heavy_week"), True),
            ("DI-derby", _domain_lesson("DI-derby", scene="derby"), True),
        ],
    )
    # scene 可判定 → 精确匹配
    wiring = retrieve_lesson_context(root, league="ger.1", scene="derby", now=NOW)
    assert [i["lesson_id"] for i in wiring["lessons"]] == ["DI-derby"]
    assert wiring["excluded"]["scene"] == 1
    # scene 判不了 → 只按 league（设计裁定：不臆造 scene）
    wiring_lg = retrieve_lesson_context(root, league="ger.1", now=NOW)
    assert sorted(i["lesson_id"] for i in wiring_lg["lessons"]) == [
        "DI-derby",
        "DI-rot",
    ]


def test_retrieve_domain_unsupported_not_injected(tmp_path: Path) -> None:
    root = _registry(
        tmp_path,
        [
            ("DI-raw", _domain_lesson("DI-raw"), False),
            ("DI-ok", _domain_lesson("DI-ok", scene="derby"), True),
        ],
    )
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW)
    assert [i["lesson_id"] for i in wiring["lessons"]] == ["DI-ok"]
    assert wiring["excluded"]["domain_support"] == 1


def test_retrieve_mixed_statistical_and_domain_same_block(
    tmp_path: Path,
) -> None:
    """统计类与 domain lesson 同一注入块、同一 honesty note。"""
    root = _registry(
        tmp_path,
        [
            ("L-stat-raw", _stat_lesson("L-stat-raw", league="ger.1"), False),
            ("DI-001", _domain_lesson("DI-001"), True),
        ],
    )
    wiring = retrieve_lesson_context(root, league="Bundesliga", now=NOW)
    assert wiring["status"] == "ok"
    by_id = {i["lesson_id"]: i for i in wiring["lessons"]}
    assert set(by_id) == {"L-stat-raw", "DI-001"}
    # 统计类 raw → 参考性；domain supported → 非 reference_only
    assert by_id["L-stat-raw"]["reference_only"] is True
    assert by_id["DI-001"]["reference_only"] is False
    # envelope 级：同块注入 + 同一 honesty note + 整体仍 market-blind
    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        lesson_context=wiring,
    )
    envelope = json.loads(msg_path.read_text(encoding="utf-8").split("\n", 1)[1])
    assert envelope["lesson_context_status"] == "ok"
    assert envelope["lesson_context_note"] == LESSON_CONTEXT_NOTE
    assert_market_blind(envelope)


def test_retrieve_shared_cap_support_ordering(tmp_path: Path) -> None:
    """超限按 support 强度排序截断（shared cap 纪律）。"""
    lessons = [
        ("L-raw", _stat_lesson("L-raw", league="ger.1"), False),
        ("DI-003", _domain_lesson("DI-003", scene="derby"), True),
        ("DI-001", _domain_lesson("DI-001"), True),
        ("DI-002", _domain_lesson("DI-002", scene="manager_change"), True),
        ("DI-005", _domain_lesson("DI-005", scene="relegation_pressure"), True),
        ("DI-004", _domain_lesson("DI-004", scene="squad_injury_crisis"), True),
    ]
    root = _registry(tmp_path, lessons)
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW, max_lessons=4)
    ids = [i["lesson_id"] for i in wiring["lessons"]]
    # supported（reference_only=False）先于 raw，同强度按 lesson_id；
    # cap=4 截掉 DI-005 与 L-raw
    assert ids == ["DI-001", "DI-002", "DI-003", "DI-004"]


# ── 3. flag OFF: zero injection, zero provenance change ──────────────────


def test_flag_off_zero_injection_zero_provenance_change() -> None:
    # wiring=None（flag OFF）→ envelope 字节不变
    envelope: dict[str, object] = {"question": "who wins?"}
    attach_lesson_context(envelope, None)
    assert envelope == {"question": "who wins?"}
    # provenance 形状与 #270 Phase A 完全一致——无 lesson_refs
    provenance = lesson_ledger_provenance(
        None, competition="EPL", provider_present=False
    )
    assert set(provenance) == {
        "lesson_context_status",
        "lesson_context_reason",
        "lesson_injected_count",
        "lesson_league_canonical",
        "lesson_excluded",
    }
    assert provenance["lesson_context_status"] == "unavailable"
    assert provenance["lesson_context_reason"] == "wiring_off"
    assert provenance["lesson_injected_count"] == 0
    assert provenance["lesson_excluded"] == {}


# ── 4. provenance: per-lesson id/type/support refs ───────────────────────


def test_provenance_records_lesson_refs_metadata_only() -> None:
    # direct wiring dict (mirror of retrieve output shape)
    wiring = {
        "status": "ok",
        "league_query": "Bundesliga",
        "league_canonical": "ger.1",
        "lessons": [
            {
                "lesson_id": "DI-001",
                "lesson_type": "domain_insight",
                "support_status": "supported",
            },
            {
                "lesson_id": "L-raw",
                "lesson_type": "rate_comparison",
                "support_status": "raw",
            },
        ],
        "excluded": {"league": 1},
        "built_at": NOW,
    }
    provenance = lesson_ledger_provenance(
        wiring, competition="Bundesliga", provider_present=True
    )
    assert provenance["lesson_refs"] == [
        {
            "lesson_id": "DI-001",
            "lesson_type": "domain_insight",
            "support_status": "supported",
            # #420 V1L: 内容指纹（metadata 哈希，非 statement 本身）
            "statement_sha256": (
                "sha256:"
                + hashlib.sha256(b"").hexdigest()
            ),
        },
        {
            "lesson_id": "L-raw",
            "lesson_type": "rate_comparison",
            "support_status": "raw",
            "statement_sha256": (
                "sha256:"
                + hashlib.sha256(b"").hexdigest()
            ),
        },
    ]
    # metadata ONLY：无 statement、无价格/概率材料
    blob = json.dumps(provenance)
    assert statement_is_market_blind(blob)
    # status != ok 时不带 refs（unavailable 保持原形状）
    wiring_bad = dict(wiring, status="unavailable", reason="no_injectable_lessons")
    prov_bad = lesson_ledger_provenance(
        wiring_bad, competition="Bundesliga", provider_present=True
    )
    assert "lesson_refs" not in prov_bad


# ── 5. regime C checklist extension (unit-level) ────────────────────────


def test_checklist_domain_check_pass_and_pending() -> None:
    from scripts.check_regime_c_readiness import (
        check_domain_injectable,
    )

    ok = check_domain_injectable([_domain_entry()])
    assert ok["status"] == "PASS"
    assert ok["details"]["supported_injectable"] == 1
    # 词表覆盖作为观察项存在（不作门槛）
    assert ok["details"]["scene_wordlist_coverage"] == {"hits": 1, "total": 1}
    assert ok["details"]["direction_wordlist_coverage"] == {
        "hits": 1,
        "total": 1,
    }
    # 0 条 SUPPORTED domain → PENDING（不是 FAIL）
    empty = check_domain_injectable([])
    assert empty["status"] == "PENDING"
    raw_only = check_domain_injectable([_domain_entry(support_status="raw")])
    assert raw_only["status"] == "PENDING"
    assert raw_only["details"]["supported_injectable"] == 0
    # registry 不可读 → PENDING skipped
    none = check_domain_injectable(None)
    assert none["status"] == "PENDING"
    assert none["details"]["reason"] == "skipped_registry_unloadable"


# ── 6. #308 独立 review 对抗性回归（P1/P2/P3） ───────────────────────────


def test_review_308_p1_zh_price_semantic_variants_blocked() -> None:
    """P1-1: review 实测绕过的中文价格语义变体——现在必须整条拒绝。

    「市场低估了X」与「平局被低估」(#302 PR-D2 P1-1 定案口径)
    携带完全相同的决策时市场语义；修复前词表只拦 contiguous
    ``被低估``，双层（契约+注入）同漏——词表是共享承重墙，
    这里逐条锚定 review 原始绕过语句。
    """
    from trader.lessons.validators import domain_insight_contract_violation

    for bad in (
        "市场低估了轮换影响",
        "市场明显低估了主队",
        "轮换的影响被市场低估",
        # 族内近邻变体（同语义结构）
        "市场普遍高估了连胜方的稳定性",
        "换门效应被市场长期低估",
    ):
        # 词表层
        assert statement_is_market_blind(bad) is False, bad
        # 契约层（ingest fail-closed）
        assert (
            domain_insight_contract_violation(_domain_lesson("DI-p1", statement=bad))
            == "invalid_spec:price_vocabulary_in_statement"
        ), bad
        # 注入层复验（defense in depth）
        assert (
            project_lesson_market_blind(
                _domain_entry(
                    hypothesis=json.loads(
                        _domain_lesson("DI-p1", statement=bad).model_dump_json()
                    )["hypothesis"]
                )
            )
            is None
        ), bad


def test_review_308_p1_legit_domain_baselines_still_pass() -> None:
    """词表修补不得误伤合法域内表述（PR-D2 改写基线 + 纯足球叙述）。"""
    from trader.lessons.validators import domain_insight_contract_violation

    for good in (
        "平局出现频率系统性偏高",
        "主队实力被看低一线",
        "德甲轮换周方差收窄，平局出现频率系统性偏高",
    ):
        assert statement_is_market_blind(good) is True, good
        assert (
            domain_insight_contract_violation(_domain_lesson("DI-ok", statement=good))
            is None
        ), good


def test_review_308_p2_space_and_fullwidth_variants_blocked() -> None:
    """P2-1: 空格/全角变体绕过——NFKC 归一化 + ``盘\\s*口`` 补齐。"""
    from trader.lessons.validators import domain_insight_contract_violation

    for bad in (
        "盘 口偏高",  # 盘口 原无 \s* 变体（同文件自相不一致）
        "盤 口偏主",
        "ＯＤＤＳ ｌｏｗ",  # 全角——(?i) 不覆盖全角字形
        "ｐｒｉｃｅｄ ａｔ ０．５５",  # 全角 + 全角句点数字
    ):
        assert statement_is_market_blind(bad) is False, bad
        assert (
            domain_insight_contract_violation(_domain_lesson("DI-p2", statement=bad))
            == "invalid_spec:price_vocabulary_in_statement"
        ), bad
        assert (
            project_lesson_market_blind(
                _domain_entry(
                    hypothesis=json.loads(
                        _domain_lesson("DI-p2", statement=bad).model_dump_json()
                    )["hypothesis"]
                )
            )
            is None
        ), bad


def test_review_308_p3_1_malformed_counter_separate_from_market_content(
    tmp_path: Path, monkeypatch
) -> None:
    """P3-1: scenario.league 缺失的结构畸形条目计入独立 ``malformed``
    计数器，不再混同真正的 statement 市场内容违规（审计口径）。"""
    root = _registry(
        tmp_path,
        [("DI-ok", _domain_lesson("DI-ok"), True)],
    )
    # 畸形 domain 条目（scenario.league=None）无法经由正常 ingest 落进
    # registry（契约禁止）；测试在 retrieve 入口边界注入投影形状的
    # 畸形条目（篡改日志的投影后果），验证计数器口径。
    malformed = json.loads(_domain_lesson("DI-malformed").model_dump_json())
    malformed["hypothesis"]["scenario"]["league"] = None
    malformed["support_status"] = "supported"

    original = LessonRegistry.lesson_entries

    def _patched(self, *, now=None):
        return original(self, now=now) + [malformed]

    monkeypatch.setattr(LessonRegistry, "lesson_entries", _patched)

    wiring = retrieve_lesson_context(root, league="Bundesliga", now=NOW)
    assert wiring["status"] == "ok"
    assert [i["lesson_id"] for i in wiring["lessons"]] == ["DI-ok"]
    # 畸形计数独立；market_content 保持 0（没有真实价格语句违规）
    assert wiring["excluded"]["malformed"] == 1
    assert wiring["excluded"]["market_content"] == 0


def test_review_308_p3_3_coverage_pool_excludes_superseded_and_unsupported(
    tmp_path: Path,
) -> None:
    """P3-3: 词表覆盖率口径只在可注入候选池（非 superseded 且
    SUPPORTED）上统计，分母不再混入 superseded / 非 SUPPORTED 条目。"""
    from scripts.check_regime_c_readiness import check_domain_injectable

    good = _domain_entry()
    superseded = _domain_entry(
        lesson_id="DI-sup",
    )
    superseded["superseded_by"] = "DI-tail"
    raw = _domain_entry(support_status="raw")

    result = check_domain_injectable([good, superseded, raw])
    assert result["status"] == "PASS"
    assert result["details"]["domain_entries"] == 3
    assert result["details"]["supported_injectable"] == 1
    # 口径修正：覆盖率分母是候选池（1），不是全量 domain entries（3）
    assert result["details"]["scene_wordlist_coverage"] == {"hits": 1, "total": 1}
    assert result["details"]["direction_wordlist_coverage"] == {
        "hits": 1,
        "total": 1,
    }
