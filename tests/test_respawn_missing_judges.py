"""Tests for respawn_missing_judges (Issues #331 / #363).

Covers: missing-transcript auto-respawn emission with verbatim
spawn_task_text reuse, bounded retry budget (max 2 per case/judge),
fail-closed exhausted journaling, idempotent/dedup journal behavior,
spawn-entry-missing fail-closed path, and no- respawn when nothing is
missing.
"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.respawn_missing_judges import (
    confirm_emitted,
    load_journal,
    main,
    plan_respawns,
)


def _plan(case_ids, with_spawn_text=True):
    def spawn_entry(judge_id):
        e = {
            "judge_id": judge_id,
            "agent_id": f"polymarket-{judge_id}",
            "expected_output_path": f"data/research-bench/judges/x_{judge_id}.json",
        }
        if with_spawn_text:
            e["spawn_task_text"] = f"SPAWN-TASK-VERBATIM::{judge_id}::payload"
        return e

    return {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "agent_ids": {"judge-a": "polymarket-judge-a", "judge-b": "polymarket-judge-b"},
        "cases": [
            {
                "case_id": cid,
                "case_hash": "h",
                "judge_ids": ["judge-a", "judge-b"],
                "spawn": [spawn_entry("judge-a"), spawn_entry("judge-b")],
            }
            for cid in case_ids
        ],
    }


def _write_transcript(directory: Path, uuid: str, case_id: str):
    directory.mkdir(parents=True, exist_ok=True)
    task = (
        f"You are a judge.\n\n**Case ID:** {case_id}\n\n"
        "**Packet Digest:** sha256:abc\n\npacket body"
    )
    payload = json.dumps({"case_id": case_id, "judge_id": "judge-a", "label": "CLEAR"})
    body = f"```json\n{payload}\n```"
    records = [
        {
            "type": "custom",
            "customType": "model-snapshot",
            "data": {
                "timestamp": 1789479550505,
                "provider": "zai",
                "modelApi": "openai-completions",
                "modelId": "glm-5.2",
            },
            "id": "snap1",
            "parentId": "root",
        },
        {
            "type": "message",
            "id": "m1",
            "parentId": "snap1",
            "message": {"role": "user", "content": task},
        },
        {
            "type": "message",
            "id": "m2",
            "parentId": "m1",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": body}],
            },
        },
    ]
    (directory / f"{uuid}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )
    key_a = "agent:polymarket-judge-a:subagent:0000bbbb-0000-0000-0000-00000000aa01"
    traj = json.dumps({"type": "session.start", "sessionKey": key_a})
    (directory / f"{uuid}.trajectory.jsonl").write_text(traj + "\n", encoding="utf-8")


def _bench(tmp_path: Path, case_ids, with_spawn_text=True):
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(_plan(case_ids, with_spawn_text)), encoding="utf-8")
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    sessions_root = tmp_path / "agents"
    journal = tmp_path / "respawn-journal.jsonl"
    since = datetime.now(UTC) - timedelta(hours=2)
    return plan_path, sessions_root, journal, since


def test_missing_auto_respawn_emits_verbatim_task(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # only case-1/judge-a transcript exists; judge-b missing
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-1",
    )

    tasks, exhausted, missing, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert missing == ["case-1/judge-b"]
    assert exhausted == []
    assert len(tasks) == 1
    t = tasks[0]
    assert (t["case_id"], t["judge_id"]) == ("case-1", "judge-b")
    assert t["agent_id"] == "polymarket-judge-b"
    assert t["spawn_task_text"] == "SPAWN-TASK-VERBATIM::judge-b::payload"
    assert t["attempt"] == 1
    events = load_journal(journal)
    assert [e["event"] for e in events] == ["respawn-planned"]
    assert events[0]["case_id"] == "case-1" and events[0]["judge_id"] == "judge-b"


def test_nothing_missing_no_respawn(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-1",
    )
    jb = root / "polymarket-judge-b" / "sessions"
    jb.mkdir(parents=True)
    (jb / "sess.jsonl").write_text("", encoding="utf-8")  # empty foreign file, ignored
    tasks, exhausted, missing, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    # judge-b session parses to nothing → still missing per collect? no:
    # empty file is skipped, so judge-b transcript is missing.
    assert missing == ["case-1/judge-b"]
    assert len(tasks) == 1
    assert not journal.exists() or all(
        e["event"] == "respawn-planned" for e in load_journal(journal)
    )
    # real full-coverage case: rewrite judge-b with a valid transcript
    _write_transcript(jb, "9e30ebb1-541a-4334-a74f-561b83cf0ea1", "case-1")
    # fix trajectory key for judge-b
    key_b = "agent:polymarket-judge-b:subagent:0000bbbb-0000-0000-0000-00000000bb02"
    traj_b = json.dumps({"type": "session.start", "sessionKey": key_b})
    (jb / "9e30ebb1-541a-4334-a74f-561b83cf0ea1.trajectory.jsonl").write_text(
        traj_b + "\n", encoding="utf-8"
    )
    tasks2, exhausted2, missing2, _rej2 = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert missing2 == []
    assert tasks2 == []
    assert exhausted2 == []


def test_bounded_retry_then_fail_closed(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # attempt 1
    tasks1, _, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert [t["attempt"] for t in tasks1] == [1, 1]
    # attempt 2 (transcripts still missing on a later invocation)
    tasks2, exhausted2, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert [t["attempt"] for t in tasks2] == [2, 2]
    assert exhausted2 == []
    # attempt 3 → budget exhausted → fail-closed journal, no more tasks
    tasks3, exhausted3, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert tasks3 == []
    assert {(e["case_id"], e["judge_id"], e["reason"]) for e in exhausted3} == {
        ("case-1", "judge-a", "max-respawn-exhausted"),
        ("case-1", "judge-b", "max-respawn-exhausted"),
    }
    events = load_journal(journal)
    exhausted_events = [e for e in events if e["event"] == "exhausted-fail-closed"]
    assert len(exhausted_events) == 2
    assert all(e["attempts"] == 2 for e in exhausted_events)
    # re-run: exhausted journal entries dedup (no duplicates)
    tasks4, exhausted4, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert tasks4 == []
    assert len(exhausted4) == 2
    assert (
        len([e for e in load_journal(journal) if e["event"] == "exhausted-fail-closed"])
        == 2
    )


def test_journal_idempotent_dedup_same_attempt(tmp_path):
    """Re-planning the same attempt never double-counts (P2-2 / P3-4).

    A crashed orchestrator may have journaled an attempt-1 plan but never
    spawned. The next invocation re-reads the journal, dedups the SAME
    attempt number, and only emits attempt 2 when the budget allows — never
    a duplicate attempt-1 event.
    """
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # first invocation: plans attempt 1 for both judges
    plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    events = load_journal(journal)
    assert len(events) == 2  # one respawn-planned per judge, attempt 1
    # second invocation with the journal intact: same-attempt dedup applies,
    # so each judge gets exactly one attempt-2 event (second-round emit)
    plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    evs = load_journal(journal)
    attempts = sorted(e["attempt"] for e in evs if e["event"] == "respawn-planned")
    assert attempts == [1, 1, 2, 2]


def test_spawn_entry_missing_fail_closed_no_improvisation(tmp_path):
    plan_path, root, journal, since = _bench(
        tmp_path, ["case-1"], with_spawn_text=False
    )
    tasks, exhausted, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert tasks == []
    assert all(e["reason"] == "spawn-entry-missing-in-plan" for e in exhausted)
    events = load_journal(journal)
    assert all(e["event"] == "exhausted-fail-closed" for e in events)


def test_main_cli_outputs_and_exit_codes(tmp_path, capsys):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    tasks_out = tmp_path / "respawn-tasks.json"
    rc = main(
        [
            "--plan",
            str(plan_path),
            "--sessions-root",
            str(root),
            "--journal",
            str(journal),
            "--tasks-out",
            str(tasks_out),
            "--since",
            since.isoformat(),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "RESPAWN: missing=2 rejected=0 emit=2 exhausted=0" in out
    assert "EMIT: case-1/judge-a (attempt 1)" in out
    tasks = json.loads(tasks_out.read_text(encoding="utf-8"))
    assert {t["spawn_task_text"] for t in tasks} == {
        "SPAWN-TASK-VERBATIM::judge-a::payload",
        "SPAWN-TASK-VERBATIM::judge-b::payload",
    }
    # plan missing → exit 2
    rc2 = main(
        [
            "--plan",
            str(tmp_path / "nope.json"),
            "--sessions-root",
            str(root),
            "--journal",
            str(journal),
        ]
    )
    assert rc2 == 2


def test_new_plan_resets_retry_budget(tmp_path):
    """A fresh Run 1 plan (new sha) gets a fresh budget — the bound is per
    (plan, case, judge), not global, so next-night retries are unaffected."""
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    for _ in range(3):
        plan_respawns(
            plan_path=plan_path,
            sessions_root=root,
            journal_path=journal,
            max_attempts=2,
            since=since,
        )
    assert (
        len([e for e in load_journal(journal) if e["event"] == "exhausted-fail-closed"])
        == 2
    )
    # next night: brand-new plan content (different sha), same case
    plan2 = _plan(["case-1"])
    plan2["cases"][0]["case_hash"] = "h2"
    plan_path.write_text(json.dumps(plan2), encoding="utf-8")
    old = time.time() - 60
    os.utime(plan_path, (old, old))
    tasks, exhausted, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=datetime.now(UTC) - timedelta(hours=2),
    )
    assert len(tasks) == 2
    assert exhausted == []
    assert all(t["attempt"] == 1 for t in tasks)


def test_corrupt_journal_line_counts_as_attempt(tmp_path, capsys):
    """P2-1: unparsable journal lines fail CLOSED — printed as PROBLEM and
    conservatively counted toward the pair's prior budget (never skipped)."""
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # pre-existing plan: one valid attempt-1 event for case-1/judge-a, one
    # corrupt line whose key is still extractable (attributed to judge-b),
    # and one corrupt line with NO recoverable key (counts for all pairs)
    plan_sha = __import__("hashlib").sha256(plan_path.read_bytes()).hexdigest()
    k12 = f"{plan_sha[:12]}"
    valid = json.dumps(
        {
            "key": f"{k12}/case-1/judge-a",
            "event": "respawn-planned",
            "attempt": 1,
        }
    )
    corrupt_keyed = f'{{"key": "{k12}/case-1/judge-b", "event": "respawn-pla'
    corrupt_keyless = "{ this is not json at all"
    journal.write_text(
        "\n".join([valid, corrupt_keyed, corrupt_keyless]) + "\n",
        encoding="utf-8",
    )
    tasks, exhausted, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    # judge-a prior = 1 (valid) + 1 (keyless corrupt) = 2 → exhausted
    # judge-b prior = 1 (keyed corrupt) + 1 (keyless corrupt) = 2 → exhausted
    assert tasks == []
    assert {e["reason"] for e in exhausted} == {"max-respawn-exhausted"}
    out = capsys.readouterr().out
    assert out.count("PROBLEM: unparsable journal line") == 2


def test_corrupt_journal_keyed_line_only_affects_its_pair(tmp_path):
    """P2-1: a corrupt line with a recoverable key is attributed ONLY to that
    pair — other pairs' budgets are untouched."""
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    plan_sha = __import__("hashlib").sha256(plan_path.read_bytes()).hexdigest()
    corrupt_keyed = (
        f'{{"key": "{plan_sha[:12]}/case-1/judge-a", "event": "respawn-pla'
    )
    journal.write_text(corrupt_keyed + "\n", encoding="utf-8")
    tasks, exhausted, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    by_pair = {(t["case_id"], t["judge_id"]): t["attempt"] for t in tasks}
    # judge-a: prior 1 (corrupt) → attempt 2; judge-b: prior 0 → attempt 1
    assert by_pair == {("case-1", "judge-a"): 2, ("case-1", "judge-b"): 1}


def test_confirm_emitted_idempotent_after_spawn(tmp_path):
    """P2-2: respawn-planned is written at plan time; --confirm-emitted
    (confirm_emitted) idempotently journals actual spawn completion as a
    separate respawn-emitted event — one per task, no duplicates on rerun."""
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    tasks, _, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert len(tasks) == 2
    tasks_out = tmp_path / "respawn-tasks.json"
    tasks_out.write_text(json.dumps(tasks), encoding="utf-8")
    rc = confirm_emitted(journal, tasks_out, plan_path)
    assert rc == 0
    evs = load_journal(journal)
    emitted = [e for e in evs if e["event"] == "respawn-emitted"]
    planned = [e for e in evs if e["event"] == "respawn-planned"]
    assert len(emitted) == 2 and len(planned) == 2
    assert {e["attempt"] for e in emitted} == {1}
    # rerun → fully idempotent, no new events
    rc2 = confirm_emitted(journal, tasks_out, plan_path)
    assert rc2 == 0
    assert (
        len([e for e in load_journal(journal) if e["event"] == "respawn-emitted"])
        == 2
    )
    # confirmation never adds budget: attempts still counted from planned only
    tasks2, exhausted2, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert [t["attempt"] for t in tasks2] == [2, 2]
    assert exhausted2 == []


def test_case_id_containing_slash_attributes_judge_id_safely(tmp_path):
    """P3-1: case_id may contain '/'; rsplit attributes the LAST segment as
    judge_id so journal budget attribution stays per-(case, judge)."""
    plan = _plan(["league/2026/match-7"])
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    root = tmp_path / "agents"
    journal = tmp_path / "respawn-journal.jsonl"
    tasks, exhausted, missing, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=datetime.now(UTC) - timedelta(hours=2),
    )
    assert missing == [
        "league/2026/match-7/judge-a",
        "league/2026/match-7/judge-b",
    ]
    by_pair = {(t["case_id"], t["judge_id"]) for t in tasks}
    assert by_pair == {
        ("league/2026/match-7", "judge-a"),
        ("league/2026/match-7", "judge-b"),
    }


def test_agent_id_fallback_matches_prepare_construction(tmp_path):
    """P3-2: when plan lacks agent_ids, respawn falls back to the bare
    judge_id — the SAME construction as prepare_dual_judge.py's top-level
    ``agent_ids.get(jid, jid)`` — not "polymarket-{judge_id}"."""
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    del plan["agent_ids"]
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    tasks, _, _, _ = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
    )
    assert {t["agent_id"] for t in tasks} == {"judge-a", "judge-b"}
