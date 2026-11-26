"""#551 PR-3: SUPPORTED domain-lesson injection into the V1/V1S
T-24 research prompts (#253 pipeline rewiring).

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test:

1. **OFF 态逐字节不变**: with ``lesson_context=None`` (the flag-OFF
   default) the V1 T-24 envelope (``build_t24_envelope``) is
   byte-identical to the pre-PR-3 shape — no ``lesson_context*``
   keys, nothing else moved.
2. **ON 态注入内容**: with wiring present the V1 envelope carries
   the market-blind lesson block: statement,
   ``statement_sha256`` (content fingerprint — the SAME hash the
   ledger-side lesson_refs stamp carries, #420 anti-drift),
   ``confidence`` (cohort evidence counts), support_status.
3. **market-blind 违规 lesson 被拒**: a statement carrying price
   vocabulary fails the content scrub → whole-lesson exclusion
   (``excluded["market_content"]``), never a partial redaction.
4. **league='all' 注入不误收窄**: a PR-2 multi-dimensional
   statistical domain lesson frozen with the ALL-LEAGUES placeholder
   ``league='all'`` injects for a REAL league candidate query
   (eng.1) — the placeholder matches every league, never the
   unmappable-competition clean skip. A genuine foreign league
   still cleanly skips.
5. **audit/dry-run 零 LLM**: ``dry_run_injection_audit`` assembles
   the full wiring + provenance + envelope-attach proof WITHOUT
   any LLM call, registry write, or file write; an empty/missing
   registry degrades to ``status="unavailable"`` exactly like the
   live path.
6. **审计口径统一**: the draw_underestimation slice records BOTH
   calibers explicitly — statistical ``n`` (report caliber) and
   ``evidence_n`` (evidence-chain caliber, len(member_markets)) —
   in every audit row (significant and not-significant alike).
7. **V1S blind control**: the V1S shadow phase without a lesson
   factory (the default) produces delegations whose ledger
   provenance is the lesson_off control shape — the dual-arm
   contrast's control side.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.k3_dispatch import build_t24_envelope
from trader.lessons.injection import (
    LESSON_CONTEXT_NOTE,
    attach_lesson_context,
    dry_run_injection_audit,
    lesson_ledger_provenance,
    retrieve_lesson_context,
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
    domain_insight_fingerprint,
    hypothesis_fingerprint,
)
from trader.market_blind import assert_market_blind

NOW = "2026-09-22T00:00:00+00:00"


# ── fixtures (mirror tests/lessons/test_injection.py) ─────────────────────


def _domain_lesson(
    lesson_id: str,
    *,
    league: str | None = "ger.1",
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


def _validation_artifact(
    lesson_id: str,
    lesson: Lesson | DomainInsightLesson,
    *,
    stats: dict,
) -> dict:
    """R1-P1: build the validation artifact EXACTLY like the
    production write entry (registry.record_validation consumers) —
    domain_distiller / slice_significance / service all construct
    this shape before handing it to record_validation. The registry
    itself now persists ``stats`` into the event payload (PR-3 R1),
    so fixtures through record_validation prove the REAL chain:
    writer → event → projection → injection read.
    """
    fingerprint = (
        domain_insight_fingerprint(lesson)
        if isinstance(lesson, DomainInsightLesson)
        else hypothesis_fingerprint(lesson)
    )
    statement = (
        lesson.hypothesis.judgement.statement
        if isinstance(lesson, DomainInsightLesson)
        else lesson.statement
    )
    return {
        "validation_id": "V001",
        "lesson_id": lesson_id,
        "lesson_type": (
            "domain_insight"
            if isinstance(lesson, DomainInsightLesson)
            else lesson.lesson_type.value
        ),
        "hypothesis_fingerprint": fingerprint,
        "statement": statement,
        "computed_at": NOW,
        "batch_id": "test-batch",
        "gate": "SUPPORTED",
        "gate_reasons": [],
        "stats": stats,
    }


def _registry(
    tmp_path: Path,
    lessons: list[tuple[str, Lesson | DomainInsightLesson, bool]],
    *,
    cohort_stats: dict | None = None,
) -> Path:
    """Seed a registry through the REAL production write path.

    R1-P1: SUPPORTED marks are recorded via
    ``registry.record_validation`` (the sole production write entry
    for validation events) — NOT hand-written ``append_event``
    fixtures. Two cohort shapes are exercised (R1-P1②):
    ``stats['cohort']`` (slice_significance writer) and
    ``stats['aux']['cohort']`` (domain_distiller writer); both must
    reach the injection-side confidence annotation.
    """
    root = tmp_path / "lesson-registry"
    registry = LessonRegistry(root)
    for lesson_id, lesson, supported in lessons:
        if isinstance(lesson, DomainInsightLesson):
            registry.create_domain_insight_lesson(lesson)
        else:
            registry.create_lesson(lesson)
        if supported:
            # default fixture shape: slice_significance writer style
            # (stats['cohort']); the domain_distiller writer shape
            # (stats['aux']['cohort']) is exercised via cohort_stats.
            registry.record_validation(
                _validation_artifact(
                    lesson_id, lesson, stats=cohort_stats
                    or {"cohort": {"n": 12, "hits": 9}}
                )
            )
    return root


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


# ── 1. flag OFF: V1 envelope byte-identical ───────────────────────────────


def test_v1_envelope_flag_off_is_byte_identical(tmp_path: Path) -> None:
    """OFF (wiring=None, the config default) → the v1.1.1 T-24
    envelope is EXACTLY the pre-PR-3 artifact: no lesson_context
    keys, byte-for-byte equal file content for the same inputs."""
    common = dict(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    _, msg_path_off = build_t24_envelope(**common, lesson_context=None)
    envelope = json.loads(
        msg_path_off.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert "lesson_context" not in envelope
    assert "lesson_context_status" not in envelope
    assert "lesson_context_note" not in envelope
    # deterministic render: same inputs → identical bytes (the
    # regression lock for the OFF state)
    _, msg_path_off2 = build_t24_envelope(**common, lesson_context=None)
    assert msg_path_off.read_bytes() == msg_path_off2.read_bytes()


# ── 2. flag ON: V1 envelope carries the lesson block ──────────────────────


def test_v1_envelope_flag_on_injects_lesson_block(tmp_path: Path) -> None:
    root = _registry(
        tmp_path, [("DI-001", _domain_lesson("DI-001"), True)]
    )
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW)
    assert wiring["status"] == "ok"
    lesson = wiring["lessons"][0]
    # injection contract: statement + fingerprint + confidence
    assert lesson["statement"]
    assert lesson["statement_sha256"] == (
        "sha256:"
        + hashlib.sha256(
            lesson["statement"].encode("utf-8")
        ).hexdigest()
    )
    assert lesson["confidence"] == {"cohort_n": 12, "cohort_hits": 9}
    assert lesson["support_status"] == "supported"
    assert lesson["reference_only"] is False

    _, msg_path = build_t24_envelope(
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
    injected = envelope["lesson_context"]["lessons"][0]
    assert injected["statement_sha256"] == lesson["statement_sha256"]
    assert injected["confidence"] == lesson["confidence"]
    # ledger-side provenance: same fingerprint + compact confidence
    provenance = lesson_ledger_provenance(
        wiring, competition="Bundesliga", provider_present=True
    )
    ref = provenance["lesson_refs"][0]
    assert ref["statement_sha256"] == lesson["statement_sha256"]
    assert ref["confidence"] == "cohort:12/9"


def test_confidence_reads_domain_distiller_aux_cohort_shape(
    tmp_path: Path,
) -> None:
    """R1-P1②: the domain_distiller writer shape
    (stats['aux']['cohort']) reaches the confidence annotation too
    — same REAL production write path (record_validation), only the
    stats shape differs from the slice_significance writer."""
    root = _registry(
        tmp_path,
        [("DI-aux", _domain_lesson("DI-aux"), True)],
        cohort_stats={"aux": {"cohort": {"n": 15, "hits": 7}}},
    )
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW)
    assert wiring["status"] == "ok"
    assert wiring["lessons"][0]["confidence"] == {
        "cohort_n": 15,
        "cohort_hits": 7,
    }
    # the ledger ref serializes the same counts
    provenance = lesson_ledger_provenance(
        wiring, competition="Bundesliga", provider_present=True
    )
    assert provenance["lesson_refs"][0]["confidence"] == "cohort:15/7"


def test_v1_envelope_lesson_block_is_market_blind(tmp_path: Path) -> None:
    root = _registry(
        tmp_path, [("DI-001", _domain_lesson("DI-001"), True)]
    )
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW)
    # the injected block itself passes the deny-list scan (the v1
    # envelope is not scanned whole — its OUTPUT schema legitimately
    # names market_consistency — the INPUT-side block is).
    probe: dict = {}
    attach_lesson_context(probe, wiring)
    assert_market_blind(probe)


# ── 3. market-blind violation → whole-lesson rejection ───────────────────


def _tamper_events(
    root: Path, mutator: Callable[[dict], None]
) -> None:
    """Rewrite the event log through the hash-chain discipline.

    A naive text edit breaks the #215 hash chain → the registry
    read fails as tampered. To exercise the INJECTION-layer read
    filters (the defense-in-depth lane behind the registry ingest
    contract), the test rewrites events and re-stamps the chain —
    the read side then sees a well-formed log whose content would
    never have passed ingest (simulating a hand-written/bypassing
    writer, exactly what the injection layer must survive).
    """
    from trader.lessons.registry import LessonRegistry, _event_hash

    events = LessonRegistry(root)._load_events()
    prev = None
    for event in events:
        mutator(event)
        event["prev_event_hash"] = prev
        event["event_hash"] = _event_hash(event)
        prev = event["event_hash"]
    with (root / "lesson-events.jsonl").open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def test_market_blind_violation_lesson_rejected(tmp_path: Path) -> None:
    """注入层独立复验：事后写入的价格词 statement（绕过 ingest
    契约层的写入者）→ 注入层再拦一道（defense in depth），整条
    拒绝（excluded["market_content"]），fail-closed。"""
    root = _registry(tmp_path, [("DI-bad", _domain_lesson("DI-bad"), True)])

    def _mutate(event: dict) -> None:
        lesson = (event.get("payload") or {}).get("lesson") or {}
        judgement = (lesson.get("hypothesis") or {}).get("judgement") or {}
        if judgement:
            judgement["statement"] = (
                "市场 q_mid 隐含平局概率被系统性低估，买 draw 有正期望"
            )

    _tamper_events(root, _mutate)
    wiring = retrieve_lesson_context(root, league="ger.1", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["reason"] == "no_injectable_lessons"
    assert wiring["excluded"]["market_content"] == 1
    assert wiring["lessons"] == []


def test_unmappable_league_still_clean_skips(tmp_path: Path) -> None:
    """A foreign-competition league (unmappable, e.g. a cup tie)
    keeps the pre-#271 clean skip — the 'all' widening did not become
    a match-everything rule. (Bypass-ingest writer simulation — see
    ``_tamper_events``.)"""
    root = _registry(
        tmp_path, [("DI-copa", _domain_lesson("DI-copa"), True)]
    )

    def _mutate(event: dict) -> None:
        lesson = (event.get("payload") or {}).get("lesson") or {}
        scenario = (lesson.get("hypothesis") or {}).get("scenario") or {}
        if scenario:
            scenario["league"] = "Copa Libertadores"

    _tamper_events(root, _mutate)
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["excluded"]["league"] == 1


# ── 4. league='all' placeholder does not narrow ───────────────────────────


def test_league_all_placeholder_injects_for_real_league(
    tmp_path: Path,
) -> None:
    """PR-2 multi-dimensional statistical lessons freeze
    scenario.league='all' — the ALL-LEAGUES placeholder must inject
    for a REAL league query (eng.1), never be skipped as an
    unmappable competition."""
    lesson = _domain_lesson("DI-all", league="all")
    root = _registry(tmp_path, [("DI-all", lesson, True)])
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    assert [i["lesson_id"] for i in wiring["lessons"]] == ["DI-all"]
    assert wiring["excluded"].get("league", 0) == 0
    # league-agnostic query (None) also retrieves it
    wiring_none = retrieve_lesson_context(root, league=None, now=NOW)
    assert wiring_none["status"] == "ok"


def test_real_league_lesson_still_requires_exact_match(
    tmp_path: Path,
) -> None:
    """A real-league domain lesson (ger.1) does NOT leak into an
    eng.1 candidate — the placeholder widening is 'all'-ONLY."""
    root = _registry(
        tmp_path, [("DI-ger", _domain_lesson("DI-ger", league="ger.1"), True)]
    )
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["excluded"]["league"] == 1


def test_dry_run_audit_zero_llm_zero_writes(tmp_path: Path) -> None:
    root = _registry(
        tmp_path, [("DI-001", _domain_lesson("DI-001"), True)]
    )
    events_before = (root / "lesson-events.jsonl").read_bytes()
    out = dry_run_injection_audit(root, league="ger.1", now=NOW)
    assert out["dry_run"] is True
    assert out["schema"] == "lesson_injection_dry_run/1"
    assert out["wiring"]["status"] == "ok"
    assert out["wiring"]["lessons"][0]["statement_sha256"]
    assert out["provenance"]["lesson_refs"][0]["statement_sha256"] == (
        out["wiring"]["lessons"][0]["statement_sha256"]
    )
    # envelope-assembly proof: the attach keys are exactly the live
    # envelope's lesson keys (assembly + market-blind assert passed)
    assert out["envelope_keys"] == [
        "lesson_context",
        "lesson_context_note",
        "lesson_context_status",
        "task_id",
    ]
    # zero registry writes
    assert (root / "lesson-events.jsonl").read_bytes() == events_before


def test_dry_run_audit_empty_registry_degrades_cleanly(
    tmp_path: Path,
) -> None:
    """当前生产 registry 零 SUPPORTED domain lesson → dry-run
    组装正确降级：status=unavailable（无注入块），不报错、不写
    任何东西 —— 未来 ON 之前的观察模式行为基线。"""
    out = dry_run_injection_audit(
        tmp_path / "no-registry", league="eng.1", now=NOW
    )
    assert out["wiring"]["status"] == "unavailable"
    assert out["wiring"]["reason"] == "registry_missing"
    assert out["wiring"]["lessons"] == []
    assert out["provenance"]["lesson_context_status"] == "unavailable"
    # only the skeleton key + the unavailable status stamp attached
    assert out["envelope_keys"] == [
        "lesson_context_status",
        "task_id",
    ]
    # an existing but EMPTY registry behaves the same
    empty_root = tmp_path / "empty-registry"
    empty_root.mkdir()
    (empty_root / "lesson-events.jsonl").write_text("", encoding="utf-8")
    out2 = dry_run_injection_audit(empty_root, league="eng.1", now=NOW)
    assert out2["wiring"]["status"] == "unavailable"


def test_live_empty_registry_off_state_zero_impact(tmp_path: Path) -> None:
    """R1-P2-1: two INDEPENDENT research dirs, built separately.

    真实数据面验证（0 SUPPORTED domain lessons）：flag ON 的 wiring
    降级为 unavailable。契约对齐（修正后）：OFF 态对同一输入逐字节
    确定性（纯 OFF 态逐字节不变）；ON+空 registry 态与 OFF 态的差异
    恰为一个 lesson_context_status:'unavailable' 盖章键（#253 既有
    attach 语义，设计可接受）—— 除此之外逐字节相等。"""
    empty_root = tmp_path / "empty-registry"
    empty_root.mkdir()
    (empty_root / "lesson-events.jsonl").write_text("", encoding="utf-8")
    wiring = retrieve_lesson_context(empty_root, league="eng.1", now=NOW)
    assert wiring["status"] == "unavailable"
    candidate = _candidate()
    # independent research dirs — the envelope write of one build
    # must not be the read source of the other (the old fixture
    # reused ONE dir, so the comparison was trivially true)
    _, off_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research-off",
        time_budget_seconds=300,
        lesson_context=None,
    )
    _, on_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research-on",
        time_budget_seconds=300,
        lesson_context=wiring,
    )
    off_json = json.loads(
        off_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    on_json = json.loads(
        on_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    # canonical render note: the envelope names its own output paths
    # (forbidden_path/output_path under the research dir), so the
    # off/on comparison strips those self-referencing path keys —
    # they differ by construction (independent research dirs), not
    # by lesson wiring.
    for key in ("forbidden_path", "output_path"):
        off_json.pop(key, None)
        on_json.pop(key, None)
    # ON+空 registry：唯一差异 = 一个 status 盖章键
    assert on_json["lesson_context_status"] == "unavailable"
    assert "lesson_context" not in on_json
    assert "lesson_context_note" not in on_json
    del on_json["lesson_context_status"]
    assert off_json == on_json  # 除此之外逐字节等价（canonical json）
    # 纯 OFF 态：同输入两次构建逐字节一致（回归锁；同 research_dir
    # 的两次渲染与自引用路径无关，仅内容）
    off_common = dict(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research-off-lock",
        time_budget_seconds=300,
        lesson_context=None,
    )
    _, off_lock_a = build_t24_envelope(**off_common)
    _, off_lock_b = build_t24_envelope(**off_common)
    assert off_lock_a.read_bytes() == off_lock_b.read_bytes()


# ── 6. dual-caliber audit: draw_underestimation n vs member_markets ──────


def test_draw_underestimation_dual_caliber_recorded():
    from trader.lessons.slice_significance import (
        SliceSigConfig,
        apply_slice_filters,
        draw_underestimation_stats,
    )

    def _many(n, *, outcome, selected="home", prob=0.55):
        return [
            SimpleNamespace(
                market_id=f"M{i:04d}",
                outcome=outcome,
                selected=selected,
                selected_prob=prob,
                league="eng.1",
                kickoff=None,
                resolved_day="2026-10-01",
                decision_ts="2026-09-28T10:00:00Z",
            )
            for i in range(n)
        ]

    samples = (
        _many(30, outcome="draw")
        + _many(10, outcome="home", selected="draw")
        + _many(20, outcome="home")
    )
    report = {
        "l2": {
            "draw_underestimation": {
                "n": 60,
                "observed_draw_rate": 0.5,
                "predicted_draw_mean": 0.25,
                "paired_p_two_sided": 0.01,
            }
        }
    }
    stats = draw_underestimation_stats(report, samples)
    assert len(stats) == 1
    stat = stats[0]
    # BOTH calibers explicit: report n=60, evidence n=40, note recorded
    assert stat.n == 60
    assert stat.evidence_n == 40
    assert stat.evidence_n_note == "affected_members_subset_of_report_n"
    assert len(stat.member_markets) == 40
    # the audit rows carry the dual caliber — significant path
    aux = {
        "global_draw_rate": 0.25,
        "global_hit_rate": 0.6,
        "n_samples": 60,
        "league_heterogeneity": {},
    }
    sig, not_sig = apply_slice_filters(stats, aux, config=SliceSigConfig())
    if sig:
        row = sig[0].summary()
        assert row["n"] == 60
        assert row["evidence_n"] == 40
        assert row["evidence_n_note"]
    else:
        # filtered out (e.g. effect gate) — the not-significant audit
        # row STILL carries both calibers
        row = not_sig[0]
        assert row["n"] == 60
        assert row["evidence_n"] == 40
        assert row["evidence_n_note"]


def test_draw_underestimation_fallback_caliber_recorded():
    from trader.lessons.slice_significance import draw_underestimation_stats

    def _many(n, *, outcome):
        return [
            SimpleNamespace(
                market_id=f"M{i:04d}",
                outcome=outcome,
                selected="home",
                selected_prob=0.55,
                league="eng.1",
                kickoff=None,
                resolved_day="2026-10-01",
                decision_ts="2026-09-28T10:00:00Z",
            )
            for i in range(n)
        ]

    # no draw samples → affected members < 10 → fallback to ALL
    # samples → calibers coincide → evidence_n None (nothing to
    # disambiguate), n == len(member_markets)
    samples = _many(20, outcome="home")
    report = {
        "l2": {
            "draw_underestimation": {
                "n": 20,
                "observed_draw_rate": 0.1,
                "predicted_draw_mean": 0.25,
                "paired_p_two_sided": 0.2,
            }
        }
    }
    stats = draw_underestimation_stats(report, samples)
    assert stats[0].evidence_n is None
    assert stats[0].evidence_n_note is None
    assert stats[0].n == len(stats[0].member_markets) == 20


# ── 7. V1S blind control: no lesson wiring without the factory ───────────


def test_injection_audit_cli_action_reaches_real_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R1-P2-2: ``python trader.py lessons injection-audit`` reaches
    the dry-run audit — the operator entry point (previously zero
    call sites repo-wide). Zero LLM, zero writes; JSON schema stamps
    dry_run."""
    from trader.cli import main

    root = _registry(
        tmp_path, [("DI-001", _domain_lesson("DI-001"), True)]
    )
    events_before = (root / "lesson-events.jsonl").read_bytes()
    code = main(
        [
            "lessons", "injection-audit",
            "--registry", str(root),
            "--league", "ger.1",
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema"] == "lesson_injection_dry_run/1"
    assert out["dry_run"] is True
    assert out["wiring"]["status"] == "ok"
    # zero registry writes through the CLI path too
    assert (root / "lesson-events.jsonl").read_bytes() == events_before


def test_injection_audit_cli_empty_registry_degrades(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """空/缺失 registry：CLI 触达不报错（fail-open），退出码 0，
    wiring 降级 unavailable —— 与 dry_run_injection_audit 契约一致。"""
    from trader.cli import main

    code = main(
        [
            "lessons", "injection-audit",
            "--registry", str(tmp_path / "no-registry"),
            "--league", "eng.1",
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["wiring"]["status"] == "unavailable"
    assert out["wiring"]["reason"] == "registry_missing"


def test_v1s_blind_control_provenance_shape(tmp_path: Path) -> None:
    """The V1S shadow phase default (no lesson factory) stamps the
    lesson_off control shape on every delegation row — the durable
    ground truth of the dual-arm contrast's control side."""
    provenance = lesson_ledger_provenance(
        None, competition="Bundesliga", provider_present=False
    )
    assert provenance["lesson_context_status"] == "unavailable"
    assert provenance["lesson_context_reason"] == "wiring_off"
    assert provenance["lesson_injected_count"] == 0
    assert "lesson_refs" not in provenance


def test_statistical_channel_unchanged_no_confidence(tmp_path: Path) -> None:
    """统计 lesson 通道维持现状：raw statistical lessons inject with
    reference_only=True and carry NO confidence/statement_sha256 in
    the ledger ref beyond the #420 fingerprint (the fields exist in
    the block only for the domain channel)."""
    stat = Lesson(
        lesson_id="L-stat-raw",
        statement="draw rate above peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league="eng.1"),
            metric="draw_rate",
            comparator=Comparator(type="constant", value=0.25),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(
            source="test", cutoff="2026-01-01T00:00:00+00:00"
        ),
        created_at=NOW,
    )
    root = _registry(tmp_path, [("L-stat-raw", stat, False)])
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    lesson = wiring["lessons"][0]
    assert lesson["reference_only"] is True
    # statistical channel: no cohort artifact → no confidence key
    assert "confidence" not in lesson
    assert "statement_sha256" not in lesson
    provenance = lesson_ledger_provenance(
        wiring, competition="Premier League", provider_present=True
    )
    ref = provenance["lesson_refs"][0]
    assert "confidence" not in ref
    # the #420 fingerprint still stamps (statistical channel unchanged)
    assert ref["statement_sha256"] == (
        "sha256:"
        + hashlib.sha256(b"draw rate above peers").hexdigest()
    )
