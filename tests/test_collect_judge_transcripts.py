"""Tests for collect_judge_transcripts (Issue #226 plan B run-2 adapter).

Covers: transcript parsing (real OpenClaw session-jsonl schema anchors),
case-id binding, fenced/balanced JSON extraction, model snapshot provenance,
audit-compatible session_key shape, recency window, latest-wins dedup, plan
filtering (top-level and per-case judge_ids), partial collection reporting,
and end-to-end schema compatibility with finalize_dual_judge._load_inputs.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.collect_judge_transcripts import collect, main

# Real OpenClaw session jsonl record shapes (anchored to the 2026-09-15
# incident-night polymarket-judge-{a,b} transcripts; review P2-1 — fixtures
# must mirror real schema, not the implementation's assumptions).
AUDIT_SESSION_KEY_RE = re.compile(
    r"^agent:(?P<agent>[^:]+):subagent:[0-9a-fA-F-]+$"
)


def _plan(case_ids, judge_ids=None):
    jids = judge_ids or ["judge-a", "judge-b"]
    return {
        "template_version": "1",
        "judge_ids": jids,
        "cases": [
            {
                "case_id": cid,
                "case_hash": "h",
                "judge_ids": jids,
                "spawn": [],
            }
            for cid in case_ids
        ],
    }


def _write_transcript(
    directory: Path,
    uuid: str,
    case_id: str,
    payload_json: str,
    model="glm-5.2",
    with_json=True,
    with_model_snapshot=True,
    trajectory_session_key=None,
    judge="judge-a",
):
    directory.mkdir(parents=True, exist_ok=True)
    task = (
        "[Subagent Context] You are running as a subagent (depth 1/1).\n\n"
        f"[Subagent Task]\n\nYou are a judge.\n\n**Case ID:** {case_id}\n"
        "**Judge ID:** judge-x\n\n**Packet Digest:** sha256:abc\n\npacket body"
    )
    body = f"```json\n{payload_json}\n```" if with_json else "no json here"
    records = []
    if with_model_snapshot:
        records.append(
            {
                "type": "custom",
                "customType": "model-snapshot",
                "data": {
                    "timestamp": 1789479550505,
                    "provider": "zai",
                    "modelApi": "openai-completions",
                    "modelId": model,
                },
                "id": "snap1",
                "parentId": "root",
            }
        )
    records.append(
        {
            "type": "message",
            "id": "m1",
            "parentId": "snap1",
            "timestamp": "2026-09-15T13:39:10.916Z",
            "message": {"role": "user", "content": task},
        }
    )
    records.append(
        {
            "type": "message",
            "id": "m2",
            "parentId": "m1",
            "timestamp": "2026-09-15T13:39:22.287Z",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "internal reasoning"},
                    {"type": "text", "text": body},
                ],
            },
        }
    )
    (directory / f"{uuid}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )
    # Sibling trajectory file carries the REAL sessionKey (a different uuid
    # than the session file stem — real OpenClaw behavior; audit resolves
    # trajectories by scanning for this content string).
    key = trajectory_session_key or (
        f"agent:polymarket-{judge}:subagent:0000bbbb-0000-0000-0000-{abs(hash(uuid)) % 10**12:012d}"
    )
    (directory / f"{uuid}.trajectory.jsonl").write_text(
        json.dumps({"type": "session.start", "sessionKey": key}) + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def bench(tmp_path: Path):
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(_plan(["case-1", "case-2"])), encoding="utf-8")
    # backdate plan mtime so transcript (written now) is inside the window
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    sessions_root = tmp_path / "agents"
    ja = sessions_root / "polymarket-judge-a" / "sessions"
    jb = sessions_root / "polymarket-judge-b" / "sessions"
    payload = json.dumps(
        {
            "case_id": "case-1",
            "judge_id": "judge-a",
            "packet_digest": "sha256:abc",
            "label": "CLEAR",
            "confidence": 0.8,
            "material_evidence_ids": [],
            "rationale": "ok",
        }
    )
    _write_transcript(ja, "848c410b-e574-4533-8798-0402c01a302e", "case-1", payload)
    return tmp_path, plan_path, sessions_root


def test_collect_happy_path(bench):
    tmp, plan_path, root = bench
    jb = root / "polymarket-judge-b" / "sessions"
    _write_transcript(
        jb,
        "9e30ebb1-541a-4334-a74f-561b83cf0ea1",
        "case-1",
        json.dumps({"case_id": "case-1", "judge_id": "judge-b", "label": "CLEAR"}),
        judge="judge-b",
    )
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert {c["judge_id"] for c in collected} == {"judge-a", "judge-b"}
    a = next(c for c in collected if c["judge_id"] == "judge-a")
    assert a["output"]["label"] == "CLEAR"
    assert a["provenance"]["model"] == "glm-5.2"
    # session_key/run_id come from the sibling trajectory's recorded
    # sessionKey (NOT the transcript filename stem — real-world mismatch)
    sk = a["provenance"]["session_key"]
    assert sk != f"agent:polymarket-judge-a:subagent:848c410b-e574-4533-8798-0402c01a302e"
    m = AUDIT_SESSION_KEY_RE.match(sk)
    assert m and m.group("agent") == "polymarket-judge-a"
    assert a["provenance"]["run_id"] == sk.rsplit(":", 1)[-1]
    assert missing == ["case-2/judge-a", "case-2/judge-b"]


def test_collect_no_model_reports_problem(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_transcript(ja, "0000aaaa-0000-0000-0000-000000000001", "case-1", json.dumps({"label": "CLEAR"}), with_model_snapshot=False)
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert any("NO-MODEL" in p for p in problems)


def test_collect_ignores_trajectory_and_topic_files(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_transcript(ja, "uuid-traj", "case-2", json.dumps({"label": "CLEAR"}))
    (ja / "uuid-traj.jsonl").rename(ja / "uuid-traj.trajectory.jsonl")
    _write_transcript(ja, "uuid-topic", "case-2", json.dumps({"label": "CLEAR"}))
    (ja / "uuid-topic.jsonl").rename(ja / "sess-topic-12345.jsonl")
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    # trajectory/topic files ignored: only the fixture's case-1/judge-a survives
    assert [c["case_id"] + "/" + c["judge_id"] for c in collected] == ["case-1/judge-a"]
    assert "case-2/judge-a" in missing


def test_collect_missing_dir(bench):
    tmp, plan_path, root = bench
    # judge-b directory does not exist
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert [c["judge_id"] for c in collected] == ["judge-a"]
    assert any("MISSING-DIR" in p for p in problems)
    assert "case-1/judge-b" in missing


def test_collect_case_level_judge_ids(bench):
    tmp, plan_path, root = bench
    plan_path.write_text(
        json.dumps(_plan(["case-1"], judge_ids=["judge-a"])), encoding="utf-8"
    )
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert [c["judge_id"] for c in collected] == ["judge-a"]
    assert missing == []


def test_collect_filters_old_transcripts(bench):
    tmp, plan_path, root = bench
    since = datetime.now(timezone.utc) + timedelta(minutes=5)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert len(missing) == 4


def test_collect_latest_wins_and_bad_json(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_transcript(ja, "0000aaaa-0000-0000-0000-000000000002", "case-1", "", with_json=False)
    future = time.time() + 60
    os.utime(ja / "0000aaaa-0000-0000-0000-000000000002.jsonl", (future, future))
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert any("NO-JSON" in p for p in problems)


def test_collect_ignores_unknown_cases(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_transcript(ja, "uuid-x", "case-999", json.dumps({"label": "CLEAR"}))
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert [c["case_id"] + "/" + c["judge_id"] for c in collected] == ["case-1/judge-a"]
    assert all("case-999" not in m for m in missing)


def test_main_writes_outputs_file(bench, tmp_path, capsys):
    tmp, plan_path, root = bench
    out = tmp / "out.json"
    rc = main(["--plan", str(plan_path), "--output", str(out), "--sessions-root", str(root)])
    assert rc == 0
    data = json.loads(out.read_text())
    assert isinstance(data, list)
    captured = capsys.readouterr().out
    assert "COLLECT:" in captured
    assert "MISSING:" in captured


def test_main_missing_plan_returns_2(tmp_path, capsys):
    rc = main(["--plan", str(tmp_path / "nope.json"), "--output", str(tmp_path / "o.json")])
    assert rc == 2


def test_collect_missing_trajectory_key_reports_problem(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    (ja / "848c410b-e574-4533-8798-0402c01a302e.trajectory.jsonl").unlink()
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert any("NO-TRAJECTORY-KEY" in p for p in problems)


def test_collected_schema_feeds_finalize_loader(bench):
    """End-to-end schema anchor: collected output must be accepted by
    finalize_dual_judge._load_inputs (list of dicts with case_id/judge_id/
    output/provenance)."""
    from scripts.finalize_dual_judge import _load_inputs

    tmp, plan_path, root = bench
    out = tmp / "collected.json"
    assert main(["--plan", str(plan_path), "--output", str(out), "--sessions-root", str(root)]) == 0
    loaded = _load_inputs(out)
    assert isinstance(loaded, list) and len(loaded) == 1
    item = loaded[0]
    assert {"case_id", "judge_id", "output", "provenance"} <= set(item.keys())
    assert {"session_key", "run_id", "model"} <= set(item["provenance"].keys())

# --- Issue #256: --include-topic escape hatch for thread-spawned judges ---

TOPIC_NAME = "agent:main:discord:1549068574302273627-topic-9917"


def _write_topic_transcript(directory, case_id, payload=None, trajectory_session_key=None, judge="judge-a"):
    payload = payload or json.dumps({"case_id": case_id, "judge_id": judge, "label": "CLEAR"})
    _write_transcript(
        directory, "dddddddd-0000-0000-0000-00000000dead", case_id, payload,
        trajectory_session_key=trajectory_session_key, judge=judge,
    )
    (directory / "dddddddd-0000-0000-0000-00000000dead.jsonl").rename(directory / f"{TOPIC_NAME}.jsonl")
    (directory / "dddddddd-0000-0000-0000-00000000dead.trajectory.jsonl").rename(
        directory / f"{TOPIC_NAME}.trajectory.jsonl"
    )


def test_collect_topic_default_excluded(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_topic_transcript(ja, "case-2")
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since)
    assert [c["case_id"] + "/" + c["judge_id"] for c in collected] == ["case-1/judge-a"]
    assert "case-2/judge-a" in missing


def test_collect_include_topic_opt_in(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_topic_transcript(ja, "case-2")
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since, include_topic=True)
    ids = sorted(c["case_id"] + "/" + c["judge_id"] for c in collected)
    assert ids == ["case-1/judge-a", "case-2/judge-a"]
    t = next(c for c in collected if c["case_id"] == "case-2")
    assert TOPIC_NAME in t["provenance"]["source"]
    # provenance still carries the real trajectory-recorded sessionKey
    m = AUDIT_SESSION_KEY_RE.match(t["provenance"]["session_key"])
    assert m and m.group("agent") == "polymarket-judge-a"
    assert missing == ["case-1/judge-b", "case-2/judge-b"]


def test_collect_include_topic_rejects_non_plan_case(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_topic_transcript(ja, "case-999")
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since, include_topic=True)
    assert [c["case_id"] for c in collected] == ["case-1"]
    assert all("case-999" not in m for m in missing)


def test_collect_include_topic_rejects_sessionkey_mismatch(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    # topic transcript in judge-a's dir whose trajectory records judge-b's
    # sessionKey — must NOT be adopted (rescue logic: real key must match)
    _write_topic_transcript(
        ja, "case-2",
        trajectory_session_key="agent:polymarket-judge-b:subagent:eeee1111-0000-0000-0000-000000000001",
    )
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    collected, missing, problems = collect(plan_path, root, since, include_topic=True)
    assert [c["case_id"] + "/" + c["judge_id"] for c in collected] == ["case-1/judge-a"]
    assert any("NO-TRAJECTORY-KEY" in p for p in problems)
    assert "case-2/judge-a" in missing


def test_trajectory_session_key_malformed_raises(tmp_path):
    """P3-1: explicit sessionKey validation — malformed shape must raise a
    clear error instead of silently indexing the wrong split segment."""
    from scripts.collect_judge_transcripts import _trajectory_session_key
    sess = tmp_path / "sess.jsonl"
    sess.write_text("{}", encoding="utf-8")
    traj = tmp_path / "sess.trajectory.jsonl"
    traj.write_text(
        '{"sessionKey": "agent:judge-a:weird"}', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="malformed sessionKey"):
        _trajectory_session_key(sess, agent="judge-a")
    # default path (no agent constraint): malformed keys are skipped, not
    # adopted — same effective behavior as the old strict-regex filter
    assert _trajectory_session_key(sess) is None


def test_main_include_topic_flag(bench, tmp_path):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_topic_transcript(ja, "case-2")
    out = tmp / "out-topic.json"
    rc = main(["--plan", str(plan_path), "--output", str(out), "--sessions-root", str(root), "--include-topic"])
    assert rc == 0
    data = json.loads(out.read_text())
    assert sorted(c["case_id"] for c in data) == ["case-1", "case-2"]
