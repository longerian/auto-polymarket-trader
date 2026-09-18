"""Tests for the deterministic spawn-vs-transcripts audit (Issue #260).

Covers GREEN, MISMATCH (missing transcripts), plan missing, transcript
directory missing, unreadable/invalid plan, plan bookkeeping inconsistency
(counts.ready x judge_ids != spawn entries), and half-written state (partial
transcript set) — all fully deterministic via tmp_path fixtures, no LLM and
no production data paths.
"""
from __future__ import annotations

import json

import pytest

from scripts.audit_spawn_vs_transcripts import (
    EXIT_GREEN,
    EXIT_INPUT_MISSING,
    EXIT_MISMATCH,
    audit,
    expected_transcript_name,
    human_line,
    main,
)


def _plan(ready: int = 2, judge_ids: list[str] | None = None) -> dict:
    judge_ids = judge_ids or ["judge-a", "judge-b"]
    agent_ids = {j: f"polymarket-{j}" for j in judge_ids}
    cases = []
    for i in range(ready):
        case_id = f"daily-20260918T000000Z-m{i:03d}"
        cases.append(
            {
                "case_id": case_id,
                "judge_ids": judge_ids,
                "spawn": [
                    {"judge_id": j, "agent_id": agent_ids[j]} for j in judge_ids
                ],
            }
        )
    return {
        "template_version": "1",
        "judge_ids": judge_ids,
        "agent_ids": agent_ids,
        "cases": cases,
        "counts": {"ready": ready, "unjudgeable": 0},
    }


def _write_transcripts(directory, case_ids, judge_ids, skip=()):
    for cid in case_ids:
        for j in judge_ids:
            name = expected_transcript_name(cid, f"polymarket-{j}")
            if name in skip:
                continue
            (directory / name).write_text("{}", encoding="utf-8")


def _setup(tmp_path, plan_obj=None, raw_plan=True):
    plan_path = tmp_path / "judge-plan.json"
    if plan_obj is not None and raw_plan:
        plan_path.write_text(json.dumps(plan_obj), encoding="utf-8")
    tdir = tmp_path / "judges"
    tdir.mkdir()
    return plan_path, tdir


def test_green_full_match(tmp_path):
    plan_obj = _plan(ready=2)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(
        tdir, [c["case_id"] for c in plan_obj["cases"]], plan_obj["judge_ids"]
    )
    code, report = audit(plan_path, tdir)
    assert code == EXIT_GREEN
    assert report["status"] == "GREEN"
    assert report["expected_spawn_count"] == 4
    assert report["actual_transcript_count"] == 4
    assert report["missing_transcripts"] == []
    assert report["problems"] == []
    assert "GREEN" in human_line(report)


def test_mismatch_missing_transcripts(tmp_path):
    plan_obj = _plan(ready=2)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(
        tdir, [c["case_id"] for c in plan_obj["cases"]], plan_obj["judge_ids"]
    )
    (
        tdir
        / expected_transcript_name(
            "daily-20260918T000000Z-m000", "polymarket-judge-a"
        )
    ).unlink()
    code, report = audit(plan_path, tdir)
    assert code == EXIT_MISMATCH
    assert report["status"] == "MISMATCH"
    assert report["expected_spawn_count"] == 4
    assert report["actual_transcript_count"] == 3
    assert report["missing_transcripts"] == [
        "daily-20260918T000000Z-m000_judge-a_v1.json"
    ]
    assert any("SPAWN-COUNT-MISMATCH" in p for p in report["problems"])


def test_half_written_state_partial_transcripts(tmp_path):
    """9/16 incident shape: only some judges finished writing before audit."""
    plan_obj = _plan(ready=3)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    # Only one of three cases has both transcripts (half-written round).
    _write_transcripts(tdir, [plan_obj["cases"][0]["case_id"]], plan_obj["judge_ids"])
    code, report = audit(plan_path, tdir)
    assert code == EXIT_MISMATCH
    assert report["actual_transcript_count"] == 2
    assert len(report["missing_transcripts"]) == 4


def test_plan_missing(tmp_path):
    plan_path, tdir = _setup(tmp_path, plan_obj=None)
    code, report = audit(plan_path, tdir)
    assert code == EXIT_INPUT_MISSING
    assert report["status"] == "INPUT-MISSING"
    assert any("PLAN-MISSING" in p for p in report["problems"])


def test_plan_invalid_json(tmp_path):
    plan_path, tdir = _setup(tmp_path)
    plan_path.write_text("{not json", encoding="utf-8")
    code, report = audit(plan_path, tdir)
    assert code == EXIT_INPUT_MISSING
    assert any("PLAN-UNREADABLE" in p for p in report["problems"])


def test_transcript_dir_missing(tmp_path):
    plan_obj = _plan(ready=1)
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(plan_obj), encoding="utf-8")
    tdir = tmp_path / "judges"  # intentionally NOT created
    code, report = audit(plan_path, tdir)
    assert code == EXIT_INPUT_MISSING
    assert report["status"] == "INPUT-MISSING"
    assert any(
        "TRANSCRIPT-DIR-MISSING" in p for p in report["problems"]
    )
    assert report["missing_transcripts"] == [
        "daily-20260918T000000Z-m000_judge-a_v1.json",
        "daily-20260918T000000Z-m000_judge-b_v1.json",
    ]


def test_plan_bookkeeping_inconsistent_counts_ready(tmp_path):
    plan_obj = _plan(ready=2)
    plan_obj["counts"]["ready"] = 5  # spawn entries say 4
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(
        tdir, [c["case_id"] for c in plan_obj["cases"]], plan_obj["judge_ids"]
    )
    code, report = audit(plan_path, tdir)
    assert code == EXIT_MISMATCH
    assert any(
        "PLAN-INCONSISTENT" in p for p in report["problems"]
    )


def test_empty_plan_is_deterministic_noop_green(tmp_path):
    """Zero READY cases / zero spawn entries is a deterministic NOOP day,
    mirroring prepare_dual_judge semantics ('0 READY is a NOOP, not an
    error'). The audit stays GREEN — the 9/16 failure shape it must catch is
    a plan WITH spawn entries whose transcripts never landed, covered by
    test_mismatch_missing_transcripts / test_half_written_state_*.
    """
    plan_obj = _plan(ready=0)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    code, report = audit(plan_path, tdir)
    assert code == EXIT_GREEN
    assert report["expected_spawn_count"] == 0


def test_main_exit_codes_and_output(tmp_path, capsys):
    plan_obj = _plan(ready=1)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(
        tdir, [plan_obj["cases"][0]["case_id"]], plan_obj["judge_ids"]
    )
    argv = ["--plan", str(plan_path), "--transcripts-dir", str(tdir)]
    assert main(argv) == EXIT_GREEN
    out = capsys.readouterr().out
    assert '"status": "GREEN"' in out
    assert "GREEN" in out

    (tdir / expected_transcript_name(
        plan_obj["cases"][0]["case_id"], "polymarket-judge-b"
    )).unlink()
    argv = ["--plan", str(plan_path), "--transcripts-dir", str(tdir)]
    assert main(argv) == EXIT_MISMATCH
    out = capsys.readouterr().out
    assert '"status": "MISMATCH"' in out

    missing_plan = tmp_path / "nope.json"
    argv = ["--plan", str(missing_plan), "--transcripts-dir", str(tdir)]
    assert main(argv) == EXIT_INPUT_MISSING
    out = capsys.readouterr().out
    assert '"status": "INPUT-MISSING"' in out


@pytest.mark.parametrize(
    "case_id,agent_id,expected",
    [
        ("daily-20260918T000000Z-m000", "polymarket-judge-a",
         "daily-20260918T000000Z-m000_polymarket-judge-a_v1.json"),
        ("edge-sized-v2:20260903T000536Z:3772744", "polymarket-judge-b",
         "edge-sized-v2:20260903T000536Z:3772744_polymarket-judge-b_v1.json"),
    ],
)
def test_transcript_name_contract(case_id, agent_id, expected):
    assert expected_transcript_name(case_id, agent_id) == expected


def test_audit_is_read_only(tmp_path):
    """Audit must never write to the transcript dir or plan path."""
    plan_obj = _plan(ready=1)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(tdir, [plan_obj["cases"][0]["case_id"]], plan_obj["judge_ids"])
    before_plan = plan_path.read_bytes()
    before_names = sorted(p.name for p in tdir.iterdir())
    audit(plan_path, tdir)
    assert plan_path.read_bytes() == before_plan
    assert sorted(p.name for p in tdir.iterdir()) == before_names


def test_canonical_judge_id_naming_accepted(tmp_path):
    """Canonical prepare_dual_judge contract <case>_<judge>_v1.json is the
    primary accepted form; the legacy agent_id form is the fallback."""
    plan_obj = _plan(ready=1)
    plan_path, tdir = _setup(tmp_path, plan_obj)
    cid = plan_obj["cases"][0]["case_id"]
    (tdir / f"{cid}_judge-a_v1.json").write_text("{}", encoding="utf-8")
    (tdir / f"{cid}_judge-b_v1.json").write_text("{}", encoding="utf-8")
    code, report = audit(plan_path, tdir)
    assert code == EXIT_GREEN


def test_malformed_spawn_entry_skipped_with_warn(tmp_path):
    """P3-1 (#265 review): a spawn entry missing both agent_id and judge_id
    is skipped, but a WARN record appears in problems for visibility — and
    does NOT flip the audit to MISMATCH by itself."""
    plan_obj = _plan(ready=1)
    plan_obj["cases"][0]["spawn"].append({"note": "malformed: no ids"})
    plan_path, tdir = _setup(tmp_path, plan_obj)
    _write_transcripts(tdir, [plan_obj["cases"][0]["case_id"]], plan_obj["judge_ids"])
    code, report = audit(plan_path, tdir)
    assert code == EXIT_GREEN
    assert report["status"] == "GREEN"
    # the malformed entry was skipped (still 2 expected, not 3)
    assert report["expected_spawn_count"] == 2
    # ...but the skip is visible as a WARN record
    warn = [p for p in report["problems"] if p.startswith("WARN-")]
    assert len(warn) == 1
    assert "missing both agent_id and judge_id" in warn[0]


def test_malformed_spawn_warn_kept_on_mismatch_report(tmp_path):
    """WARN records also surface on MISMATCH reports without masking the
    blocking problem (WARN never counts as blocking itself)."""
    plan_obj = _plan(ready=1)
    plan_obj["cases"][0]["spawn"].append({"note": "malformed: no ids"})
    plan_path, tdir = _setup(tmp_path, plan_obj)
    # write no transcripts -> MISMATCH
    code, report = audit(plan_path, tdir)
    assert code == EXIT_MISMATCH
    assert report["status"] == "MISMATCH"
    assert any(p.startswith("WARN-") for p in report["problems"])
    assert any(p.startswith("SPAWN-COUNT-MISMATCH") for p in report["problems"])
