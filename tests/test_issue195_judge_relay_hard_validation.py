"""Issue #195 regression: judge blind-packet relay hop hard validation.

Production failure pattern this file pins (2026-09-12 #evolve 刷屏事故):

1. The orchestrator LLM corrupted ``blind_packet_md`` while relaying it into
   ``sessions_spawn`` attachments (concatenation / retelling).  PR #194 only
   gated the prepare side; the relay hop had prompt-only defenses.
2. Finalize must now fail-closed (UNJUDGEABLE, no persist, no completion)
   when collected inputs disagree with the authoritative plan: mapping
   fields (case_id/judge_id), relayed ``attachment_md`` (structural gate +
   byte-equality), duplicates, or a tampered plan packet.
3. ``scripts/audit_judge_spawns.py`` must turn the prompt-level "no channel
   delivery / no thread binding / no forbidden tools" contract into an
   auditable fact (report JSON + exit codes).

Production-path style: real subprocess runs against the actual scripts.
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
AUDIT = PROJECT_ROOT / "scripts" / "audit_judge_spawns.py"
PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"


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
        )
        """
    )


def _assessment() -> dict:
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
        "cutoff_at": "2026-08-09T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": evidence,
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",
    }


def _insert_row(db_path: Path, case_id: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES (?, ?, ?, ?, ?)",
        (case_id, "m-1", "t2", "2026-08-09T13:00:00Z",
         json.dumps(_assessment(), ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def _plan_with_one_case(tmp_path: Path) -> tuple[Path, Path]:
    db = tmp_path / "trader.db"
    _make_db(db)
    _insert_row(db, "case-ok")
    bench = tmp_path / "bench"
    r = subprocess.run(
        [sys.executable, str(PREPARE), "--db", str(db),
         "--bench-root", str(bench), "--bootstrap-state"],
        capture_output=True, text=True, cwd=PROJECT_ROOT,
    )
    assert r.returncode == 0, r.stderr
    return bench / "judge-plan.json", bench


def _judge_inputs(plan: dict, case_id: str = "case-ok",
                  with_attachment: bool = True) -> list[dict]:
    entry = plan["cases"][0]
    packets = {s["judge_id"]: s["blind_packet_md"] for s in entry["spawn"]}
    inputs = []
    for jid in entry["judge_ids"]:
        item = {
            "case_id": case_id,
            "judge_id": jid,
            "output": {
                "case_id": case_id,
                "judge_id": jid,
                "label": "CLEAR",
                "confidence": 0.9,
                "material_evidence_ids": ["evidence-0-club"],
                "rationale": "solid",
            },
            "provenance": {
                "session_key": f"agent:polymarket-{jid}:subagent:s-1",
                "run_id": f"run-{jid}",
                "model": "test-model",
            },
        }
        if with_attachment:
            item["attachment_md"] = packets[jid]
        inputs.append(item)
    return inputs


def _run_finalize(
    plan: Path, inputs: list[dict], bench: Path
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(FINALIZE), "--plan", str(plan),
         "--bench-root", str(bench)],
        input=json.dumps(inputs, ensure_ascii=False),
        capture_output=True, text=True, cwd=PROJECT_ROOT,
    )


def _completed(bench: Path) -> bool:
    state = bench / "adjudication-state.json"
    if not state.exists():
        return False
    return "case-ok_v1" in json.loads(state.read_text(encoding="utf-8"))


# --- relay hop: verbatim attachment passes + silver persisted ----------------


def test_finalize_verbatim_attachment_persists_silver(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    result = _run_finalize(plan_path, _judge_inputs(plan), bench)
    assert result.returncode == 0, result.stderr
    bundle = json.loads(result.stdout)
    assert len(bundle["evolve_silver_lines"]) == 1
    assert _completed(bench)


# --- relay hop: corrupted attachment → UNJUDGEABLE fail-closed --------------


def test_finalize_fail_closed_on_concatenated_attachment(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan)
    # The 2026-09-12 incident shape: packet spliced onto itself.
    inputs[0]["attachment_md"] = inputs[0]["attachment_md"] + inputs[0]["attachment_md"]
    result = _run_finalize(plan_path, inputs, bench)
    assert result.returncode == 0  # eval FAIL != cron failure
    assert "UNJUDGEABLE_COLLECTED_INPUT" in result.stderr
    bundle = json.loads(result.stdout)
    assert bundle["evolve_silver_lines"] == []
    assert not (bench / "silver" / "case-ok_v1.json").exists()
    assert not _completed(bench)  # never completed, stays retryable


def test_finalize_fail_closed_on_retold_attachment(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan)
    # LLM "summary/retelling" instead of verbatim relay: structurally valid
    # (single header, right fields) but NOT byte-identical to the plan.
    md = inputs[1]["attachment_md"]
    inputs[1]["attachment_md"] = md + "\n(LLM note: packet relayed)\n"
    result = _run_finalize(plan_path, inputs, bench)
    assert "ATTACHMENT_MISMATCH" in result.stderr
    assert "UNJUDGEABLE_COLLECTED_INPUT" in result.stderr
    assert not _completed(bench)


def test_finalize_fail_closed_on_truncated_attachment(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan)
    inputs[0]["attachment_md"] = inputs[0]["attachment_md"][:200]
    result = _run_finalize(plan_path, inputs, bench)
    assert "UNJUDGEABLE_COLLECTED_INPUT" in result.stderr
    assert not _completed(bench)


# --- mapping fields: wrong case/judge id → fail-closed ----------------------


def test_finalize_fail_closed_on_wrong_judge_id_mapping(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan, with_attachment=False)
    inputs[1]["judge_id"] = "judge-c"  # not in plan judge_ids
    result = _run_finalize(plan_path, inputs, bench)
    # judge-b now missing → retryable missing-output path is ALSO acceptable,
    # but the rogue mapping must never reach adjudication.
    assert not _completed(bench)
    assert bundle_has_no_silver(result)


def bundle_has_no_silver(result: subprocess.CompletedProcess) -> bool:
    bundle = json.loads(result.stdout)
    return bundle["evolve_silver_lines"] == []


def test_finalize_fail_closed_on_case_id_mismatch(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan, case_id="case-ok")
    inputs[0]["case_id"] = "case-other"
    inputs[0]["output"]["case_id"] = "case-other"
    result = _run_finalize(plan_path, inputs, bench)
    assert not _completed(bench)
    assert bundle_has_no_silver(result)


def test_finalize_fail_closed_on_duplicate_judge_input(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan)
    inputs.append(json.loads(json.dumps(inputs[0])))  # dup judge-a
    result = _run_finalize(plan_path, inputs, bench)
    assert "duplicate collected input" in result.stderr
    assert not _completed(bench)


# --- defense-in-depth: tampered plan packet → fail-closed -------------------


def test_finalize_fail_closed_on_tampered_plan_packet(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    inputs = _judge_inputs(plan)
    spawn0 = plan["cases"][0]["spawn"][0]
    spawn0["blind_packet_md"] += spawn0["blind_packet_md"]
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    result = _run_finalize(plan_path, inputs, bench)
    assert "UNJUDGEABLE_PACKET_INTEGRITY" in result.stderr
    assert not _completed(bench)


# --- backward compat: no attachment_md → mapping-only verification ----------


def test_finalize_without_attachment_md_still_works(tmp_path: Path) -> None:
    plan_path, bench = _plan_with_one_case(tmp_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    result = _run_finalize(
        plan_path, _judge_inputs(plan, with_attachment=False), bench)
    assert result.returncode == 0, result.stderr
    bundle = json.loads(result.stdout)
    assert len(bundle["evolve_silver_lines"]) == 1
    assert _completed(bench)


# --- prompt contract: attachment relay + audit CLI pinned -------------------


def test_prompt_pins_attachment_relay_contract() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "attachment_md" in prompt
    assert "逐字节" in prompt
    assert "scripts/audit_judge_spawns.py" in prompt
    assert "--since-hours 48" in prompt


# --- spawn audit: channel/thread/tool violations become auditable facts -----


def _write_session(
    sessions_dir: Path, name: str, session_key: str,
    tool_blocks: list[dict] | None = None,
) -> None:
    sessions_dir.mkdir(parents=True, exist_ok=True)
    lines = [{"type": "session", "sessionKey": session_key}]
    for block in tool_blocks or []:
        lines.append({
            "type": "message",
            "message": {"role": "assistant", "content": [block]},
        })
    (sessions_dir / name).write_text(
        "\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def _run_audit(
    state_dir: Path, report_out: Path, **kw: str
) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(AUDIT), "--state-dir", str(state_dir),
           "--report-out", str(report_out), "--since-hours", "0"]
    for k, v in kw.items():
        cmd += [f"--{k.replace('_', '-')}", v]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=PROJECT_ROOT)


def test_audit_passes_clean_subagent_sessions(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-a" / "sessions",
        "sess-a1.jsonl",
        "agent:polymarket-judge-a:subagent:11111111-1111-1111-1111-111111111111",
    )
    report = tmp_path / "report.json"
    result = _run_audit(state, report)
    assert result.returncode == 0, result.stderr
    assert "AUDIT: sessions=1 passed=1 violations=0" in result.stdout
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["summary"]["all_pass"] is True
    assert data["sessions"][0]["checks"]["no_channel_binding"] is True


def test_audit_flags_thread_bound_session(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-a" / "sessions",
        "sess-topic-123456.jsonl",
        "agent:polymarket-judge-a:subagent:1111",
    )
    result = _run_audit(state, tmp_path / "r.json")
    assert result.returncode == 2
    assert "THREAD_BOUND" in result.stdout


def test_audit_flags_channel_bound_session_key(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-b" / "sessions",
        "sess-b1.jsonl",
        "agent:polymarket-judge-b:discord:channel:1536535757907566652",
    )
    result = _run_audit(state, tmp_path / "r.json")
    assert result.returncode == 2
    assert "CHANNEL_BOUND" in result.stdout


def test_audit_flags_channel_delivery_from_judge_session(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-a" / "sessions",
        "sess-a2.jsonl",
        "agent:polymarket-judge-a:subagent:2222",
        tool_blocks=[{
            "type": "toolCall", "name": "message",
            "arguments": {"action": "send", "channel": "discord",
                          "target": "1536535757907566652", "text": "leak"},
        }],
    )
    result = _run_audit(state, tmp_path / "r.json")
    assert result.returncode == 2
    assert "CHANNEL_DELIVERY" in result.stdout


def test_audit_flags_forbidden_tool_usage(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-b" / "sessions",
        "sess-b3.jsonl",
        "agent:polymarket-judge-b:subagent:3333",
        tool_blocks=[{
            "type": "toolCall", "name": "web_search",
            "arguments": {"query": "final score"},
        }],
    )
    result = _run_audit(state, tmp_path / "r.json")
    assert result.returncode == 2
    assert "FORBIDDEN_TOOLS" in result.stdout


def test_audit_flags_forbidden_tools_in_gateway_config(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _write_session(
        state / "agents" / "polymarket-judge-a" / "sessions",
        "sess-a3.jsonl",
        "agent:polymarket-judge-a:subagent:4444",
    )
    (state / "openclaw.json").write_text(json.dumps({
        "agents": {"entries": {
            "polymarket-judge-a": {"tools": {"allow": ["message", "web_search"]}},
            "polymarket-judge-b": {"tools": {"allow": ["message"]}},
        }}
    }), encoding="utf-8")
    result = _run_audit(state, tmp_path / "r.json")
    assert result.returncode == 2
    assert "tools.allow contains web_search" in result.stdout


def test_audit_noop_when_no_sessions(tmp_path: Path) -> None:
    (tmp_path / "empty-state").mkdir()
    result = _run_audit(tmp_path / "empty-state", tmp_path / "r.json")
    assert result.returncode == 0
    assert "NOOP" in result.stdout
