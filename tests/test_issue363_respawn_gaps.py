"""Issue #363 regressions: respawn loop structural gaps.

Gap 1 (cron never invoked planner / py3.10 ImportError): the planner must
import and run under system Python 3.10 (``from datetime import UTC`` used
to ImportError), and the CLI must print an explicit RELAY hint whenever it
emits respawn tasks (LLM orchestrator relays spawn_task_text verbatim).

Gap 2 (validation-rejected transcripts not respawnable): finalize
validation hard-rejections (#318 unknown evidence ID, #195 packet digest
mismatch) leave transcripts PRESENT but content-refused; the planner used
to see missing=0 emit=0 and the case was permanently stuck.  Now
finalize_dual_judge journals judge-attributable rejections to
finalize-validation-errors.jsonl (plan_sha256-scoped, resolved-marked on
success) and the planner folds those pairs into the SAME bounded retry
budget (max-attempts, journal dedup, exhausted-fail-closed).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.finalize_dual_judge import (  # noqa: E402
    FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME,
    finalize_from_plan,
)
from scripts.respawn_missing_judges import (  # noqa: E402
    load_journal,
    main as respawn_main,
    plan_respawns,
)
from trader.dual_judge import (  # noqa: E402
    compute_blind_packet_digest,
    prepare_blind_packet,
)

UTC = timezone.utc

# ---------------------------------------------------------------------------
# Planner-side fixtures (mirrors test_respawn_missing_judges.py helpers)
# ---------------------------------------------------------------------------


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


def _write_transcript(directory: Path, uuid: str, case_id: str, judge: str):
    directory.mkdir(parents=True, exist_ok=True)
    task = (
        f"You are a judge.\n\n**Case ID:** {case_id}\n\n"
        "**Packet Digest:** sha256:abc\n\npacket body"
    )
    payload = json.dumps({"case_id": case_id, "judge_id": judge, "label": "CLEAR"})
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
    key = f"agent:polymarket-{judge}:subagent:0000bbbb-0000-0000-0000-00000000aa01"
    traj = json.dumps({"type": "session.start", "sessionKey": key})
    (directory / f"{uuid}.trajectory.jsonl").write_text(traj + "\n", encoding="utf-8")


def _bench(tmp_path: Path, case_ids):
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(_plan(case_ids)), encoding="utf-8")
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    return (
        plan_path,
        tmp_path / "agents",
        tmp_path / "respawn-journal.jsonl",
        datetime.now(UTC) - timedelta(hours=2),
    )


def _write_rejection(journal_path: Path, plan_path: Path, case_id, judge_id):
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "issue": "363",
                    "kind": "finalize-validation-rejected",
                    "plan_sha256": plan_sha,
                    "case_id": case_id,
                    "judge_id": judge_id,
                    "error": "material_evidence_ids contain unknown IDs",
                }
            )
            + "\n"
        )


# ---------------------------------------------------------------------------
# Gap 1: py3.10 compatibility + RELAY hint
# ---------------------------------------------------------------------------


def test_planner_module_imports_without_datetime_utc():
    """``from datetime import UTC`` needs 3.11+; the module must define a
    3.10 fallback so a bare system-python invocation cannot ImportError
    (Issue #363 gap 1附带发现)."""
    import importlib.util
    import shutil
    import subprocess
    import sys as _sys

    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('rmj', r'{PROJECT_ROOT / 'scripts' / 'respawn_missing_judges.py'}'); "
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); "
        "print('IMPORT-OK')"
    )
    # run under whatever interpreter pytest uses; the 3.10 fallback path is
    # exercised directly below via the alias check
    proc = subprocess.run(
        [_sys.executable, "-c", code], capture_output=True, text=True
    )
    assert "IMPORT-OK" in proc.stdout, proc.stderr
    # R1 P3-3: genuinely exercise the fallback on a real 3.10 interpreter
    # when one is available (skip otherwise), instead of only asserting the
    # alias — the ImportError branch must actually be taken somewhere.
    py310 = shutil.which("python3.10")
    if py310 is None:
        import pytest

        pytest.skip("python3.10 not available on this host")
    proc310 = subprocess.run(
        [py310, "-c", code], capture_output=True, text=True
    )
    assert "IMPORT-OK" in proc310.stdout, proc310.stderr
    # explicit fallback alias check (no 3.11-only attribute dependency)
    from scripts.respawn_missing_judges import UTC as _UTC

    assert _UTC is timezone.utc or _UTC.__class__.__name__ == "UTC"


def test_cli_prints_relay_hint_when_emitting(tmp_path, capsys):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    tasks_out = tmp_path / "respawn-tasks.json"
    rc = respawn_main(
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
    assert "RELAY:" in out and "VERBATIM" in out


# ---------------------------------------------------------------------------
# Gap 2: validation-rejected pairs enter the SAME bounded budget
# ---------------------------------------------------------------------------


def test_validation_rejected_emits_respawn_despite_transcript_present(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # BOTH transcripts exist (collect sees missing=0) ...
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-1",
        "judge-a",
    )
    _write_transcript(
        root / "polymarket-judge-b" / "sessions",
        "9e30ebb1-541a-4334-a74f-561b83cf0ea1",
        "case-1",
        "judge-b",
    )
    # ... but finalize hard-rejected judge-a (#318-style typo case)
    ve_journal = tmp_path / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    _write_rejection(ve_journal, plan_path, "case-1", "judge-a")

    tasks, exhausted, missing, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
        validation_errors_path=ve_journal,
    )
    assert missing == []  # transcripts exist — old planner would stop here
    assert rejected == [("case-1", "judge-a")]
    assert exhausted == []
    assert len(tasks) == 1
    t = tasks[0]
    assert (t["case_id"], t["judge_id"]) == ("case-1", "judge-a")
    assert t["reason"] == "finalize-validation-rejected"
    assert t["attempt"] == 1
    assert t["spawn_task_text"] == "SPAWN-TASK-VERBATIM::judge-a::payload"
    events = load_journal(journal)
    assert [e["event"] for e in events] == ["respawn-planned"]
    assert events[0]["reason"] == "finalize-validation-rejected"


def test_validation_rejected_bounded_exhausted_fail_closed(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    # transcripts present for both judges: ONLY the rejection drives respawn
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-1",
        "judge-a",
    )
    _write_transcript(
        root / "polymarket-judge-b" / "sessions",
        "9e30ebb1-541a-4334-a74f-561b83cf0ea1",
        "case-1",
        "judge-b",
    )
    ve_journal = tmp_path / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    _write_rejection(ve_journal, plan_path, "case-1", "judge-a")
    kwargs = dict(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
        validation_errors_path=ve_journal,
    )
    t1, _, _, _ = plan_respawns(**kwargs)
    assert [t["attempt"] for t in t1] == [1]
    t2, _, _, _ = plan_respawns(**kwargs)
    assert [t["attempt"] for t in t2] == [2]
    # budget exhausted → fail-closed, no more emit, journal says so once
    t3, exhausted3, _, _ = plan_respawns(**kwargs)
    assert t3 == []
    assert [(e["case_id"], e["judge_id"], e["reason"]) for e in exhausted3] == [
        ("case-1", "judge-a", "max-respawn-exhausted")
    ]
    evs = load_journal(journal)
    assert (
        len([e for e in evs if e["event"] == "exhausted-fail-closed"]) == 1
    )
    # idempotent rerun: no duplicate exhausted events
    _, exhausted4, _, _ = plan_respawns(**kwargs)
    assert len(exhausted4) == 1
    assert (
        len([e for e in load_journal(journal) if e["event"] == "exhausted-fail-closed"])
        == 1
    )


def test_validation_rejected_ignores_other_plans_and_resolved(tmp_path):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-1",
        "judge-a",
    )
    _write_transcript(
        root / "polymarket-judge-b" / "sessions",
        "9e30ebb1-541a-4334-a74f-561b83cf0ea1",
        "case-1",
        "judge-b",
    )
    ve_journal = tmp_path / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    # rejection attributed to a DIFFERENT plan sha → ignored (fail-closed:
    # never inherit another plan's rejections)
    other = tmp_path / "other-plan.json"
    other.write_text("{}", encoding="utf-8")
    _write_rejection(ve_journal, other, "case-1", "judge-a")
    tasks, _, _, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
        validation_errors_path=ve_journal,
    )
    assert rejected == [] and tasks == []

    # same plan sha but RESOLVED after a successful re-judge → suppressed
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    with ve_journal.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "issue": "363",
                    "kind": "finalize-validation-rejected",
                    "plan_sha256": plan_sha,
                    "case_id": "case-1",
                    "judge_id": "judge-a",
                    "error": "x",
                }
            )
            + "\n"
        )
        fh.write(
            json.dumps(
                {
                    "issue": "363",
                    "kind": "finalize-validation-resolved",
                    "plan_sha256": plan_sha,
                    "case_id": "case-1",
                    "judge_id": "judge-a",
                }
            )
            + "\n"
        )
    tasks2, _, _, rejected2 = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
        validation_errors_path=ve_journal,
    )
    assert rejected2 == [] and tasks2 == []


def test_corrupt_validation_errors_journal_fails_closed(tmp_path, capsys):
    plan_path, root, journal, since = _bench(tmp_path, ["case-1"])
    ve_journal = tmp_path / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    ve_journal.write_text("{ not json\n", encoding="utf-8")
    tasks, _, _, rejected = plan_respawns(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=since,
        validation_errors_path=ve_journal,
    )
    assert rejected == []  # corrupt entry never widens the respawn set
    assert "PROBLEM: unparsable validation-errors journal line" in capsys.readouterr().out
    # missing-only path still works alongside the corrupt journal
    assert len(tasks) == 2 and all(t["reason"] == "missing-transcript" for t in tasks)


# ---------------------------------------------------------------------------
# Gap 2 finalize side: journaling rejections + resolved markers
# ---------------------------------------------------------------------------

_ASSESSMENT = json.dumps(
    {
        "confidence": "medium",
        "ranking": ["home", "draw", "away"],
        "cutoff_at": "2026-09-04T12:16:37Z",
        "researched_at": "2026-09-04T12:16:37Z",
        "evidence": [
            {
                "claim": "Claim one",
                "source_url": "https://e1.example.com",
                "source_name": "E1",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "home",
            },
            {
                "claim": "Claim two",
                "source_url": "https://e2.example.com",
                "source_name": "E2",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "away",
            },
            {
                "claim": "Claim three",
                "source_url": "https://sports.yahoo.com/x",
                "source_name": "Yahoo Sports / Playmakerstats preview",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "home",
            },
        ],
    }
)
_GOOD_ID = "evidence-2-yahoo-sports-playmakerstats-preview"
_DRIFTED_ID = "evidence-2-yahoo-sports-playakerstats-preview"


def _finalize_fixture(bench: Path, evidence_id: str):
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-e2e"
    case["case_id"] = "case-e2e"
    blind = prepare_blind_packet(case, cutoff_at="2026-09-04T12:16:37Z")
    digest = compute_blind_packet_digest(blind)
    plan = {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cases": [
            {
                "case_id": "case-e2e",
                "case_hash": "sha256:abcdabcdabcdabcd",
                "template_version": "1",
                "cutoff_at": "2026-09-04T12:16:37Z",
                "judge_ids": ["judge-a", "judge-b"],
                "spawn": [
                    {
                        "judge_id": jid,
                        "agent_id": f"polymarket-{jid}",
                        "blind_packet_md": f"**Packet Digest:** {digest}\n",
                    }
                    for jid in ("judge-a", "judge-b")
                ],
            }
        ],
        "counts": {"ready": 1, "unjudgeable": 0},
    }
    inputs = [
        {
            "case_id": "case-e2e",
            "judge_id": jid,
            "output": {
                "case_id": "case-e2e",
                "judge_id": jid,
                "packet_digest": digest,
                "label": "CLEAR",
                "confidence": 0.78,
                "material_evidence_ids": [evidence_id],
                "rationale": "ok",
            },
            "provenance": {
                "session_key": f"agent:polymarket-{jid}:subagent:0000",
                "run_id": f"run-{jid}",
                "model": "m",
            },
        }
        for jid in ("judge-a", "judge-b")
    ]
    return plan, inputs, {"case-e2e": case}


def test_finalize_journals_validation_rejected_for_respawn(tmp_path):
    bench = tmp_path
    plan, inputs, cases = _finalize_fixture(bench, _DRIFTED_ID)
    plan_sha = hashlib.sha256(json.dumps(plan).encode()).hexdigest()
    bundle, results, per_case_errors = finalize_from_plan(
        plan, inputs, bench_root=bench, cases=cases, plan_sha256=plan_sha
    )
    assert per_case_errors  # rejection verdict unchanged (fail-closed intact)
    journal = bench / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    assert journal.exists()
    entries = [
        json.loads(l)
        for l in journal.read_text(encoding="utf-8").strip().splitlines()
    ]
    assert {e["kind"] for e in entries} == {"finalize-validation-rejected"}
    assert {(e["case_id"], e["judge_id"]) for e in entries} == {
        ("case-e2e", "judge-a"),
        ("case-e2e", "judge-b"),
    }
    assert all(e["plan_sha256"] == plan_sha for e in entries)
    assert all("unknown IDs" in e["error"] for e in entries)
    # nightly retry dedup: re-running finalize adds no duplicate records
    finalize_from_plan(
        plan, inputs, bench_root=bench, cases=cases, plan_sha256=plan_sha
    )
    lines2 = (bench / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME).read_text(
        encoding="utf-8"
    ).strip().splitlines()
    assert len(lines2) == 2


def _seed_rejection(bench: Path, plan_sha: str, case_id: str, judge_id: str):
    """Pre-write a finalize-validation-rejected record (R1 P2-1 regression)."""
    rec = {
        "issue": "363",
        "kind": "finalize-validation-rejected",
        "plan_sha256": plan_sha,
        "case_id": case_id,
        "judge_id": judge_id,
        "error": "material_evidence_ids contain unknown IDs",
    }
    j = bench / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    j.parent.mkdir(parents=True, exist_ok=True)
    with j.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


def test_finalize_writes_resolved_marker_on_success(tmp_path):
    # R1 P2-1: resolved markers exist ONLY to cancel a prior rejected record
    # for the same (plan_sha256, case_id, judge_id). Sequence:
    #   run 1 (rejected)  -> rejected records written
    #   run 2 (success)   -> resolved markers written, cancelling them
    # A clean-success run with NO prior rejection writes NOTHING (no noise).
    bench = tmp_path
    plan, inputs, cases = _finalize_fixture(bench, _GOOD_ID)
    plan_sha = hashlib.sha256(json.dumps(plan).encode()).hexdigest()

    # clean success with no prior rejection -> zero journal lines (P2-1)
    bundle, results, per_case_errors = finalize_from_plan(
        plan, inputs, bench_root=bench, cases=cases, plan_sha256=plan_sha
    )
    assert not per_case_errors
    journal = bench / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    assert not journal.exists() or not journal.read_text(encoding="utf-8").strip()

    # seed a prior rejection for the SAME plan_sha, then succeed -> resolved
    _seed_rejection(bench, plan_sha, "case-e2e", "judge-a")
    _seed_rejection(bench, plan_sha, "case-e2e", "judge-b")
    bundle, results, per_case_errors = finalize_from_plan(
        plan, inputs, bench_root=bench, cases=cases, plan_sha256=plan_sha
    )
    assert not per_case_errors
    entries = [
        json.loads(l)
        for l in journal.read_text(encoding="utf-8").strip().splitlines()
    ]
    # seeds (2 rejected) remain; exactly 2 resolved markers were appended
    resolved = [e for e in entries if e["kind"] == "finalize-validation-resolved"]
    assert len(entries) == 4 and len(resolved) == 2
    assert {(e["case_id"], e["judge_id"]) for e in resolved} == {
        ("case-e2e", "judge-a"),
        ("case-e2e", "judge-b"),
    }


def test_end_to_end_rejected_then_planner_emits_within_budget(tmp_path):
    """Acceptance criterion: a validation-rejected case (transcript present)
    gets a respawn emission with attempt counting, then exhausts fail-closed."""
    bench = tmp_path
    plan_obj, inputs, cases = _finalize_fixture(bench, _DRIFTED_ID)
    plan_path = bench / "judge-plan.json"
    # attach respawn spawn entries to the finalize plan shape
    plan_obj["agent_ids"] = {
        "judge-a": "polymarket-judge-a",
        "judge-b": "polymarket-judge-b",
    }
    for sp in plan_obj["cases"][0]["spawn"]:
        sp["spawn_task_text"] = f"SPAWN-TASK-VERBATIM::{sp['judge_id']}::payload"
    plan_path.write_text(json.dumps(plan_obj), encoding="utf-8")
    old = time.time() - 3600
    os.utime(plan_path, (old, old))
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()

    _, _, errs = finalize_from_plan(
        plan_obj, inputs, bench_root=bench, cases=cases, plan_sha256=plan_sha
    )
    assert errs

    # both transcripts on disk (simulating collected judge sessions)
    root = bench / "agents"
    _write_transcript(
        root / "polymarket-judge-a" / "sessions",
        "848c410b-e574-4533-8798-0402c01a302e",
        "case-e2e",
        "judge-a",
    )
    _write_transcript(
        root / "polymarket-judge-b" / "sessions",
        "9e30ebb1-541a-4334-a74f-561b83cf0ea1",
        "case-e2e",
        "judge-b",
    )
    journal = bench / "respawn-journal.jsonl"
    ve_journal = bench / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
    kwargs = dict(
        plan_path=plan_path,
        sessions_root=root,
        journal_path=journal,
        max_attempts=2,
        since=datetime.now(UTC) - timedelta(hours=2),
        validation_errors_path=ve_journal,
    )
    tasks, _, missing, rejected = plan_respawns(**kwargs)
    assert missing == [] and len(rejected) == 2
    assert {t["attempt"] for t in tasks} == {1}
    plan_respawns(**kwargs)  # attempt 2
    tasks3, exhausted3, _, _ = plan_respawns(**kwargs)
    assert tasks3 == []
    assert all(e["reason"] == "max-respawn-exhausted" for e in exhausted3)
