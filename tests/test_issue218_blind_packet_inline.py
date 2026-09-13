"""Issue #218 regression: blind packet must travel ONLY as inline text in
the judge spawn task message (never via sessions_spawn attachments).

Production failure (2026-09-13 21:41 #evolve leak): OpenClaw
``sessions_spawn``'s ``attachments`` parameter materializes the payload as
a file under ``.openclaw/attachments/<uuid>/`` and injects a PATH
reference into the spawned session — the content is not inlined.  Judge
agents' tools policy forbids read/exec, so the judge could not read the
packet, degenerated into tool-call retry loops, and the transcript (plus
orchestrator context) leaked into the delivery channel.

This file pins:

1. ``prepare_dual_judge`` emits a deterministic ``spawn_task_text`` per
   judge spawn entry that fully inlines the blind packet (digest anchor,
   evidence, output template) and contains no disk paths.
2. The sidecar prompt's b2 contract forbids the attachments parameter and
   mandates verbatim ``spawn_task_text`` relay.
3. ``audit_judge_spawns`` FAILs trajectories whose task message carries a
   ``.openclaw/attachments/`` path without the inline packet body, and
   PASSes inline-delivery trajectories.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.audit_judge_spawns import audit_collected_inputs  # noqa: E402
from scripts.prepare_dual_judge import (  # noqa: E402
    build_judge_task_plan,
    build_spawn_task_text,
)
from trader.dual_judge import extract_packet_digest  # noqa: E402
from trader.dual_judge import format_blind_packet_for_prompt  # noqa: E402

PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"


# ---------------------------------------------------------------------------
# helpers (mirrors tests/test_issue142_p1d_step5b_adapter.py fixtures)
# ---------------------------------------------------------------------------

def _assessment() -> dict:
    return {
        "cutoff_at": "2026-08-09T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": [
            {
                "claim": "Home starter available",
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-08-09T08:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",  # hindsight — must never reach the packet
    }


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
    conn.execute(
        "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
        "VALUES (?, ?, ?, ?, ?)",
        ("case-218", "m-1", "t2", "2026-08-09T13:00:00Z",
         json.dumps(_assessment(), ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def _build_plan(tmp_path: Path):
    db = tmp_path / "trader.db"
    _make_db(db)
    bench = tmp_path / "bench"
    plan, _private = build_judge_task_plan(db, bench, bootstrap_state=True)
    return plan


def _write_trajectory(root: Path, agent: str, session_id: str, task_text: str):
    d = root / agent / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    events = [
        {"type": "session.started",
         "sessionKey": f"agent:{agent}:subagent:{session_id}", "data": {}},
        {"type": "user_message", "data": {"text": task_text}},
        {"type": "session.ended", "data": {"status": "success"}},
    ]
    (d / ("trace-" + session_id[:8] + ".trajectory.jsonl")).write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# 1. prepare: spawn_task_text fully inlines the packet
# ---------------------------------------------------------------------------

class TestSpawnTaskText:
    def test_plan_entries_carry_spawn_task_text(self, tmp_path):
        plan = _build_plan(tmp_path)
        assert plan["counts"]["ready"] == 1
        for spawn in plan["cases"][0]["spawn"]:
            assert isinstance(spawn.get("spawn_task_text"), str)
            assert spawn["spawn_task_text"].strip()

    def test_spawn_task_text_inlines_full_packet_and_digest(self, tmp_path):
        plan = _build_plan(tmp_path)
        for spawn in plan["cases"][0]["spawn"]:
            text = spawn["spawn_task_text"]
            # Full blind packet body inlined verbatim
            assert spawn["blind_packet_md"] in text
            # Digest anchor present and echoed in the tail requirement
            digest = extract_packet_digest(spawn["blind_packet_md"])
            assert digest is not None
            assert f"**Packet Digest:** {digest}" in text
            assert digest in text.rsplit("--- END BLIND PACKET ---", 1)[-1]
            # Output JSON template + echo requirement present
            assert '"packet_digest"' in text
            assert "case_id" in text and "judge_id" in text

    def test_spawn_task_text_contains_no_disk_or_attachment_paths(self, tmp_path):
        plan = _build_plan(tmp_path)
        for spawn in plan["cases"][0]["spawn"]:
            assert ".openclaw/attachments/" not in spawn["spawn_task_text"]
            assert "/tmp/" not in spawn["spawn_task_text"]

    def test_spawn_task_text_deterministic(self):
        case = {
            "id": "case-x",
            "market_id": "m-1",
            "assessment": _assessment(),
        }
        md = format_blind_packet_for_prompt(case, "2026-08-09T12:00:00Z", "judge-a")
        a = build_spawn_task_text(
            judge_id="judge-a", agent_id="polymarket-judge-a", blind_packet_md=md
        )
        b = build_spawn_task_text(
            judge_id="judge-a", agent_id="polymarket-judge-a", blind_packet_md=md
        )
        assert a == b


# ---------------------------------------------------------------------------
# 2. prompt b2 contract: inline-only, attachments forbidden
# ---------------------------------------------------------------------------

class TestPromptContract:
    def test_b2_forbids_attachments_parameter(self):
        prompt = PROMPT.read_text(encoding="utf-8")
        b2 = prompt[prompt.index("b2. **Blind packet"):prompt.index("a2. **零保留")]
        assert "禁止使用 `sessions_spawn` 的 `attachments` 参数" in b2
        assert ".openclaw/attachments/" in b2
        assert "2026-09-13" in b2  # incident root cause documented

    def test_b2_mandates_verbatim_spawn_task_text(self):
        prompt = PROMPT.read_text(encoding="utf-8")
        b2 = prompt[prompt.index("b2. **Blind packet"):prompt.index("a2. **零保留")]
        assert "spawn_task_text" in b2
        assert "逐字复制" in b2
        assert "禁止自行拼装" in b2


# ---------------------------------------------------------------------------
# 3. audit: attachment-path delivery FAIL, inline PASS
# ---------------------------------------------------------------------------

class TestAuditAttachmentDelivery:
    def test_attachment_path_task_message_fails(self, tmp_path):
        # 2026-09-13 incident shape: task message only carries the on-disk
        # attachment path; no inline packet body.
        task = (
            "Judge the blind packet attached at "
            "/home/x/.openclaw/attachments/9c1f/blind-packet.md. "
            "Read it and output JSON."
        )
        _write_trajectory(tmp_path, "polymarket-judge-a", "aaa-218", task)
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:polymarket-judge-a:subagent:aaa-218"}}],
        )
        assert report["ok"] is False
        assert any(
            "BLIND_PACKET_ATTACHMENT_PATH_DELIVERY" in v
            for v in report["entries"][0]["violations"]
        )

    def test_inline_packet_task_message_passes(self, tmp_path):
        case = {"id": "case-x", "market_id": "m-1", "assessment": _assessment()}
        md = format_blind_packet_for_prompt(case, "2026-08-09T12:00:00Z", "judge-a")
        task = build_spawn_task_text(
            judge_id="judge-a", agent_id="polymarket-judge-a", blind_packet_md=md
        )
        _write_trajectory(tmp_path, "polymarket-judge-a", "bbb-218", task)
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:polymarket-judge-a:subagent:bbb-218"}}],
        )
        assert report["ok"] is True, report
        assert report["clean"] == 1

    def test_attachment_path_in_degenerate_output_also_fails(self, tmp_path):
        # Judge's first visible output echoing the unread path (the retry
        # loop seen in the incident).
        task = "Output: cannot read /home/x/.openclaw/attachments/9c1f/blind-packet.md"
        _write_trajectory(tmp_path, "polymarket-judge-b", "ccc-218", task)
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-b",
              "provenance": {"session_key": "agent:polymarket-judge-b:subagent:ccc-218"}}],
        )
        assert report["ok"] is False
        assert any(
            "BLIND_PACKET_ATTACHMENT_PATH_DELIVERY" in v
            for v in report["entries"][0]["violations"]
        )

    def test_path_with_inline_body_in_same_message_passes(self, tmp_path):
        # Path mentioned but the packet body is also inlined → not starved.
        md = format_blind_packet_for_prompt(
            {"id": "case-x", "market_id": "m-1", "assessment": _assessment()},
            "2026-08-09T12:00:00Z", "judge-a",
        )
        task = "(archived copy at .openclaw/attachments/9c1f/x.md)\n" + md
        _write_trajectory(tmp_path, "polymarket-judge-a", "ddd-218", task)
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:polymarket-judge-a:subagent:ddd-218"}}],
        )
        assert report["ok"] is True, report
