"""Issue #610: collect_judge_transcripts sqlite transcript source.

OpenClaw 2026-11-28 migrated subagent transcripts from sessions/*.jsonl to
the agent sqlite. The collector must read transcripts natively from
<agent>/agent/openclaw-agent.sqlite (transcript_events, zstd-compressed
large events) with jsonl remaining a compatible fallback source.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

try:
    import zstandard  # production import is optional (ZSTD-UNAVAILABLE
    # degradation path); the test needs it for building fixtures
except ImportError:  # pragma: no cover - venv ships zstandard
    zstandard = None

import scripts.collect_judge_transcripts as cj

pytestmark = pytest.mark.skipif(
    zstandard is None, reason="zstandard not installed in this venv"
)


def _mk_agent_sqlite(path: Path, sessions):
    """sessions: list of (session_key, session_id, updated_ms, events(list[dict]))."""
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE session_nodes (session_key TEXT, current_session_id TEXT, status TEXT)"
    )
    db.execute(
        "CREATE TABLE session_windows (session_id TEXT, transcript_updated_at INTEGER)"
    )
    db.execute(
        "CREATE TABLE transcript_events (session_id TEXT, seq INTEGER,"
        " event_json TEXT, event_zstd BLOB)"
    )
    dctx = zstandard.ZstdCompressor()
    for sk, sid, upd, events in sessions:
        db.execute("INSERT INTO session_nodes VALUES (?,?,?)", (sk, sid, "done"))
        db.execute(
            "INSERT INTO session_windows VALUES (?,?)", (sid, upd)
        )
        for seq, ev in enumerate(events):
            js = json.dumps(ev)
            # compress the large events (user task / assistant output)
            if len(js) > 120:
                db.execute(
                    "INSERT INTO transcript_events VALUES (?,?,?,?)",
                    (sid, seq, None, dctx.compress(js.encode())),
                )
            else:
                db.execute(
                    "INSERT INTO transcript_events VALUES (?,?,?,?)",
                    (sid, seq, js, None),
                )
    db.commit()
    db.close()


def _user_event(case_id: str, judge: str) -> dict:
    return {
        "type": "message",
        "message": {
            "role": "user",
            "content": (
                f"You are {judge} ... **Case ID:** {case_id} "
                "**Packet Digest:** sha256:abcd"
            ),
        },
    }


def _assistant_event(text: str) -> dict:
    return {"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def _model_event() -> dict:
    return {
        "type": "custom",
        "customType": "model-snapshot",
        "data": {"modelId": "glm-5.2"},
    }


def _plan(tmp_path: Path, case_id: str) -> Path:
    plan = {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cases": [{"case_id": case_id, "judge_ids": ["judge-a", "judge-b"], "spawn": []}],
    }
    p = tmp_path / "judge-plan.json"
    p.write_text(json.dumps(plan), encoding="utf-8")
    return p


def _output_json(case_id: str, judge_id: str) -> str:
    return (
        "```json\n"
        + json.dumps(
            {
                "case_id": case_id,
                "judge_id": judge_id,
                "packet_digest": "sha256:abcd",
                "label": "CLEAR",
                "confidence": 0.8,
                "material_evidence_ids": ["evidence-0"],
                "rationale": "ok",
            }
        )
        + "\n```"
    )


def test_sqlite_source_collects_zstd_events(tmp_path):
    case_id = "daily-20260920T000421Z-m001"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    for judge, uuid in (("a", "11111111-1111"), ("b", "22222222-2222")):
        d = agents / f"polymarket-judge-{judge}" / "agent"
        d.mkdir(parents=True)
        sk = f"agent:polymarket-judge-{judge}:subagent:{uuid}"
        _mk_agent_sqlite(
            d / "openclaw-agent.sqlite",
            [
                (
                    sk,
                    f"sess-{judge}",
                    now_ms,
                    [
                        _user_event(case_id, f"judge-{judge}"),
                        _assistant_event(_output_json(case_id, f"judge-{judge}")),
                        _model_event(),
                    ],
                )
            ],
        )
    plan = _plan(tmp_path, case_id)
    out = tmp_path / "collected.json"
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert missing == [], problems
    assert len(collected) == 2
    by_judge = {c["judge_id"]: c for c in collected}
    assert set(by_judge) == {"judge-a", "judge-b"}
    for jid, c in by_judge.items():
        p = c["provenance"]
        assert p["source"] == "transcript-collect:sqlite"
        assert p["model"] == "glm-5.2"
        assert p["session_key"].startswith(f"agent:polymarket-{jid}:subagent:")
        assert p["run_id"] == p["session_key"].rsplit(":", 1)[-1]
        assert c["output"]["label"] == "CLEAR"


def test_sqlite_freshness_filter(tmp_path):
    case_id = "daily-20260920T000421Z-m002"
    old_ms = int((datetime.now(tz=timezone.utc) - timedelta(days=2)).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:subagent:33333333-3333",
                "sess-old",
                old_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                ],
            )
        ],
    )
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert collected == []
    assert missing == [f"{case_id}/judge-a", f"{case_id}/judge-b"]


def test_jsonl_fallback_still_works(tmp_path):
    case_id = "daily-20260920T000421Z-m005"
    agents = tmp_path / "agents"
    sdir = agents / "polymarket-judge-a" / "sessions"
    sdir.mkdir(parents=True)
    sid = "44444444-4444-4444-4444-444444444444"
    (sdir / f"{sid}.jsonl").write_text(
        json.dumps(_user_event(case_id, "judge-a")) + "\n"
        + json.dumps(_assistant_event(_output_json(case_id, "judge-a"))) + "\n"
        + json.dumps(_model_event()) + "\n",
        encoding="utf-8",
    )
    (sdir / f"{sid}.trajectory.jsonl").write_text(
        json.dumps({"sessionKey": "agent:polymarket-judge-a:subagent:55555555-5555"}),
        encoding="utf-8",
    )
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert missing == [f"{case_id}/judge-b"], problems
    assert len(collected) == 1
    p = collected[0]["provenance"]
    assert p["source"].startswith("transcript-collect:")
    assert p["source"].endswith(".jsonl")  # legacy jsonl path, not sqlite
    assert p["session_key"] == "agent:polymarket-judge-a:subagent:55555555-5555"


def test_sqlite_error_falls_through_to_jsonl(tmp_path):
    case_id = "daily-20260920T000421Z-m001"
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    (d / "openclaw-agent.sqlite").write_bytes(b"not a database")
    sdir = agents / "polymarket-judge-a" / "sessions"
    sdir.mkdir(parents=True)
    sid = "66666666-6666-6666-6666-666666666666"
    (sdir / f"{sid}.jsonl").write_text(
        json.dumps(_user_event(case_id, "judge-a")) + "\n"
        + json.dumps(_assistant_event(_output_json(case_id, "judge-a"))) + "\n"
        + json.dumps(_model_event()) + "\n",
        encoding="utf-8",
    )
    (sdir / f"{sid}.trajectory.jsonl").write_text(
        json.dumps({"sessionKey": "agent:polymarket-judge-a:subagent:77777777-7777"}),
        encoding="utf-8",
    )
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert len(collected) == 1
    assert any("SQLITE-ERROR" in p for p in problems)


def test_sqlite_no_json_text_no_crash(tmp_path):
    """P1-1 (review): sqlite entry whose assistant text has no JSON must
    produce a NO-JSON problem, not an AttributeError crash."""
    case_id = "daily-20260920T000421Z-m001"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:subagent:88888888-8888",
                "sess-x",
                now_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event("no json here at all"),
                ],
            )
        ],
    )
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert collected == []
    assert missing == [f"{case_id}/judge-a", f"{case_id}/judge-b"]
    assert any("NO-JSON" in p and "sqlite:" in p for p in problems)
    assert not any("AttributeError" in p for p in problems)


def test_sqlite_rejects_non_subagent_session_key(tmp_path):
    """P2-1 (review): 'recovered:' or cross-judge session keys must be
    rejected with a BAD-SESSION-KEY problem (issue #256 trust boundary)."""
    case_id = "daily-20260920T000421Z-m002"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:recovered:99999999-9999",
                "sess-rec",
                now_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                ],
            ),
            (
                "agent:polymarket-judge-b:subagent:aaaaaaaa-aaaa",
                "sess-cross",
                now_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                ],
            ),
        ],
    )
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert collected == []
    assert any("BAD-SESSION-KEY" in p and "recovered" in p for p in problems)
    assert any("BAD-SESSION-KEY" in p and "judge-b" in p for p in problems)


def test_sqlite_missing_window_row_skips_loudly(tmp_path):
    """P3-2 (review): session without a session_windows row has no freshness
    evidence; it must be skipped with a NO-FRESHNESS problem."""
    case_id = "daily-20260920T000421Z-m005"
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    db = sqlite3.connect(d / "openclaw-agent.sqlite")
    db.execute(
        "CREATE TABLE session_nodes (session_key TEXT, current_session_id TEXT, status TEXT)"
    )
    db.execute(
        "CREATE TABLE session_windows (session_id TEXT, transcript_updated_at INTEGER)"
    )
    db.execute(
        "CREATE TABLE transcript_events (session_id TEXT, seq INTEGER,"
        " event_json TEXT, event_zstd BLOB)"
    )
    sk = "agent:polymarket-judge-a:subagent:bbbbbbbb-bbbb"
    db.execute("INSERT INTO session_nodes VALUES (?,?,?)", (sk, "sess-nw", "done"))
    # no session_windows row
    db.execute(
        "INSERT INTO transcript_events VALUES (?,?,?,?)",
        ("sess-nw", 0, json.dumps(_user_event(case_id, "judge-a")), None),
    )
    db.execute(
        "INSERT INTO transcript_events VALUES (?,?,?,?)",
        ("sess-nw", 1, json.dumps(_assistant_event(_output_json(case_id, "judge-a"))), None),
    )
    db.commit()
    db.close()
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert collected == []
    assert any("NO-FRESHNESS" in p and sk in p for p in problems)


def test_sqlite_zstd_unavailable_reports(tmp_path, monkeypatch):
    """P2-2 (review): zstandard missing must surface ZSTD-UNAVAILABLE."""
    case_id = "daily-20260920T000421Z-m001"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:subagent:cccccccc-cccc",
                "sess-z",
                now_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                ],
            )
        ],
    )
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "zstandard":
            raise ImportError("no zstandard")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    plan = _plan(tmp_path, case_id)
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    assert any("ZSTD-UNAVAILABLE" in p for p in problems)


def test_since_defaults_to_receipt_written_at(tmp_path, capsys):
    """Issue #615: default since must come from the spawn-receipt
    (plan_sha256-bound written_at minus 60s), not the plan mtime — the
    plan may be rewritten in place after the judges finished."""
    import hashlib

    case_id = "daily-20260920T000421Z-m001"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    # judge transcript finished BEFORE the plan's (rewritten) mtime
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:subagent:dddddddd-dddd",
                "sess-r",
                now_ms - 30_000,  # 30s older than plan mtime
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                    _model_event(),
                ],
            )
        ],
    )
    plan = _plan(tmp_path, case_id)
    plan_sha = hashlib.sha256(plan.read_bytes()).hexdigest()
    receipt = {
        "plan_sha256": plan_sha,
        "expected_spawn_count": 2,
        "spawned_ok": 2,
        "spawn_results": [],
        "written_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    (tmp_path / "judge-spawn-receipt.json").write_text(
        json.dumps(receipt), encoding="utf-8"
    )
    # make plan mtime NEWER than the judge transcript (rewrite-in-place)
    import os

    fut = datetime.now(tz=timezone.utc).timestamp() + 60
    os.utime(plan, (fut, fut))
    collected, missing, problems = cj.collect(
        plan, agents, datetime.now(tz=timezone.utc) - timedelta(hours=1)
    )
    # Drive main() itself: the receipt-based default since branch must
    # actually execute (stderr SINCE line + collected output JSON).
    out_file = tmp_path / "collected.json"
    rc_code = cj.main(
        ["--plan", str(plan), "--output", str(out_file), "--sessions-root", str(agents)]
    )
    assert rc_code == 0
    captured = capsys.readouterr()
    assert "SINCE: receipt.written_at" in captured.err
    collected_main = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(collected_main) == 1
    assert collected_main[0]["case_id"] == case_id
    assert collected_main[0]["provenance"]["source"] == "transcript-collect:sqlite"


def test_non_dict_receipt_falls_back_without_crash(tmp_path, capsys):
    """F1 (post-review): a valid-JSON non-dict receipt must fall back to the
    plan-mtime path, never crash main()."""
    case_id = "daily-20260920T000421Z-m001"
    now_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    agents = tmp_path / "agents"
    d = agents / "polymarket-judge-a" / "agent"
    d.mkdir(parents=True)
    _mk_agent_sqlite(
        d / "openclaw-agent.sqlite",
        [
            (
                "agent:polymarket-judge-a:subagent:eeeeeeee-eeee",
                "sess-nd",
                now_ms,
                [
                    _user_event(case_id, "judge-a"),
                    _assistant_event(_output_json(case_id, "judge-a")),
                    _model_event(),
                ],
            )
        ],
    )
    plan = _plan(tmp_path, case_id)
    (tmp_path / "judge-spawn-receipt.json").write_text("[1, 2, 3]", encoding="utf-8")
    out_file = tmp_path / "collected.json"
    rc_code = cj.main(
        ["--plan", str(plan), "--output", str(out_file), "--sessions-root", str(agents)]
    )
    assert rc_code == 0
    captured = capsys.readouterr()
    assert "SINCE: fallback plan mtime (receipt unreadable/hash-mismatch)" in captured.err
