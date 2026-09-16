"""Tests for collect_judge_transcripts (Issue #226 plan B run-2 adapter).

Covers: transcript parsing (case-id binding, fenced JSON extraction, model
snapshot provenance), recency window, latest-wins dedup, plan filtering,
partial collection reporting.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts.collect_judge_transcripts import collect, main


def _plan(case_ids):
    return {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cases": [
            {
                "case_id": cid,
                "case_hash": "h",
                "judge_ids": ["judge-a", "judge-b"],
                "spawn": [],
            }
            for cid in case_ids
        ],
    }


def _write_transcript(directory: Path, uuid: str, case_id: str, payload_json: str, model="glm-5.2", with_json=True):
    directory.mkdir(parents=True, exist_ok=True)
    task = (
        f"[Subagent Task]\n\nYou are a judge.\n\n**Case ID:** {case_id}\n"
        f"**Packet Digest:** sha256:abc\n\npacket body"
    )
    body = f"```json\n{payload_json}\n```" if with_json else "no json here"
    lines = [
        json.dumps({"type": "custom", "customType": "model-snapshot", "data": {"modelId": model}}),
        json.dumps({"type": "message", "message": {"role": "user", "content": task}}),
        json.dumps(
            {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "thinking", "thinking": "internal"}, {"type": "text", "text": body}],
                },
            }
        ),
    ]
    (directory / f"{uuid}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def bench(tmp_path: Path):
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(_plan(["case-1", "case-2"])), encoding="utf-8")
    # backdate plan mtime outside the recency window start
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
    _write_transcript(ja, "uuid-a1", "case-1", payload)
    return tmp_path, plan_path, sessions_root


def test_collect_happy_path(bench):
    tmp, plan_path, root = bench
    jb = root / "polymarket-judge-b" / "sessions"
    _write_transcript(jb, "uuid-b1", "case-1", json.dumps({"case_id": "case-1", "judge_id": "judge-b", "label": "CLEAR"}))
    since = datetime.now(timezone.utc) - timedelta(minutes=30)
    collected, missing, problems = collect(plan_path, root, since)
    assert {c["judge_id"] for c in collected} == {"judge-a", "judge-b"}
    assert len(collected) == 2
    assert missing == ["case-2/judge-a", "case-2/judge-b"]
    a = next(c for c in collected if c["judge_id"] == "judge-a")
    assert a["output"]["label"] == "CLEAR"
    assert a["provenance"]["model"] == "glm-5.2"
    assert a["provenance"]["run_id"] == "uuid-a1"
    assert a["provenance"]["session_key"] == "agent:polymarket-judge-a:uuid-a1"


def test_collect_filters_old_transcripts(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    # transcript written now, but window starts in the future
    since = datetime.now(timezone.utc) + timedelta(minutes=5)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert len(missing) == 4


def test_collect_latest_wins_and_bad_json(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    # second transcript for same case/judge, newer mtime, unparseable JSON
    _write_transcript(ja, "uuid-a2", "case-1", "", with_json=False)
    # ensure newer mtime
    p = ja / "uuid-a2.jsonl"
    future = time.time() + 60
    os.utime(p, (future, future))
    since = datetime.now(timezone.utc) - timedelta(minutes=30)
    collected, missing, problems = collect(plan_path, root, since)
    assert collected == []
    assert any("NO-JSON" in p for p in problems)


def test_collect_ignores_unknown_cases(bench):
    tmp, plan_path, root = bench
    ja = root / "polymarket-judge-a" / "sessions"
    _write_transcript(ja, "uuid-x", "case-999", json.dumps({"label": "CLEAR"}))
    since = datetime.now(timezone.utc) - timedelta(minutes=30)
    collected, missing, problems = collect(plan_path, root, since)
    # unknown case filtered out; only the fixture's case-1/judge-a survives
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
