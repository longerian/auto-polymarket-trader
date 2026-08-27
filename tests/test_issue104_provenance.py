"""Issue #104: provenance regression tests (envelope + eval traces).

Locks Kimi acceptance 1 (envelope provenance/context manifest), 2 (eval
trace provenance + incremental coverage gate) — fail-closed markers are
never treated as complete provenance, and coverage selection never
raises (does not block the main flow).
"""

from __future__ import annotations

import json
from pathlib import Path

from trader.k3_dispatch import (
    ENVELOPE_PROMPT_HASH,
    PROMPT_TEMPLATE_ID,
    T24_DELEGATION_PHASE,
    build_t24_envelope,
    empty_context_manifest,
    research_envelope_provenance,
)
from trader.provenance import (
    EVAL_TRACE_PROVENANCE_KEYS,
    UNAVAILABLE_PREFIX,
    annotate_eval_trace,
    eval_trace_provenance_complete,
    evaluator_provenance_block,
    git_head_revision,
    select_bench_eligible_runs,
    sha256_hex,
)

_SHA = "0" * 40


def _candidate(market_id: str = "market-1", key: str = "epl-a-b"):
    from datetime import UTC, datetime

    from trader.daily import DailyCandidate

    kickoff = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id=market_id,
        event_id="event-1",
        question=f"Will {key} home team win?",
        competition="EPL",
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


def _git_ok() -> str:
    return _SHA


def _git_bad() -> str:
    return f"{UNAVAILABLE_PREFIX}git-revision-failed"


def _read_envelope(msg_path: Path) -> dict:
    return json.loads(msg_path.read_text(encoding="utf-8").split("\n", 1)[1])


# --- envelope provenance (Kimi acceptance 1) ------------------------------


def test_envelope_contains_full_provenance_block(tmp_path: Path) -> None:
    _, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        git_head=_git_ok,
    )
    envelope = _read_envelope(msg_path)
    provenance = envelope["provenance"]
    assert provenance["prompt_template_id"] == PROMPT_TEMPLATE_ID
    assert provenance["prompt_revision"] == _SHA
    assert provenance["config_revision"] == _SHA
    assert provenance["harness_revision"] == _SHA
    # prompt_hash is the sha256 of the frozen envelope header text
    assert provenance["prompt_hash"] == ENVELOPE_PROMPT_HASH
    assert len(provenance["prompt_hash"]) == 64
    assert provenance["model_params"]["model_ref"].startswith("kimi")
    assert provenance["model_params"]["reasoning_effort"] == "medium"
    assert "issue" in provenance and provenance["issue"] == 104


def test_envelope_provenance_fail_closed_but_not_blocking(tmp_path: Path) -> None:
    """git failure → explicit unavailable marker, envelope still written."""
    _, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        git_head=_git_bad,
    )
    envelope = _read_envelope(msg_path)
    provenance = envelope["provenance"]
    assert provenance["config_revision"].startswith(UNAVAILABLE_PREFIX)
    assert provenance["harness_revision"].startswith(UNAVAILABLE_PREFIX)
    assert envelope["phase"] == T24_DELEGATION_PHASE
    assert msg_path.is_file()


def test_envelope_context_manifest_defaults_and_injection(tmp_path) -> None:
    _, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        git_head=_git_ok,
    )
    default_manifest = _read_envelope(msg_path)["context_manifest"]
    assert default_manifest == empty_context_manifest()
    assert default_manifest["memory_entry_ids"] == []
    assert default_manifest["retrieval_queries"] == []
    assert default_manifest["tools"] == []

    _, msg_path2 = build_t24_envelope(
        run_id="run-2",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        git_head=_git_ok,
        context_manifest={
            "memory_entry_ids": ["mem-1", "mem-2"],
            "retrieval_queries": ["home injuries this week"],
            "tools": ["web_search"],
        },
    )
    manifest = _read_envelope(msg_path2)["context_manifest"]
    assert manifest["memory_entry_ids"] == ["mem-1", "mem-2"]
    assert manifest["retrieval_queries"] == ["home injuries this week"]
    assert manifest["tools"] == ["web_search"]
    # references only — no content copies beyond ids/queries/tool names
    assert "note" in manifest


def test_envelope_provenance_deterministic_for_same_git_head() -> None:
    a = research_envelope_provenance(
        model_ref="kimi/k3", git_head=_git_ok
    )
    b = research_envelope_provenance(
        model_ref="kimi/k3", git_head=_git_ok
    )
    assert a == b


def test_prompt_hash_tracks_header_content() -> None:
    from trader import k3_dispatch

    assert k3_dispatch._ENVELOPE_HEADER.strip()
    assert ENVELOPE_PROMPT_HASH == sha256_hex(k3_dispatch._ENVELOPE_HEADER)


def test_real_git_revision_available_in_worktree() -> None:
    """The real checkout must yield a 40-hex SHA, not a fail-closed marker."""
    revision = git_head_revision()
    assert len(revision) == 40
    assert all(c in "0123456789abcdef" for c in revision)


# --- eval trace provenance (Kimi acceptance 2) ----------------------------


def test_annotated_trace_is_provenance_complete() -> None:
    trace = annotate_eval_trace({"case_id": "case-1"})
    assert set(EVAL_TRACE_PROVENANCE_KEYS) <= set(trace["provenance"])
    assert eval_trace_provenance_complete(trace)


def test_trace_without_provenance_is_incomplete() -> None:
    assert not eval_trace_provenance_complete({"case_id": "case-1"})


def test_trace_with_unavailable_marker_is_incomplete() -> None:
    block = dict.fromkeys(EVAL_TRACE_PROVENANCE_KEYS, "abc")
    block["evaluator_revision"] = f"{UNAVAILABLE_PREFIX}git-revision-failed"
    assert not eval_trace_provenance_complete({"provenance": block})


def test_evaluator_block_against_real_repo_files() -> None:
    block = evaluator_provenance_block()
    assert not block["evaluator_revision"].startswith(UNAVAILABLE_PREFIX)
    assert len(block["rubric_version"]) == 64
    assert len(block["judge_prompt_hash"]) == 64


# --- incremental coverage gate (Kimi acceptance 2, non-blocking) ----------


def test_select_bench_eligible_runs_splits_pool() -> None:
    good = annotate_eval_trace({"case_id": "c1"})
    eligible, incomplete = select_bench_eligible_runs(
        ["run-good", "run-bad", "run-none"],
        {
            "run-good": [good],
            "run-bad": [{"case_id": "c2"}],
        },
    )
    assert eligible == ["run-good"]
    assert incomplete == ["run-bad", "run-none"]


def test_select_bench_eligible_runs_never_raises() -> None:
    eligible, incomplete = select_bench_eligible_runs(["r"], {"r": [None, 5]})
    assert eligible == []
    assert incomplete == ["r"]
