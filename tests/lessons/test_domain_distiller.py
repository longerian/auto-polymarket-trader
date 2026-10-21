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
import pathlib
import sqlite3

import pytest

from trader.lessons.domain_distiller import (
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


def _research_assessment(market_id, probs=None):
    if probs is None:
        probs = {"home": "0.4", "draw": "0.3", "away": "0.3"}
    return {
        "market_id": market_id,
        "researched_at": "2026-09-20T12:00:00+00:00",
        "forecast_probabilities": probs,
        "confidence": "medium",
        "evidence": [],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "n/a",
        "summary": "n/a",
    }


def _record_settled(trader_db, market_id, *, decision_ts="2026-09-20T12:00:00+00:00",
                     outcome="draw", probs=None):
    """#446: seed a settled V1/V1L forecast sample in trader.db.

    research_runs (assessment with forecast_probabilities) joined
    with market_resolutions — the new sample domain. Default probs
    argmax home, winning draw (mirrors the retired V2 fixture rows).
    """
    assessment = _research_assessment(market_id, probs)
    assessment["researched_at"] = decision_ts
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "INSERT OR REPLACE INTO research_runs VALUES "
        "(?, ?, 'T24', ?, ?)",
        (
            f"rr-{market_id}",
            market_id,
            decision_ts,
            json.dumps(assessment, ensure_ascii=False),
        ),
    )
    conn.execute(
        "INSERT OR REPLACE INTO market_resolutions VALUES "
        "(?, ?, ?, 'gamma', '{}')",
        (market_id, decision_ts, outcome),
    )
    conn.commit()
    conn.close()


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

    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT)"
    )
    conn.execute(
        "INSERT INTO markets VALUES (?, ?)", (MARKET, "Premier League")
    )
    # #374: trader.db market_resolutions — the resolution-lookup
    # input for the drop-reason split (read-only in the distiller).
    conn.execute(
        """
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY,
            resolved_at TEXT,
            winning_outcome TEXT,
            source TEXT,
            payload_json TEXT
        )
        """
    )
    # #446: research_runs — the V1/V1L forecast sample domain.
    conn.execute(
        """
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()
    _record_settled(trader_db, MARKET)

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
                "statement": "轮换周大轮换方比赛方差收窄，平局出现频率系统性偏高",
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
    """#374 三类回归之一：真未结算（无 V2 样本、无 resolution）。"""
    (env["adir"] / "5555555.json").write_text(
        json.dumps(_attribution("5555555")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get("not_settled") == 1
    assert not report["drop_reasons"].get("resolved_but_no_v2_sample")
    assert "not_settled" in report["drop_reason_notes"]


def test_resolved_but_no_forecast_sample_dropped(env):
    """#374/#446 回归：trader.db 已结算但无可用 research_runs 预测。

    有 resolution 行、无 forecast 样本（assessment 无完整
    forecast_probabilities）→ 细分 reason + 报告文案（旧口径
    ``resolved_but_no_v2_sample`` 的 V1 域继任者）。
    """
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO market_resolutions VALUES "
        "('4323343', '2026-09-20T21:00:00+00:00', 'away', 'gamma', '{}')"
    )
    conn.commit()
    conn.close()
    (env["adir"] / "4323343.json").write_text(
        json.dumps(_attribution("4323343")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get("resolved_but_no_forecast_sample") == 1
    assert not report["drop_reasons"].get("not_settled")
    notes = report["drop_reason_notes"]
    assert "no usable research_runs forecast" in notes.get(
        "resolved_but_no_forecast_sample", ""
    )


def test_resolved_market_with_forecast_sample_is_candidate(env, monkeypatch):
    """#374/#446 三类回归之三：已结算且有 forecast 样本 → 正常候选。"""
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('4323343', 'Premier League')"
    )
    conn.commit()
    conn.close()
    (env["adir"] / "4323343.json").write_text(
        json.dumps(_attribution("4323343")), encoding="utf-8"
    )
    _record_settled(env["trader_db"], "4323343")
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    report = _run(env, _llm_ok)
    # MARKET + 4323343 both flow as candidates; neither settled check
    # drop reason fires.
    assert not report["drop_reasons"].get("not_settled")
    assert not report["drop_reasons"].get("resolved_but_no_v2_sample")
    assert report["attribution_files"] == 2


def test_resolution_lookup_fail_closed_on_missing_table(env):
    """#374 fail-closed：trader.db 无 market_resolutions 表 → 保持
    not_settled，绝不凭不可读证据宣称已结算。"""
    conn = sqlite3.connect(env["trader_db"])
    conn.execute("DROP TABLE market_resolutions")
    conn.commit()
    conn.close()
    (env["adir"] / "5555556.json").write_text(
        json.dumps(_attribution("5555556")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    # #446: with market_resolutions gone the join yields zero settled
    # samples, so BOTH attribution files (fixture MARKET + this
    # test's 5555556) fail closed to not_settled — never a resolved
    # claim on unreadable evidence.
    assert report["drop_reasons"].get("not_settled") == 2
    assert not report["drop_reasons"].get("resolved_but_no_forecast_sample")


def test_permanent_drop_reasons_taxonomy():
    """#373/#374/#446 接口：永久性 drop reason 集合收敛于此。"""
    from trader.lessons.domain_distiller import PERMANENT_DROP_REASONS

    assert PERMANENT_DROP_REASONS == frozenset(
        {
            "resolved_but_no_forecast_sample",
            # legacy #374 spelling kept for watermark/report compat
            "resolved_but_no_v2_sample",
            "league_outside_domain_or_unavailable",
        }
    )


def test_league_outside_domain_dropped(env):
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('7777777', 'K League 1')"
    )
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) == 1


def _state_file(env):
    return env["registry_root"] / "domain-distill-state.json"


def test_373_permanent_drop_absorbed_into_watermark(env):
    """#373: league 域外（永久性 drop）当轮即进 watermark，下一轮
    不再重试、不再重复报 drop。"""
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('7777777', 'K League 1')"
    )
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )
    first = _run(env, lambda p: "{}")
    assert first["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) == 1
    # absorbed into the watermark this very run (terminal state)
    assert "7777777" in first["consumed"]
    state = json.loads(_state_file(env).read_text(encoding="utf-8"))
    assert state["consumed"]["7777777"]["outcome"] == (
        "dropped_permanent:league_outside_domain_or_unavailable"
    )
    # second run: never re-drop, drained via the watermark instead
    second = _run(env, lambda p: "{}")
    assert second["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) is None
    assert "7777777" in second["consumed"]


def test_376_trader_db_read_error_is_transient(env, monkeypatch):
    """#376 review P1-1: sqlite 瞬态错误（busy/IO/locked）必须走
    trader_db_read_error（暂时性 drop），绝不进 watermark；
    下一轮 db 恢复后可正常重试。"""
    import trader.lessons.domain_distiller as dd
    from trader.lessons.domain_distiller import TraderDbReadError

    conn = sqlite3.connect(env["trader_db"])
    conn.execute("INSERT INTO markets VALUES ('7777777', 'K League 1')")
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )

    def _boom(trader_db, market_id):
        raise TraderDbReadError("database is locked")

    monkeypatch.setattr(dd, "_market_league", _boom)
    first = _run(env, lambda p: "{}")
    # both candidate markets hit the patched reader (env fixture's
    # MARKET + this test's 7777777) — count is >= 1, never zero
    assert first["drop_reasons"].get("trader_db_read_error", 0) >= 1
    assert first["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) is None
    # transient → NOT absorbed into the watermark
    assert "7777777" not in first["consumed"]
    state_file = _state_file(env)
    if state_file.exists():
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert "7777777" not in state["consumed"]

    # db recovers → retried and reaches the real league verdict
    monkeypatch.undo()
    second = _run(env, lambda p: "{}")
    assert second["drop_reasons"].get("trader_db_read_error") is None
    # K League 1 is outside the domain → the permanent reason NOW
    # applies and is absorbed (not a mis-absorption during outage)
    assert second["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) == 1
    assert "7777777" in second["consumed"]


def test_376_cleanup_script_fail_closed_on_corrupt_state(
    env, monkeypatch
):
    """#376 review P1-2: state 文件存在但解析失败/空对象可疑时，
    脚本必须 fail-closed：非零退出、零写入。"""
    import contextlib
    import importlib.util
    import io
    import sys as _sys

    conn = sqlite3.connect(env["trader_db"])
    conn.execute("INSERT INTO markets VALUES ('7777777', 'K League 1')")
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )

    script = (
        pathlib.Path(__file__).resolve().parent.parent.parent
        / "scripts" / "cleanup_domain_distill_drops.py"
    )
    spec = importlib.util.spec_from_file_location(
        "cleanup_domain_distill_drops", script
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def _cli(*flags):
        monkeypatch.setattr(
            _sys, "argv",
            ["cleanup"] + list(flags)
            + [
                "--registry", str(env["registry_root"]),
                "--ledgers-db", str(env["ledgers"]),
                "--attributions-dir", str(env["adir"]),
                "--trader-db", str(env["trader_db"]),
            ],
        )
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mod.main()
        return rc, buf.getvalue()

    state_file = _state_file(env)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    for corrupt_payload in ("{not json", "", "{}"):
        state_file.write_text(corrupt_payload, encoding="utf-8")
        rc, out = _cli("--apply")
        assert rc == 2, (corrupt_payload, out)
        # zero writes: the corrupt bytes are untouched
        assert state_file.read_text(encoding="utf-8") == corrupt_payload


def test_373_transient_not_settled_not_absorbed(env):
    """#373: 真 not_settled（暂时性 drop）不得被误吸收——保留重试
    语义直至结算样本出现。"""
    (env["adir"] / "5555555.json").write_text(
        json.dumps(_attribution("5555555")), encoding="utf-8"
    )
    first = _run(env, lambda p: "{}")
    assert first["drop_reasons"].get("not_settled") == 1
    assert "5555555" not in first["consumed"]
    state_file = _state_file(env)
    if state_file.exists():  # nothing terminal yet → may not exist
        state = json.loads(state_file.read_text(encoding="utf-8"))
        assert "5555555" not in state["consumed"]
    # second run: still retried (dropped again, not drained)
    second = _run(env, lambda p: "{}")
    assert second["drop_reasons"].get("not_settled") == 1


def test_373_invalid_attribution_absorbed_into_watermark(env):
    """#373: attribution_invalid:*（确定性校验失败）也是永久性 drop，
    进 watermark 不再夜夜重试。"""
    bad = _attribution()
    bad.pop("post_match_evidence")
    (env["adir"] / "8888888.json").write_text(
        json.dumps(bad), encoding="utf-8"
    )
    first = _run(env, lambda p: "{}")
    assert any(
        "attribution_invalid" in d["reason"] for d in first["drops"]
    )
    assert "8888888" in first["consumed"]
    second = _run(env, lambda p: "{}")
    assert not any(
        d["market_id"] == "8888888" for d in second["drops"]
    )


def test_373_audit_never_absorbs_permanent_drops(env):
    """#373: --audit dry-run 不写 watermark（永久性 drop 吸收同样
    受审计无写约束）。"""
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('7777777', 'K League 1')"
    )
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )
    report = _run(env, lambda p: "{}", audit=True)
    assert report["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) == 1
    assert not _state_file(env).exists()


def test_373_cleanup_script_dry_run_then_apply(env, monkeypatch):
    """#373: 存量清理脚本默认 dry-run 零写入；--apply 后一次性吸收
    永久性 drop，留下暂时性 drop；随后 emit 运行不再重试被吸收文件。"""
    import importlib.util
    import sys as _sys

    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES ('7777777', 'K League 1')"
    )
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], "7777777")
    (env["adir"] / "7777777.json").write_text(
        json.dumps(_attribution("7777777")), encoding="utf-8"
    )
    (env["adir"] / "5555555.json").write_text(
        json.dumps(_attribution("5555555")), encoding="utf-8"
    )  # transient not_settled

    script = (
        pathlib.Path(__file__).resolve().parent.parent.parent
        / "scripts" / "cleanup_domain_distill_drops.py"
    )
    spec = importlib.util.spec_from_file_location(
        "cleanup_domain_distill_drops", script
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def _cli(*flags):
        monkeypatch.setattr(
            _sys, "argv",
            ["cleanup"] + list(flags)
            + [
                "--registry", str(env["registry_root"]),
                "--ledgers-db", str(env["ledgers"]),
                "--attributions-dir", str(env["adir"]),
                "--trader-db", str(env["trader_db"]),
            ],
        )
        cap = _sys.stdout
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mod.main()
        return rc, buf.getvalue()

    rc, out = _cli()
    assert rc == 0
    assert "permanent drops     : 1" in out
    assert "dry-run" in out
    assert not _state_file(env).exists()  # dry-run wrote nothing

    rc, out = _cli("--apply")
    assert rc == 0
    state = json.loads(_state_file(env).read_text(encoding="utf-8"))
    assert "7777777" in state["consumed"]
    assert "5555555" not in state["consumed"]  # transient untouched

    report = _run(env, lambda p: "{}")
    assert report["drop_reasons"].get(
        "league_outside_domain_or_unavailable"
    ) is None
    assert report["drop_reasons"].get("not_settled") == 1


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
    # P2-2 (review): the second run drains the attribution via the
    # consumption watermark — no specialist spawn, no registry write.
    second = _run(env, _llm_ok)
    assert second["created"] == []
    assert second["reason"] == "all_consumed"
    assert second["consumed"] == [MARKET]
    registry = LessonRegistry(env["registry_root"])
    created = [
        e for e in registry._load_events() if e["event_type"] == "lesson_created"
    ]
    assert len(created) == 1

    # P3-1 (review): with the watermark removed (e.g. registry
    # migrated), the same evidence must still NOT re-chain — the old
    # "cohort-shift alone re-chains" branch was dead code; identical
    # evidence is a clean idempotent skip.
    (env["registry_root"] / "domain-distill-state.json").unlink()
    calls = {"n": 0}

    def counting(prompt):
        calls["n"] += 1
        return _llm_ok(prompt)

    third = _run(env, counting)
    assert third["created"] == []
    assert third["skipped"]
    assert third["reason"] == "idempotent_no_new_evidence"
    assert calls["n"] == 1  # one spawn, then the terminal skip
    assert len(
        [e for e in registry._load_events() if e["event_type"] == "lesson_created"]
    ) == 1


def _add_case(env, market_id, outcome="draw"):
    conn = sqlite3.connect(env["trader_db"])
    conn.execute(
        "INSERT INTO markets VALUES (?, ?)", (market_id, "eng.1")
    )
    conn.commit()
    conn.close()
    _record_settled(env["trader_db"], market_id)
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
                    "statement": "轮换周大轮换方比赛方差收窄，平局出现频率系统性偏高",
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




# == PR #306 review 5769882915 fix regressions ================================


def test_p0_duplicate_evidence_inflation_dropped(env, monkeypatch):
    """P0: same frozen item duplicated 10x must NOT reach SUPPORTED."""
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    def inflator(prompt):
        text = _llm_ok(prompt)
        parsed = json.loads(text)
        parsed["evidence_chain"] = [parsed["evidence_chain"][0]] * 10
        return json.dumps(parsed, ensure_ascii=False)

    report = _run(env, inflator)
    assert report["created"] == []
    assert report["drop_reasons"].get("evidence_chain_duplicate_market") == 1
    assert not (env["registry_root"] / "lesson-events.jsonl").exists()

    # contract-side defense in depth: duplicate chain → violation
    text = inflator("")
    parsed = json.loads(text)
    from trader.lessons.spec import DomainInsightHypothesis
    hypothesis = DomainInsightHypothesis.model_validate(parsed)
    from trader.lessons.spec import Discovery
    lesson = DomainInsightLesson(
        lesson_id="x",
        hypothesis=hypothesis,
        discovery=Discovery(source="s", cutoff=AS_OF),
        created_at=AS_OF,
    )
    assert domain_insight_contract_violation(lesson).startswith(
        "invalid_spec:evidence_chain_duplicate_market"
    )


def test_p1_1_market_word_derived_forms_blocked():
    """P1-1: underpriced/overpriced/undervalued … bypass fix."""
    from trader.lessons.market_words import statement_is_market_blind

    for statement in (
        "the draw was underpriced all week",
        "home win was overpriced after the news",
        "the draw is undervalued relative to fair value",
        "a mispriced favourite loses often",
        "the away side was over-valued on every book",
        "平局被低估",
        "主队被高估了",
        "这场盘口被低估",
    ):
        assert statement_is_market_blind(statement) is False, statement
    # bare 低估/高估 outside odds context stays football narration
    assert statement_is_market_blind("主队实力被看低一线") is True
    assert statement_is_market_blind("middle of the table teams draw more") is True


def _emit_domain_lesson(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    report = _run(env, _llm_ok)
    assert report["created"], report


def test_p1_2_mixed_registry_lifecycle_no_keyerror(env, monkeypatch):
    """P1-2: first domain lesson must not break render/validate/drift."""
    from trader.lessons.service import render_view, scan_drift, validate_all
    from trader.lessons.validators import ValidationContext

    _emit_domain_lesson(env, monkeypatch)
    registry = LessonRegistry(env["registry_root"])

    # render: domain statement comes from hypothesis.judgement.statement
    view = render_view(registry, now=AS_OF)
    text = view.read_text(encoding="utf-8")
    assert "平局出现频率系统性偏高" in text
    assert "域内经验" in text

    # daily validate main chain (validate_all ends with render_view)
    ctx = ValidationContext(
        football_db=env["root"] / "football.db",
        ledgers_db=env["ledgers"],
        now=AS_OF,
    )
    report = validate_all(registry, ctx, now=AS_OF)
    assert isinstance(report, dict)

    # scan_drift tolerates a domain entry (even SUPPORTED+fresh)
    drift = scan_drift(registry, ctx, now=AS_OF)
    assert drift["scanned"] == 0  # no statistical lessons in registry


def test_p2_1_trader_db_missing_fails_explicitly(env):
    """P2-1: absent trader db is explicit, never a misleading league drop."""
    report = emit_v2_domain_insight_lessons(
        env["registry_root"],
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=None,
        distill_call=lambda p: "{}",
        as_of=AS_OF,
    )
    assert report["drop_reasons"].get("trader_db_required") == 1
    assert "league_outside_domain_or_unavailable" not in report["drop_reasons"]

    report = emit_v2_domain_insight_lessons(
        env["registry_root"],
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["root"] / "nope.db",
        distill_call=lambda p: "{}",
        as_of=AS_OF,
    )
    assert report["drop_reasons"].get("trader_db_unavailable") == 1


def test_p2_1_cli_defaults_trader_db(env, monkeypatch):
    """run_lessons_command resolves the #119 default for --trader-db."""
    # conftest points AUTO_POLYMARKET_DB_PATH at a per-test file:
    # build the markets table there and omit --trader-db entirely.
    from trader.dbpaths import resolve_db_path
    from trader.lessons.cli import run_lessons_command

    trader_db = resolve_db_path()
    trader_db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(trader_db)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS markets "
        "(market_id TEXT PRIMARY KEY, league TEXT)"
    )
    conn.execute("INSERT INTO markets VALUES (?, ?)", (MARKET, "eng.1"))
    conn.commit()
    conn.close()

    report = run_lessons_command(
        action="emit-domain-insight",
        registry_root=str(env["registry_root"]),
        football_db=None,
        ledgers_db=str(env["ledgers"]),
        all_lessons=False,
        now=AS_OF,
        audit=True,
    )
    # the case passed the league gate (would_create, not a drop)
    assert report["drop_reasons"].get("league_outside_domain_or_unavailable") is None
    assert report["drop_reasons"].get("trader_db_unavailable") is None


def test_p2_2_consumption_watermark_drains_budget(env, monkeypatch):
    """P2-2: terminal attributions never burn budget or LLM spawns."""
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    first = _run(env, _llm_ok)
    assert first["created"]

    state_file = env["registry_root"] / "domain-distill-state.json"
    assert state_file.exists()

    spawns = {"n": 0}

    def counting(prompt):
        spawns["n"] += 1
        return _llm_ok(prompt)

    second = _run(env, counting)
    assert spawns["n"] == 0
    assert second["consumed"] == [MARKET]
    assert second["reason"] == "all_consumed"


def test_p2_2_llm_reject_consumed_transients_not(env, monkeypatch):
    """P2-2: llm_reject is terminal; parse failures stay retryable."""
    report = _run(env, lambda p: json.dumps({"reject": "no_pattern"}))
    assert report["drop_reasons"].get("llm_rejected:no_pattern") == 1
    state = json.loads(
        (env["registry_root"] / "domain-distill-state.json").read_text("utf-8")
    )
    assert state["consumed"][MARKET]["outcome"] == "llm_rejected"

    env2 = env  # unparseable output must NOT consume
    env2["registry_root"] = env["root"] / "registry2"
    report = _run(env2, lambda p: "not json")
    assert report["drop_reasons"].get("llm_output_unparseable") == 1
    assert not (env2["registry_root"] / "domain-distill-state.json").exists()


def test_p2_2_audit_never_writes_state_file(env, monkeypatch):
    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]
    report = _run(env, _llm_ok, audit=True)
    assert report["skipped"]
    assert not (env["registry_root"] / "domain-distill-state.json").exists()


def test_p2_3_writer_lock_reentrant_and_cross_process(tmp_path):
    """P2-3: writer_lock serializes processes; mutators nest safely."""
    import subprocess
    import sys
    from pathlib import Path

    registry = LessonRegistry(tmp_path / "reg")
    with registry.writer_lock():
        with registry.writer_lock():  # reentrant: must not deadlock
            pass
    assert (tmp_path / "reg" / ".registry.lock").exists()

    script = """
import sys
from pathlib import Path
from trader.lessons.registry import LessonRegistry
from trader.lessons.seed import seed_lessons

seeds = seed_lessons()
reg = LessonRegistry(Path(sys.argv[1]))
tag = sys.argv[2]
for i in range(10):
    base = seeds[i % len(seeds)]
    # vary min_effect so every probe carries a distinct fingerprint
    hypothesis = base.hypothesis.model_copy(
        update={"min_effect": round(0.01 * (10 * (tag == "b") + i + 1), 4)}
    )
    reg.create_lesson(
        base.model_copy(
            update={
                "lesson_id": f"probe-{tag}-{i}",
                "hypothesis": hypothesis,
            }
        )
    )
"""
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(tmp_path / "reg"), tag],
            cwd=Path(__file__).resolve().parents[2],
        )
        for tag in ("a", "b")
    ]
    for proc in procs:
        assert proc.wait() == 0
    events = LessonRegistry(tmp_path / "reg")._load_events()
    created = [e for e in events if e["event_type"] == "lesson_created"]
    assert len(created) == 20  # both processes' appends survived


def _registry_probe_lesson(tag: str, i: int):
    from trader.lessons.seed import seed_lessons

    base = seed_lessons()[(i + (0 if tag == "a" else 1)) % len(seed_lessons())]
    return base.model_copy(update={"lesson_id": f"probe-{tag}-{i}"})


def _build_supported_chain(env):
    """11 extra draw-outcome markets → one SUPPORTED domain tail."""
    import trader.lessons.domain_distiller as dd

    for i in range(11):
        _add_case(env, f"30000{i}")
    cases, _r = dd.load_distill_cases(
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        max_cases=20,
    )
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
        assert cur is not None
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
                    "statement": "轮换周大轮换方比赛方差收窄，平局出现频率系统性偏高",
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
    assert report["created"], report
    registry = LessonRegistry(env["registry_root"])
    entry = next(
        e
        for e in registry.lesson_entries(now=AS_OF)
        if e["lesson_type"] == "domain_insight" and not e.get("superseded_by")
    )
    assert entry["support_status"] == "supported"
    return entry["lesson_id"]


def test_p2_4_stale_supported_domain_lesson_revalidated(env):
    """P2-4: expired SUPPORTED chain is re-adjudicated by the emit run."""
    lesson_id = _build_supported_chain(env)

    as_of_late = "2027-06-01T21:40:00+00:00"  # > 180d after AS_OF
    # daily lifecycle first: the expired-fresh chain is marked stale
    from trader.lessons.service import scan_staleness

    registry = LessonRegistry(env["registry_root"])
    marked = scan_staleness(registry, now=as_of_late)
    assert lesson_id in marked
    report = emit_v2_domain_insight_lessons(
        env["registry_root"],
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        distill_call=lambda p: "{}",
        as_of=as_of_late,
    )
    assert lesson_id in report["revalidated"]
    registry = LessonRegistry(env["registry_root"])
    entry = next(
        e
        for e in registry.lesson_entries(now=as_of_late)
        if e["lesson_id"] == lesson_id
    )
    assert entry["support_status"] == "supported"
    assert entry["freshness_status"] == "fresh"
    assert not entry["expired"]
    events = registry._load_events()
    assert any(
        e["event_type"] == "lesson_revalidated" and e["lesson_id"] == lesson_id
        for e in events
    )


def test_p1_2_scan_drift_supported_domain_entry_skipped(env):
    """P1-2: scan_drift over a SUPPORTED domain tail: skip, no KeyError."""
    from trader.lessons.service import scan_drift
    from trader.lessons.validators import ValidationContext

    _build_supported_chain(env)
    registry = LessonRegistry(env["registry_root"])
    ctx = ValidationContext(
        football_db=env["root"] / "football.db",
        ledgers_db=env["ledgers"],
        now=AS_OF,
    )
    report = scan_drift(registry, ctx, now=AS_OF)
    assert report["scanned"] == 0


def test_p3_3_supersedes_must_target_live_tail(env):
    """P3-3: registry rejects continuation onto a superseded holder."""
    import trader.lessons.domain_distiller as dd
    from trader.lessons.registry import RegistryError
    from trader.lessons.spec import (
        DomainInsightHypothesis,
        DomainInsightLesson,
    )

    for i in range(2):
        _add_case(env, f"40000{i}")
    cases, _r = dd.load_distill_cases(
        env["ledgers"],
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        max_cases=20,
    )
    refs = {
        c.market_id: (
            c.pre_match_claim_ref,
            c.post_match_claim_ref,
            c.source_reliability,
            c.league,
        )
        for c in cases
    }

    def proposal(cur):
        pre, post, rel, league = refs[cur]
        return DomainInsightHypothesis.model_validate(
            {
                "scenario": {
                    "league": league,
                    "scene": "rotation_heavy_week",
                    "team_profile": None,
                    "participants": ["TeamA", "TeamB"],
                },
                "judgement": {
                    "direction": "draw_risk_underestimated",
                    "statement": "轮换周大轮换方比赛方差收窄，平局出现频率系统性偏高",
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
            }
        )

    registry = LessonRegistry(env["registry_root"])
    from trader.lessons.spec import domain_insight_fingerprint as fp

    markets = list(refs)
    first = DomainInsightLesson(
        lesson_id="didom-t1",
        hypothesis=proposal(markets[0]),
        discovery={"source": "hindsight-attribution", "cutoff": AS_OF},
        origin="hindsight-attribution",
        created_at=AS_OF,
    )
    registry.create_domain_insight_lesson(first)
    second = first.model_copy(
        update={
            "lesson_id": "didom-t2",
            "hypothesis": first.hypothesis.model_copy(
                update={
                    "evidence_chain": (
                        first.hypothesis.evidence_chain[0],
                        proposal(markets[1]).evidence_chain[0],
                    )
                }
            ),
            "supersedes": "didom-t1",
        }
    )
    registry.create_domain_insight_lesson(second)
    registry.supersede_lesson(
        "didom-t1",
        superseded_by="didom-t2",
        reason="evidence_growth",
        evidence={},
        at=AS_OF,
    )
    # same fingerprint continuation must target the LIVE tail
    assert fp(first) == fp(second)
    rogue = first.model_copy(
        update={
            "lesson_id": "didom-t3",
            "supersedes": "didom-t1",  # already superseded
        }
    )
    with pytest.raises(RegistryError, match="already superseded"):
        registry.create_domain_insight_lesson(rogue)
    # targeting the live tail still passes
    ok = first.model_copy(
        update={
            "lesson_id": "didom-t4",
            "supersedes": "didom-t2",
        }
    )
    registry.create_domain_insight_lesson(ok)


def test_p3_5_journal_suppressed_under_pytest_flag(tmp_path, monkeypatch):
    """P3-5: the pytest suppression branch itself is under test."""
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_x::test_y")
    monkeypatch.chdir(tmp_path)
    from trader.lessons.validators import journal_domain_insight_drop

    journal_domain_insight_drop({"event": "domain_insight_drop", "reason": "y"})
    assert not (tmp_path / "logs" / "operation-failures.log").exists()


def test_p3a_registry_rejects_contract_violating_lesson(env):
    """P3-A (R2 review): the registry is the only machine ingest —
    a wordlist-violating lesson passed DIRECTLY to
    create_domain_insight_lesson must fail-closed, not just be
    dropped upstream in the distiller."""
    from trader.lessons.registry import RegistryError
    from trader.lessons.spec import (
        DomainInsightHypothesis,
        DomainInsightValidation,
        DomainJudgement,
        DomainScenario,
        EvidenceChainItem,
    )

    lesson = DomainInsightLesson(
        lesson_id="DI-p3a-001",
        hypothesis=DomainInsightHypothesis(
            scenario=DomainScenario(
                league="ger.1",
                scene="scene_not_in_wordlist",
                participants=("Köln",),
            ),
            judgement=DomainJudgement(
                direction="draw_risk_underestimated",
                statement="词表外场景的陈述",
                confidence_basis="fine_margins",
            ),
            evidence_chain=(
                EvidenceChainItem(
                    market_id=MARKET,
                    pre_match_claim_ref="sha256:pre:abc",
                    post_match_claim_ref="sha256:post:def",
                    source_reliability="official_match_report",
                ),
            ),
            validation=DomainInsightValidation(method="scenario_cohort"),
        ),
        discovery={"source": "test", "cutoff": "2026-01-01T00:00:00Z"},  # type: ignore[arg-type]
        created_at="2026-01-02T00:00:00Z",
    )
    registry = LessonRegistry(env["registry_root"])
    with pytest.raises(RegistryError, match="scene_not_in_wordlist"):
        registry.create_domain_insight_lesson(lesson)
    # fail-closed: nothing was appended
    assert registry.lesson_entries(now=AS_OF) == []


def test_p3b_watermark_save_holds_writer_lock(env, monkeypatch):
    """P3-B (R2 review): the consumption watermark save (read-merge-
    write of domain-distill-state.json) must happen INSIDE the
    registry writer_lock so overlapping runs cannot last-writer-win
    each other's consumption records."""
    from contextlib import contextmanager

    import trader.lessons.domain_distiller as dd

    captured = _capture_case(env, monkeypatch)
    _llm_ok.case = captured  # type: ignore[attr-defined]

    lock_state = {"held": False, "save_inside": None}

    @contextmanager
    def flag_lock(self):
        lock_state["held"] = True
        try:
            yield
        finally:
            lock_state["held"] = False

    monkeypatch.setattr(LessonRegistry, "writer_lock", flag_lock)

    real_save = dd._save_consumed_state

    def probe_save(root, state):
        lock_state["save_inside"] = lock_state["held"]
        return real_save(root, state)

    monkeypatch.setattr(dd, "_save_consumed_state", probe_save)

    report = _run(env, _llm_ok)
    assert report["created"], report
    assert (env["registry_root"] / "domain-distill-state.json").exists()
    assert lock_state["save_inside"] is True
