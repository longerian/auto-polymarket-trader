"""Issue #142 P1-D regression: deterministic Step 5b prepare → spawn →
finalize adapter.

Production failure patterns this file pins:

1. 0-byte / empty blind packet reaching a judge spawn → prepare must emit
   only non-empty packets or classify the case UNJUDGEABLE (fail-closed a2).
2. Ad-hoc heredoc / `python -c` / `ls|grep` orchestration by the LLM → the
   sidecar prompt must forbid it and must route mechanics through the two
   CLIs (prepare/finalize).
3. Malformed judge output → finalize rejects (validation error), case stays
   retryable, never marked completed.
4. Completion marking requires a case_hash (PR #166 guard) — plan entries
   without a hash are refused.
5. Determinism: same DB + same state → byte-identical plan.

Production-path style (same as tests/test_issue136_trace_batch_adapter.py):
CLI behavior is exercised via real subprocess runs against the actual
scripts (no mocks), and prompt contracts are pinned against the real file.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PREPARE = PROJECT_ROOT / "scripts" / "prepare_dual_judge.py"
FINALIZE = PROJECT_ROOT / "scripts" / "finalize_dual_judge.py"
PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"
RUN2_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"  # issue #226 方案 B（#240）：finalize/audit/投递拆到 Run 2


def _make_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE research_runs (
          id TEXT PRIMARY KEY,
          market_id TEXT NOT NULL,
          phase TEXT NOT NULL,
          created_at TEXT NOT NULL,
          assessment_json TEXT NOT NULL
        );
        """
    )


def _assessment(evidence: list[dict] | None = None, cutoff: str | None = None) -> dict:
    if evidence is None:
        evidence = [
            {
                "claim": "Home starter available",
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "Away suspension confirmed",
                "source_url": "https://league.example/b",
                "source_name": "League",
                "published_at": "2026-08-08T12:00:00Z",
            },
            {
                "claim": "Home team in good form",
                "source_url": "https://stats.example/form",
                "source_name": "Stats",
                "published_at": "2026-08-08T18:00:00Z",
            },
        ]
    return {
        "cutoff_at": cutoff or "2026-08-09T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": evidence,
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",  # hindsight — must never reach the packet
    }


def _insert_row(db_path: Path, case_id: str, assessment: dict, market_id: str = "m-1") -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (case_id, market_id, "t2", "2026-08-09T13:00:00Z",
         json.dumps(assessment, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def _run_prepare(db: Path, bench: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable, str(PREPARE),
            "--db", str(db),
            "--bench-root", str(bench),
            "--bootstrap-state",
        ],
        capture_output=True, text=True, cwd=PROJECT_ROOT,
    )


def _evidence_ids(entry: dict) -> list[str]:
    return entry["evidence_ids"]


# --- prepare: happy path emits non-empty blind packets + deterministic plan --


def test_prepare_emits_nonempty_blind_packets_and_spawn_entries(tmp_path: Path) -> None:
    db = tmp_path / "trader.db"
    _make_db(db)
    _insert_row(db, "case-ok", _assessment())
    bench = tmp_path / "bench"
    result = _run_prepare(db, bench)
    assert result.returncode == 0, result.stderr
    plan = json.loads((bench / "judge-plan.json").read_text(encoding="utf-8"))
    assert plan["counts"] == {"ready": 1, "unjudgeable": 0}
    entry = plan["cases"][0]
    assert entry["case_id"] == "case-ok"
    assert entry["case_hash"] and entry["case_hash"].startswith("sha256:")
    assert entry["judge_ids"] == ["judge-a", "judge-b"]
    spawn = entry["spawn"]
    assert [s["judge_id"] for s in spawn] == ["judge-a", "judge-b"]
    assert [s["agent_id"] for s in spawn] == ["polymarket-judge-a", "polymarket-judge-b"]
    for s in spawn:
        md = s["blind_packet_md"]
        assert md.strip()  # never a 0-byte packet
        assert "evidence-0" in md
        # Issue #432 (review P1): long-slug full_id must NOT leak into the
        # judge prompt — it is the truncation-inducing environment factor.
        assert "evidence-0-club" not in md
        assert "final_score" not in md  # hindsight stripped
        assert "attachment_name" not in s  # removed (Issue #218): attachments channel forbidden
        assert s["spawn_task_text"] and md in s["spawn_task_text"]
        assert s["expected_output_path"] == (
            f"judges/case-ok_{s['judge_id']}_v1.json"
        )
    assert _evidence_ids(entry) == [
        "evidence-0", "evidence-1", "evidence-2",
    ]


def test_prepare_plan_is_deterministic_same_db_same_plan(tmp_path: Path) -> None:
    db = tmp_path / "trader.db"
    _make_db(db)
    _insert_row(db, "case-a", _assessment())
    _insert_row(db, "case-b", _assessment())
    bench1, bench2 = tmp_path / "bench1", tmp_path / "bench2"
    r1 = _run_prepare(db, bench1)
    r2 = _run_prepare(db, bench2)
    assert r1.returncode == 0 and r2.returncode == 0
    p1 = (bench1 / "judge-plan.json").read_text(encoding="utf-8")
    p2 = (bench2 / "judge-plan.json").read_text(encoding="utf-8")
    assert p1 == p2  # byte-identical: no timestamps inside the plan


# --- prepare: empty retained evidence → fail-closed UNJUDGEABLE, no spawn ----


def test_prepare_zero_retained_evidence_is_unjudgeable_no_spawn(tmp_path: Path) -> None:
    db = tmp_path / "trader.db"
    _make_db(db)
    # All evidence post-cutoff → blind packet retains nothing.
    post_cutoff = [
        {
            "claim": "Late info",
            "source_url": "https://late.example/x",
            "source_name": "Late",
            "published_at": "2026-08-09T23:00:00Z",
        },
        {
            "claim": "Later info",
            "source_url": "https://later.example/y",
            "source_name": "Later",
            "published_at": "2026-08-10T01:00:00Z",
        },
    ]
    _insert_row(db, "case-empty", _assessment(evidence=post_cutoff))
    bench = tmp_path / "bench"
    result = _run_prepare(db, bench)
    assert result.returncode == 0, result.stderr
    plan = json.loads((bench / "judge-plan.json").read_text(encoding="utf-8"))
    assert plan["counts"]["ready"] == 0
    assert plan["counts"]["unjudgeable"] == 1
    assert plan["cases"] == []  # no spawn entry ever for an empty packet
    assert plan["unjudgeable"][0]["case_id"] == "case-empty"
    assert "UNJUDGEABLE" in plan["unjudgeable"][0]["reason"]


def test_prepare_no_cases_is_noop_exit_zero(tmp_path: Path) -> None:
    db = tmp_path / "trader.db"
    _make_db(db)
    bench = tmp_path / "bench"
    result = _run_prepare(db, bench)
    assert result.returncode == 0
    assert "NOOP" in result.stdout
    plan = json.loads((bench / "judge-plan.json").read_text(encoding="utf-8"))
    assert plan["counts"] == {"ready": 0, "unjudgeable": 0}


def test_prepare_completed_case_suppressed_by_state(tmp_path: Path) -> None:
    db = tmp_path / "trader.db"
    _make_db(db)
    _insert_row(db, "case-done", _assessment())
    bench = tmp_path / "bench"
    first = _run_prepare(db, bench)
    assert first.returncode == 0
    plan = json.loads((bench / "judge-plan.json").read_text(encoding="utf-8"))
    entry = plan["cases"][0]
    # Simulate a completed case in adjudication state with matching hash.
    state = bench / "adjudication-state.json"
    state.write_text(
        json.dumps({
            f"case-done_v{entry['template_version']}": {
                "completed": True,
                "all_succeeded": True,
                "case_hash": entry["case_hash"],
            }
        }),
        encoding="utf-8",
    )
    second = subprocess.run(
        [sys.executable, str(PREPARE), "--db", str(db), "--bench-root", str(bench)],
        capture_output=True, text=True, cwd=PROJECT_ROOT,
    )
    assert second.returncode == 0
    plan2 = json.loads((bench / "judge-plan.json").read_text(encoding="utf-8"))
    assert plan2["cases"] == []


# --- finalize helpers --------------------------------------------------------


def _plan_with_one_case(tmp_path: Path) -> tuple[Path, Path]:
    db = tmp_path / "trader.db"
    _make_db(db)
    _insert_row(db, "case-ok", _assessment())
    bench = tmp_path / "bench"
    r = _run_prepare(db, bench)
    assert r.returncode == 0, r.stderr
    return bench / "judge-plan.json", bench


def _judge_inputs(case_id: str, judge_ids=("judge-a", "judge-b"),
                  packet_digest: str | None = None) -> list[dict]:
    inputs = []
    for i, jid in enumerate(judge_ids):
        out = {
            "case_id": case_id,
            "judge_id": jid,
            "label": "CLEAR",
            "confidence": 0.9,
            "material_evidence_ids": ["evidence-0-club"],  # legacy form still accepted (#432)
            "rationale": "solid",
        }
        if packet_digest is not None:
            # Issue #195: judges echo the packet digest embedded in the
            # blind packet they received.
            out["packet_digest"] = packet_digest
        inputs.append({
            "case_id": case_id,
            "judge_id": jid,
            "output": out,
            "provenance": {
                "session_key": f"sess-{jid}",
                "run_id": f"run-{jid}",
                "model": "test-model",
            },
        })
    return inputs


def _plan_digest(plan: Path) -> str:
    """Extract the packet digest from a prepare-emitted plan (Issue #195)."""
    plan_data = json.loads(plan.read_text(encoding="utf-8"))
    for spawn in plan_data["cases"][0]["spawn"]:
        for line in spawn["blind_packet_md"].splitlines():
            if line.strip().startswith("**Packet Digest:**"):
                return line.strip().split("**Packet Digest:**", 1)[1].strip()
    raise AssertionError("plan blind_packet_md lacks a Packet Digest line")


def _run_finalize(plan: Path, inputs_path: Path | None, bench: Path,
                  payload: str | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(FINALIZE), "--plan", str(plan), "--bench-root", str(bench)]
    if inputs_path is not None:
        cmd += ["--inputs", str(inputs_path)]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_ROOT,
                              input=payload or "")
    return subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_ROOT,
                          input=payload or "")


def _run_finalize_json(plan: Path, inputs: list[dict], bench: Path,
                       mutate_plan=None) -> subprocess.CompletedProcess:
    payload = json.dumps(inputs, ensure_ascii=False)
    if mutate_plan is not None:
        plan_data = json.loads(plan.read_text(encoding="utf-8"))
        plan_data = mutate_plan(plan_data)
        plan = plan.with_name("plan-mutated.json")
        plan.write_text(json.dumps(plan_data, ensure_ascii=False), encoding="utf-8")
    return _run_finalize(plan, None, bench, payload=payload)


# --- finalize: happy path → silver persisted, completed with hash ------------


def test_finalize_persists_silver_and_marks_completed_with_hash(tmp_path: Path) -> None:
    plan, bench = _plan_with_one_case(tmp_path)
    result = _run_finalize_json(plan, _judge_inputs("case-ok", packet_digest=_plan_digest(plan)), bench)
    assert result.returncode == 0, result.stderr
    bundle = json.loads(result.stdout)
    assert bundle["send_evolve"] is True
    assert len(bundle["evolve_silver_lines"]) == 1
    assert "rationale" not in result.stdout  # composer boundary: no raw payloads
    # Judge files persisted deterministically.
    judges = sorted(p.name for p in (bench / "judges").glob("case-ok_*"))
    assert judges == [
        "case-ok_judge-a_v1.json", "case-ok_judge-b_v1.json",
    ]
    # Silver artifact + completion state with case hash.
    assert (bench / "silver" / "case-ok_v1.json").exists()
    state = json.loads(
        (bench / "adjudication-state.json").read_text(encoding="utf-8")
    )
    entry = state["case-ok_v1"]
    assert entry["completed"] is True
    assert entry["all_succeeded"] is True
    assert entry["case_hash"].startswith("sha256:")


def test_finalize_delivery_is_composer_rendered_not_raw_json(tmp_path: Path) -> None:
    plan, bench = _plan_with_one_case(tmp_path)
    result = _run_finalize_json(plan, _judge_inputs("case-ok", packet_digest=_plan_digest(plan)), bench)
    bundle = json.loads(result.stdout)
    silver_line = bundle["evolve_silver_lines"][0]
    assert "case-ok" in silver_line
    assert "judge-a:CLEAR 0.90" in silver_line and "judge-b:CLEAR 0.90" in silver_line
    assert "```json" not in silver_line
    assert "material_evidence_ids" not in silver_line


# --- finalize: malformed judge output → rejected, retryable, not completed ----


def test_finalize_rejects_malformed_judge_output(tmp_path: Path) -> None:
    plan, bench = _plan_with_one_case(tmp_path)
    inputs = _judge_inputs("case-ok", packet_digest=_plan_digest(plan))
    inputs[1]["output"]["label"] = "MAYBE"  # invalid label
    result = _run_finalize_json(plan, inputs, bench)
    assert result.returncode == 0, result.stderr  # best-effort, not a crash
    bundle = json.loads(result.stdout)
    assert bundle["evolve_silver_lines"] == []
    assert len(bundle["evolve_error_lines"]) == 1
    # NOT marked completed — stays retryable.
    state_path = bench / "adjudication-state.json"
    assert not state_path.exists() or "case-ok_v1" not in json.loads(
        state_path.read_text(encoding="utf-8")
    )


def test_finalize_missing_judge_output_keeps_case_retryable(tmp_path: Path) -> None:
    plan, bench = _plan_with_one_case(tmp_path)
    inputs = _judge_inputs("case-ok")[:1]  # only judge-a collected
    result = _run_finalize_json(plan, inputs, bench)
    assert result.returncode == 0
    assert "missing judge output" in result.stderr
    bundle = json.loads(result.stdout)
    assert bundle["evolve_silver_lines"] == []
    state_path = bench / "adjudication-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    assert "case-ok_v1" not in state


# --- finalize: no case_hash → completion refused (PR #166 guard) -------------


def test_finalize_refuses_completion_without_case_hash(tmp_path: Path) -> None:
    plan, bench = _plan_with_one_case(tmp_path)

    def strip_hash(plan_data: dict) -> dict:
        plan_data["cases"][0]["case_hash"] = None
        return plan_data

    result = _run_finalize_json(
        plan, _judge_inputs("case-ok", packet_digest=_plan_digest(plan)), bench, mutate_plan=strip_hash
    )
    assert result.returncode == 0  # best-effort
    assert "completion refused" in result.stderr
    assert "case_hash" in result.stderr
    state_path = bench / "adjudication-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    assert state.get("case-ok_v1") is None  # never completed without a hash


# --- prompt: D4 defense-in-depth prohibitions -------------------------------


def test_prompt_pins_prepare_finalize_clis() -> None:
    """Issue #226 方案 B 拆分后的 CLI 契约归属：prepare（Run 1）与
    finalize（Run 2）分属两个 prompt，但均以 --plan 为唯一输入；编排器
    在两个 run 中都不再 inline 调用 discovery。"""
    run1 = PROMPT.read_text(encoding="utf-8")
    assert "scripts/prepare_dual_judge.py" in run1
    assert "--plan data/research-bench/judge-plan.json" in run1

    run2 = RUN2_PROMPT.read_text(encoding="utf-8")
    assert "scripts/finalize_dual_judge.py" in run2
    assert "--plan data/research-bench/judge-plan.json" in run2

    # The orchestrator no longer invokes discovery inline (either run).
    assert "python scripts/discover_judge_cases.py --db" not in run1
    assert "python scripts/discover_judge_cases.py --db" not in run2


def test_prompt_forbids_jq_and_chained_exec_self_inspection() -> None:
    """Issue #226 (2026-09-14): orchestrator jq-parsed judge-plan.json via a
    semicolon-chained exec; the failure escalated to a whole-run error and
    killed spawn/finalize/audit. Both runs must ban the whole class."""
    run1 = PROMPT.read_text(encoding="utf-8")
    assert "禁止用 `jq`" in run1
    assert "禁止 jq 及任何 shell JSON 解析自查" in run1
    assert "只能使用 OpenClaw 的 `read` 工具逐字读取" in run1
    assert "禁止串链 exec" in run1
    assert "exec 失败不得升级为 run error" in run1
    assert "每条 exec 只运行**单个**命令" in run1

    run2 = RUN2_PROMPT.read_text(encoding="utf-8")
    # Run 2 同源禁令（措辞适配 collect/finalize 域）：shell JSON 解析自查、
    # 串链 exec、失败升级全禁止。
    assert "禁止 jq 及任何 shell JSON 解析自查" in run2
    assert "只能用 OpenClaw 的" in run2 and "`read` 工具" in run2
    assert "禁止经 exec 间接读取或解析" in run2
    assert "禁止串链 exec" in run2
    assert "每条 exec 只运行**单个**命令" in run2
    assert "exec 失败不得升级为 run error" in run2


def test_prompt_forbids_ad_hoc_orchestration() -> None:
    """D4 wording: python -c, heredoc, ls|grep, shell reimplementation.

    Issue #226 方案 B 拆分后，原句“禁止用 shell 重实现
    discovery/materialization/adjudication”按失败域拆为两半：Run 1 禁
    discovery/materialization（prepare+spawn），Run 2 禁
    collection/adjudication（collect+finalize）——合计语义不变，不放松。"""
    run1 = PROMPT.read_text(encoding="utf-8")
    # D4 wording: python -c, heredoc, ls|grep, shell reimplementation.
    assert "禁止 `python -c`" in run1
    assert "heredoc" in run1
    assert "ls|grep" in run1
    assert "禁止用 shell 重实现 discovery/materialization" in run1

    run2 = RUN2_PROMPT.read_text(encoding="utf-8")
    assert "禁止 `python -c`" in run2
    assert "禁止用 shell 重实现 collection/adjudication" in run2


def test_prompt_keeps_b2_inline_attachment_contract() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    # Issue #218 (2026-09-13) revision: blind packets travel ONLY as inline
    # task text (spawn_task_text verbatim); the sessions_spawn attachments
    # parameter is FORBIDDEN (it degrades to a disk path reference that
    # no-tool judges cannot read).
    assert "禁止使用 `sessions_spawn` 的 `attachments` 参数" in prompt
    assert "禁止任何其它磁盘路径中转" in prompt
    assert "spawn_task_text" in prompt
    assert "逐字复制" in prompt
    assert ".openclaw/attachments/" in prompt


# ===========================================================================
# Review P1 regression: plan must not leak hindsight/post-cutoff case data
# ===========================================================================

class TestPlanPrivacySplit:
    def test_plan_has_no_case_field_or_hindsight_markers(self, tmp_path: Path) -> None:
        db = tmp_path / "trader.db"
        _make_db(db)
        assessment = _assessment()
        # Hindsight + post-cutoff context that the plan must never carry.
        assessment["final_score"] = "home"
        assessment["evidence"].append({
            "claim": "post-cutoff info", "source_url": "https://example.com/late",
            "source_name": "Late", "published_at": "2099-01-01T00:00:00Z",
            "supports": "away",
        })
        _insert_row(db, "case-priv", assessment)
        bench = tmp_path / "bench"
        result = _run_prepare(db, bench)
        assert result.returncode == 0, result.stderr
        plan_text = (bench / "judge-plan.json").read_text(encoding="utf-8")
        plan = json.loads(plan_text)
        entry = plan["cases"][0]
        assert "case" not in entry, "plan entry must not embed the case payload"
        assert "final_score" not in plan_text, "plan must not leak hindsight fields"
        assert "post-cutoff info" not in plan_text, (
            "plan must not leak post-cutoff evidence")

    def test_private_cases_file_exists_restricted_and_carries_case(
        self, tmp_path: Path,
    ) -> None:
        db = tmp_path / "trader.db"
        _make_db(db)
        _insert_row(db, "case-priv", _assessment())
        bench = tmp_path / "bench"
        result = _run_prepare(db, bench)
        assert result.returncode == 0, result.stderr
        cases_path = bench / "judge-cases-private.json"
        assert cases_path.exists(), "prepare must write the private cases file"
        assert (cases_path.stat().st_mode & 0o777) == 0o600
        cases = json.loads(cases_path.read_text(encoding="utf-8"))
        assert "case-priv" in cases and cases["case-priv"]["case_id"] == "case-priv"

    def test_finalize_missing_private_cases_file_fails_loud(self, tmp_path: Path) -> None:
        db = tmp_path / "trader.db"
        _make_db(db)
        _insert_row(db, "case-nocases", _assessment())
        bench = tmp_path / "bench"
        assert _run_prepare(db, bench).returncode == 0
        (bench / "judge-cases-private.json").unlink()
        plan = bench / "judge-plan.json"
        inputs = bench / "inputs.json"
        inputs.write_text(json.dumps(_judge_inputs("case-nocases")), encoding="utf-8")
        result = _run_finalize(plan, inputs, bench)
        assert result.returncode == 2, "missing private cases file must fail loud"

    def test_finalize_missing_case_payload_is_retryable_not_fatal(
        self, tmp_path: Path,
    ) -> None:
        db = tmp_path / "trader.db"
        _make_db(db)
        _insert_row(db, "case-x", _assessment())
        _insert_row(db, "case-y", _assessment())
        bench = tmp_path / "bench"
        assert _run_prepare(db, bench).returncode == 0
        # Drop one case from the private file (simulates stale prepare)
        cases = json.loads((bench / "judge-cases-private.json").read_text(encoding="utf-8"))
        cases.pop("case-y")
        (bench / "judge-cases-private.json").write_text(
            json.dumps(cases), encoding="utf-8")
        plan = bench / "judge-plan.json"
        inputs = bench / "inputs.json"
        inputs.write_text(
            json.dumps(
                _judge_inputs("case-x", packet_digest=_plan_digest(plan))
                + _judge_inputs("case-y", packet_digest=_plan_digest(plan))
            ),
            encoding="utf-8")
        result = _run_finalize(plan, inputs, bench)
        assert result.returncode == 0, "one missing payload must not kill the batch"
        assert "missing private case payload" in result.stderr
