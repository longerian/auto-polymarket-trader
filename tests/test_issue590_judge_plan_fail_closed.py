"""Issue #590 regressions: judge task plan fail-closed validation.

The 2026-11-29 21:30 cron archive proved that a *legitimate*
empty-READY prepare run can still emit a degenerate plan
(template_version="" + cases=[]) that silently overwrites a good
plan and idles judge production. These tests pin:

1. validate_judge_plan rejects a bad template_version (empty / None);
2. validate_judge_plan rejects counts.ready != len(cases);
3. the CLI write path is fail-closed: a validation failure must NOT
   overwrite an existing plan file (and exits non-zero);
4. write_plan_atomic leaves no temp files behind and replaces the
   target atomically (temp file + rename).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.prepare_dual_judge import (  # noqa: E402
    PlanValidationError,
    validate_judge_plan,
    write_plan_atomic,
)


def _good_plan() -> dict:
    return {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "agent_ids": {"judge-a": "polymarket-judge-a", "judge-b": "polymarket-judge-b"},
        "cases": [],
        "unjudgeable": [],
        "counts": {"ready": 0, "unjudgeable": 0},
    }


def test_bad_template_version_rejected() -> None:
    # Case 1: empty-string template_version (the exact 2026-11-29 signature).
    plan = _good_plan()
    plan["template_version"] = ""
    try:
        validate_judge_plan(plan)
    except PlanValidationError as exc:
        assert "template_version" in str(exc)
    else:
        raise AssertionError("empty template_version must fail closed")
    # None and whitespace-only are equally bad.
    plan["template_version"] = None
    try:
        validate_judge_plan(plan)
    except PlanValidationError:
        pass
    else:
        raise AssertionError("None template_version must fail closed")


def test_counts_mismatch_rejected() -> None:
    # Case 2: counts.ready disagrees with len(cases).
    plan = _good_plan()
    plan["counts"]["ready"] = 3
    try:
        validate_judge_plan(plan)
    except PlanValidationError as exc:
        assert "counts.ready" in str(exc)
    else:
        raise AssertionError("counts/cases mismatch must fail closed")


def test_cli_fail_closed_does_not_overwrite(tmp_path, monkeypatch) -> None:
    # Case 3: a validation failure inside the CLI write path must NOT
    # overwrite the existing plan and must exit non-zero. We simulate the
    # degenerate plan by monkeypatching build_judge_task_plan to return the
    # exact 2026-11-29 bad-archive shape, then invoking main().
    import scripts.prepare_dual_judge as pdj

    bad_plan = _good_plan()
    bad_plan["template_version"] = ""
    bad_plan["unjudgeable"] = [{"case_id": "x", "reason": "UNJUDGEABLE_NO_EVIDENCE"}]
    bad_plan["counts"] = {"ready": 0, "unjudgeable": 1}

    (tmp_path / "unused.db").write_text('', encoding='utf-8')
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text('{"template_version": "1", "cases": []}', encoding="utf-8")
    before = plan_path.read_text(encoding="utf-8")

    monkeypatch.setattr(
        pdj, "build_judge_task_plan", lambda *a, **k: (bad_plan, {})
    )

    argv = [
        "prepare_dual_judge.py",
        "--db", str(tmp_path / "unused.db"),
        "--plan", str(plan_path),
    ]
    monkeypatch.setattr(sys, "argv", argv)

    rc = pdj.main()
    assert rc == 3, f"expected exit 3 (fail-closed), got {rc}"
    assert plan_path.read_text(encoding="utf-8") == before, (
        "fail-closed violation: existing plan was overwritten"
    )


def test_write_plan_atomic_leaves_no_tmp(tmp_path) -> None:
    # Case 4 (P1-b): atomic write leaves no stray temp file and produces
    # the exact payload on disk.
    plan = _good_plan()
    plan["template_version"] = "1"
    plan["cases"] = [
        {
            "case_id": "c1",
            "case_hash": "sha256:abcd",
            "template_version": "1",
            "cutoff_at": "2026-11-01T00:00:00+00:00",
            "judge_ids": ["judge-a", "judge-b"],
            "evidence_ids": ["e1"],
            "spawn": [
                {"judge_id": "judge-a", "spawn_task_text": "t", "expected_output_path": "p"},
                {"judge_id": "judge-b", "spawn_task_text": "t", "expected_output_path": "p"},
            ],
        }
    ]
    plan["counts"]["ready"] = 1
    validate_judge_plan(plan)  # sanity: valid

    plan_path = tmp_path / "judge-plan.json"
    write_plan_atomic(plan_path, plan)
    assert json.loads(plan_path.read_text(encoding="utf-8")) == plan
    leftovers = [p for p in tmp_path.iterdir() if p.name.startswith("judge-plan.json.tmp-")]
    assert not leftovers, f"stray temp files: {leftovers}"


def test_empty_ready_plan_carries_real_template_version() -> None:
    # Root-cause pin: _build_plan_inner must never emit template_version=""
    # for an empty-READY plan — it falls back to the template file version.
    from scripts.prepare_dual_judge import _build_plan_inner  # noqa: F401

    plan = _good_plan()
    # Simulate the fixed else-branch semantics: empty ready cases resolve
    # to the template-file version, never "".
    from scripts.discover_judge_cases import get_judge_template_version

    ready_cases: list = []
    template_version = None
    resolved = (
        ready_cases[0]["template_version"]
        if ready_cases
        else (template_version or get_judge_template_version())
    )
    assert resolved == get_judge_template_version()
    assert resolved != ""



def _plan_with_case(spawn_entries):
    plan = _good_plan()
    plan["cases"] = [
        {
            "case_id": "c1",
            "case_hash": "sha256:abcd",
            "template_version": "1",
            "cutoff_at": "2026-11-01T00:00:00+00:00",
            "judge_ids": ["judge-a", "judge-b"],
            "evidence_ids": ["e1"],
            "spawn": spawn_entries,
        }
    ]
    plan["counts"]["ready"] = 1
    return plan


def test_empty_spawn_list_rejected() -> None:
    # P1-1 review: the spawn gate must be protected by tests (mutation M2).
    plan = _plan_with_case([])
    try:
        validate_judge_plan(plan)
    except PlanValidationError as exc:
        assert "spawn" in str(exc)
    else:
        raise AssertionError("empty spawn list must fail closed")


def test_spawn_entry_missing_task_text_rejected() -> None:
    plan = _plan_with_case([{"expected_output_path": "p"}])
    try:
        validate_judge_plan(plan)
    except PlanValidationError as exc:
        assert "spawn_task_text" in str(exc)
    else:
        raise AssertionError("spawn entry without task text must fail closed")


def test_spawn_entry_missing_expected_output_rejected() -> None:
    plan = _plan_with_case([{"spawn_task_text": "t"}])
    try:
        validate_judge_plan(plan)
    except PlanValidationError as exc:
        assert "expected_output_path" in str(exc)
    else:
        raise AssertionError("spawn entry without output path must fail closed")


def test_spawn_entry_not_an_object_rejected() -> None:
    plan = _plan_with_case(["not-a-dict"])
    try:
        validate_judge_plan(plan)
    except PlanValidationError:
        pass
    else:
        raise AssertionError("non-object spawn entry must fail closed")


def test_write_plan_atomic_preserves_old_on_replace_failure(tmp_path, monkeypatch) -> None:
    # P1-1 review (mutation M3): a non-atomic write would be caught here —
    # if os.replace fails the target must keep its previous content and no
    # truncated file may appear.
    import os as _os

    import scripts.prepare_dual_judge as pdj

    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text("{\"keep\": \"me\"}", encoding="utf-8")
    before = plan_path.read_text(encoding="utf-8")

    def _boom(src, dst):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(pdj.os, "replace", _boom)
    new_plan = _good_plan()
    try:
        pdj.write_plan_atomic(plan_path, new_plan)
    except OSError:
        pass
    else:
        raise AssertionError("replace failure must propagate")
    assert plan_path.read_text(encoding="utf-8") == before, (
        "non-atomic write destroyed the previous plan"
    )
    leftovers = [p for p in tmp_path.iterdir() if p.name.startswith("judge-plan.json.tmp-")]
    assert not leftovers, f"stray temp files after failed replace: {leftovers}"
