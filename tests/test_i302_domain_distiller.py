"""#302 PR-D2 回归测试：域内经验提炼器（hermetic，LLM 全 mock）。

覆盖设计契约（2026-09-22 终审）：

- 正常产出：settled case + 归因 → domain_insight lesson 落库；
- LLM 分支：畸形 JSON / schema 外字段 / reject → drop + journal；
- 词表 fail-closed：scene/direction 越界、market 词违规 → drop；
- evidence_chain 完整性：claim_ref 不可解析 / reliability 不匹配
  / 市场不一致 → drop；
- fingerprint 去重幂等（同证据重跑 → skip 不落库）；
- supersede 链：新 evidence market → 新代 lesson + lesson_superseded
  事件 + evidence 合并 + cohort support 重算；
- journal drop 落 logs/operation-failures.log（fail-open 不抛穿）；
- --audit dry-run 只报告不落库；
- 输入层：not_settled / attribution_invalid / league 域外 drop。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pytest

from trader.ledgers import LedgerStore
from trader.lessons.domain_distiller import (
    SUPERSEDE_DELTA,
    build_distill_prompt,
    emit_v2_domain_insight_lessons,
    expected_source_reliability,
)
from trader.lessons.registry import LessonRegistry
from trader.lessons.spec import DomainInsightLesson, domain_insight_fingerprint
from trader.lessons.validators import (
    domain_insight_contract_violation,
    validate_domain_insight,
)

MARKET = "3989324"
AS_OF = "2026-09-21T21:40:00+00:00"


def _record_settled(store, market_id, *, decision_ts="2026-09-20T12:00:00+00:00"):
    fid = store.record_forecast(
        market_id=market_id,
        decision_ts=datetime.fromisoformat(decision_ts),
        snapshot_ts=datetime.fromisoformat(decision_ts),
        snapshot_id=1,
        lineage_key=f"lk-{market_id}",
        p_raw={"home": "0.4", "draw": "0.3", "away": "0.3"},
        p_calibrated={"home": "0.4", "draw": "0.3", "away": "0.3"},
        calibration_version="identity-v0",
        provenance={"dispatch_id": f"d-{market_id}", "prompt_hash": "ph"},
        q_mid={"home": "0.4", "draw": "0.3", "away": "0.3"},
        best_bid={"home": "0.39", "draw": "0.29", "away": "0.29"},
        best_ask={"home": "0.41", "draw": "0.31", "away": "0.31"},
        spread={"home": "0.02", "draw": "0.02", "away": "0.02"},
        selected_outcome="home",
    )
    store.settle_forecast(forecast_id=fid, winning_outcome="draw")


def _attribution(market_id=MARKET, *, attribution_class="execution_of_known_risk"):
    return {
        "market_id": market_id,
        "attribution_class": attribution_class,
        "post_match_evidence": [
            {
                "post_match_claim": "主队大规模轮换，首发平均出场时间骤降",
                "post_match_source_url": "https://club.example/lineup",
                "post_match_source_name": "official club",
                "post_match_source_type": "official_club",
                "post_match_published_at": "2026-09-20T18:30:00+00:00",
                "reliability_note": "official lineup sheet",
            }
        ],
    }


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record_settled(store, MARKET)

    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT)"
    )
    conn.execute(
        "INSERT INTO markets VALUES (?, ?)", (MARKET, "Premier League")
    )
    conn.commit()
    conn.close()

    adir = tmp_path / "attributions"
    adir.mkdir()
    (adir / f"{MARKET}.json").write_text(
        json.dumps(_attribution(), ensure_ascii=False), encoding="utf-8"
    )
    return {
        "root": tmp_path,
        "ledgers": ledgers,
        "trader_db": trader_db,
        "adir": adir,
        "registry_root": tmp_path / "registry",
    }


def _llm_ok(prompt: str) -> str:
    case = _llm_ok.case  # type: ignore[attr-defined]
    return json.dumps(
        {
            "scenario": {
                "league": case["league"],
                "scene": "rotation_heavy_week",
                "team_profile": None,
                "participants": ["TeamA", "TeamB"],
            },
            "judgement": {
                "direction": "draw_risk_underestimated",
                "statement": "轮换周大轮换方比赛方差收窄，平局被低估",
                "confidence_basis": "fine_margins",
            },
            "evidence_chain": [
                {
                    "market_id": case["market_id"],
                    "pre_match_claim_ref": case["pre_match_claim_ref"],
                    "post_match_claim_ref": case["post_match_claim_ref"],
                    "source_reliability": case["source_reliability"],
                }
            ],
            "validation": {
                "method": "scenario_cohort",
                "n_min": 10,
                "revalidate_every_days": 180,
            },
        },
        ensure_ascii=False,
    )


def _capture_case(env, monkeypatch):
    """Grab the deterministic evidence block from the prompt."""
    import trader.lessons.domain_distiller as dd

    captured: dict[str, str] = {}
    orig_build = dd.build_distill_prompt

    def build(case):
        prompt = orig_build(case)
        for key in (
            "league",
            "market_id",
            "pre_match_claim_ref",
            "post_match_claim_ref",
            "source_reliability",
        ):
            captured[key] = getattr(case, key)
        return prompt

    monkeypatch.setattr(dd, "build_distill_prompt", build)
    return captured


def _run(env, distill_fn, **kwargs):
    return emit_v2_domain_insight_lessons(
        env["registry_root"],
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        distill_call=distill_fn,
        as_of=AS_OF,
        **kwargs,
    )


def test_happy_path_creates_lesson(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    report = _run(env, _llm_ok)
    assert report["created"], report
    assert report["dry_run"] is False
    registry = LessonRegistry(env["registry_root"])
    entries = registry.lesson_entries(now=AS_OF)
    dom = [e for e in entries if e["lesson_type"] == "domain_insight"]
    assert len(dom) == 1
    lesson = DomainInsightLesson.model_validate(
        {k: v for k, v in dom[0].items()
         if k in DomainInsightLesson.model_fields}
    )
    assert lesson.origin == "hindsight-attribution"
    assert domain_insight_contract_violation(lesson) is None
    # single-evidence cohort is PENDING → no validation recorded, raw
    assert dom[0]["support_status"] == "raw"


def test_malformed_llm_json_dropped(env):
    report = _run(env, lambda p: "not json at all")
    assert report["created"] == []
    assert report["drop_reasons"].get("llm_output_unparseable") == 1


def test_llm_extra_field_dropped(env):
    def bad(prompt):
        return json.dumps({"scenario": {}, "unexpected": 1})

    report = _run(env, bad)
    assert report["drop_reasons"].get("llm_schema_invalid:ValidationError") == 1


def test_llm_rejected_dropped(env):
    report = _run(env, lambda p: json.dumps({"reject": "no_generalizable_pattern"}))
    assert report["drop_reasons"].get(
        "llm_rejected:no_generalizable_pattern"
    ) == 1


def test_scene_outside_wordlist_dropped(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def bad(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["scenario"]["scene"] = "totally_new_scene"
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, bad)
    assert report["audit"]["wordlist_hits"] == 1
    assert any(
        "scene_not_in_wordlist" in d["reason"] for d in report["drops"]
    )
    assert report["created"] == []


def test_market_price_statement_dropped(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def bad(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["judgement"]["statement"] = "平局赔率被低估，盘口水位偏高"
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, bad)
    assert report["audit"]["market_blind_violations"] == 1
    assert any(
        "price_vocabulary_in_statement" in d["reason"] for d in report["drops"]
    )


def test_claim_ref_tampering_dropped(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def bad(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["evidence_chain"][0]["pre_match_claim_ref"] = "sha256:" + "0" * 64
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, bad)
    assert report["drop_reasons"].get("claim_ref_unresolvable") == 1


def test_reliability_mismatch_dropped(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def bad(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["evidence_chain"][0]["source_reliability"] = "match_data"
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, bad)
    assert report["drop_reasons"].get("source_reliability_mismatch") == 1


def test_evidence_market_mismatch_dropped(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def bad(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["evidence_chain"][0]["market_id"] = "9999999"
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, bad)
    assert report["drop_reasons"].get("evidence_market_mismatch") == 1


def test_not_settled_dropped(env):
    (env["adir"] / "5555555.json").write_text(
        json.dumps(_attribution("5555555")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get("not_settled") == 1


def test_league_outside_domain_dropped(env):
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('7777777', 'K League 1')"
    )
    conn.commit()
    conn.close()
    store = LedgerStore(env["ledgers"])
    _record_settled(store, "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) == 1


def test_invalid_attribution_dropped(env):
    bad = _attribution()
    bad.pop("post_match_evidence")
    (env["adir"] / "8888888.json").write_text(
        json.dumps(bad), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert any(
        "attribution_invalid" in d["reason"] for d in report["drops"]
    )


def test_fingerprint_dedup_idempotent(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    first = _run(env, _llm_ok)
    assert first["created"]
    second = _run(env, _llm_ok)
    assert second["created"] == []
    assert second["skipped"]
    assert second["reason"] == "idempotent_no_new_evidence"
    registry = LessonRegistry(env["registry_root"])
    created = [
        e for e in registry._load_events() if e["event_type"] == "lesson_created"
    ]
    assert len(created) == 1


def _add_case(env, market_id, outcome="draw"):
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES (?, ?)", (market_id, "eng.1")
    )
    conn.commit()
    conn.close()
    store = LedgerStore(env["ledgers"])
    _record_settled(store, market_id)
    (env["adir"] / f"{market_id}.json").write_text(
        json.dumps(_attribution(market_id)), encoding="utf-8"
    )


def test_supersede_chain_appends_evidence(env):
    """Same fingerprint + new evidence market -> #269 supersede chain."""
    import trader.lessons.domain_distiller as dd

    for i in range(11):
        _add_case(env, f"10000{i}")

    cases, _load_report = dd.load_distill_cases(
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        max_cases=20,
    )
    assert len(cases) == 12
    refs = {
        c.market_id: (
            c.pre_match_claim_ref,
            c.post_match_claim_ref,
            c.source_reliability,
            c.league,
        )
        for c in cases
    }

    def call(prompt):
        cur = None
        for mid, (pre, _post, _rel, _lg) in refs.items():
            if f"market_id: {mid}\npre_match_claim_ref: {pre}" in prompt:
                cur = mid
                break
        assert cur is not None, "no case matched its prompt"
        pre, post, rel, league = refs[cur]
        return json.dumps(
            {
                "scenario": {
                    "league": league,
                    "scene": "rotation_heavy_week",
                    "team_profile": None,
                    "participants": ["TeamA", "TeamB"],
                },
                "judgement": {
                    "direction": "draw_risk_underestimated",
                    "statement": "轮换周大轮换方比赛方差收窄，平局被低估",
                    "confidence_basis": "fine_margins",
                },
                "evidence_chain": [
                    {
                        "market_id": cur,
                        "pre_match_claim_ref": pre,
                        "post_match_claim_ref": post,
                        "source_reliability": rel,
                    }
                ],
                "validation": {
                    "method": "scenario_cohort",
                    "n_min": 10,
                    "revalidate_every_days": 180,
                },
            },
            ensure_ascii=False,
        )

    report = _run(env, call, max_cases=20)
    # 12 cases sharing the same fingerprint: 1st creates, the other
    # 11 supersede in sequence (each adds one new evidence market)
    assert len(report["created"]) == 12, report
    assert len(report["superseded"]) == 11
    registry = LessonRegistry(env["registry_root"])
    events = registry._load_events()
    created = [e for e in events if e["event_type"] == "lesson_created"]
    superseded_events = [
        e for e in events if e["event_type"] == "lesson_superseded"
    ]
    assert len(created) == len(superseded_events) + 1
    # final chain tail carries ALL 12 evidence markets
    tail_ids = {e["lesson_id"] for e in created} - {
        e["lesson_id"] for e in superseded_events
    }
    assert len(tail_ids) == 1
    tail = next(
        e["payload"]["lesson"] for e in created if e["lesson_id"] in tail_ids
    )
    assert len(tail["hypothesis"]["evidence_chain"]) == 12
    # n=12 cohort, all actual outcomes draw, direction draw_risk_* ->
    # hit rate 1.0 -> SUPPORTED gate recorded on the tail
    entry = next(
        e
        for e in registry.lesson_entries(now=AS_OF)
        if e["lesson_id"] in tail_ids
    )
    assert entry["support_status"] == "supported"


def test_audit_dry_run_no_writes(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    report = _run(env, _llm_ok, audit=True)
    assert report["dry_run"] is True
    assert report["skipped"]
    assert not (env["registry_root"] / "lesson-events.jsonl").exists()
    # second run, non-audit, still creates cleanly
    report2 = _run(env, _llm_ok)
    assert report2["created"]


def test_fail_open_never_raises(env, monkeypatch):
    def boom(prompt):
        raise RuntimeError("llm exploded")

    report = _run(env, boom)
    assert report["drop_reasons"].get("llm_call_failed:RuntimeError") == 1
    assert report["reason"] != "run_failed:RuntimeError"


def test_journal_drop_written_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.chdir(tmp_path)
    from trader.lessons.validators import journal_domain_insight_drop

    journal_domain_insight_drop({"event": "domain_insight_drop", "reason": "x"})
    log = tmp_path / "logs" / "operation-failures.log"
    assert log.exists()
    assert "domain_insight_drop" in log.read_text(encoding="utf-8")


def test_expected_reliability_mapping():
    att = _attribution()
    att["post_match_evidence"][0]["post_match_source_type"] = "match_data"
    assert expected_source_reliability(att) == "match_data"
    att["post_match_evidence"].append(
        {
            "post_match_claim": "xG 2.1 vs 0.4",
            "post_match_source_type": "match_data",
        }
    )
    assert expected_source_reliability(att) == "match_data"


def test_prompt_is_market_blind_and_carries_frozen_evidence(env):
    import trader.lessons.domain_distiller as dd

    cases, _r = dd.load_distill_cases(
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
    )
    assert len(cases) == 1
    prompt = build_distill_prompt(cases[0])
    assert cases[0].pre_match_claim_ref in prompt
    assert cases[0].post_match_claim_ref in prompt
    assert cases[0].source_reliability == "official_match_report"
    # no price fields from the settled row leak into the prompt
    for banned in ("q_mid", "best_bid", "brier"):
        assert banned not in prompt


def test_validate_domain_insight_integration(env, monkeypatch):
    """validate_domain_insight is reusable on distiller output."""
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    _run(env, _llm_ok)
    registry = LessonRegistry(env["registry_root"])
    entry = next(
        e
        for e in registry.lesson_entries(now=AS_OF)
        if e["lesson_type"] == "domain_insight"
    )
    lesson = DomainInsightLesson.model_validate(
        {k: v for k, v in entry.items() if k in DomainInsightLesson.model_fields}
    )
    outcome = validate_domain_insight(lesson, None)  # type: ignore[arg-type]
    assert outcome["ok"] is True
    assert outcome["aux"]["fingerprint"] == domain_insight_fingerprint(lesson)


def test_supersede_delta_constant_frozen():
    assert SUPERSEDE_DELTA == 0.05
