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
    PROMPT_TEMPLATE_ID,
    T24_DELEGATION_PHASE,
    build_t24_envelope,
    empty_context_manifest,
    prompt_template_hash,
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
    # R1 (Kimi review): prompt_hash now covers the CONTENT of the
    # git-tracked template file named by PROMPT_TEMPLATE_ID (not the
    # in-code header constant), so id → file → hash round-trips.
    assert provenance["prompt_hash"] == prompt_template_hash()
    assert len(provenance["prompt_hash"]) == 64
    # model_params records provider-default sampling explicitly (no
    # null ambiguity between "default" and "not captured").
    assert (
        provenance["model_params"]["sampling_params"] == "provider-default"
    )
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


def test_prompt_hash_covers_named_template_file() -> None:
    """R1 (Kimi review): id → file → hash must round-trip.

    ``prompt_hash`` is the sha256 of the git-tracked file named by
    ``PROMPT_TEMPLATE_ID`` (aligning with the eval-side rubric hash
    convention); the in-code ``_ENVELOPE_HEADER`` is a fixed preamble
    and is intentionally NOT the hashed entity.
    """
    from trader import k3_dispatch
    from trader.provenance import sha256_hex

    template = (
        k3_dispatch.PROMPT_TEMPLATE_PATH
    )
    assert template.is_file(), f"missing template file: {template}"
    assert (
        prompt_template_hash()
        == sha256_hex(template.read_text(encoding="utf-8"))
    )
    # a missing file records an explicit fail-closed marker
    missing = prompt_template_hash(Path("/nonexistent/delegation.md"))
    assert missing.startswith(UNAVAILABLE_PREFIX)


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


# --- R1 (Kimi review): wiring + DB invariant regressions ------------------


def test_normalize_script_annotates_traces(tmp_path, monkeypatch) -> None:
    """The normalize CLI is the production write path: output must carry
    an evaluator provenance block (acceptance 2 wiring, not library-only)."""
    import subprocess
    import sys

    trace_file = tmp_path / "run.jsonl"
    events = [
        {"event": "run_started", "ts": "2026-08-27T10:00:00Z"},
        {"event": "run_ended", "ts": "2026-08-27T10:01:00Z", "ok": True},
    ]
    trace_file.write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )
    out_file = tmp_path / "normalized" / "run.json"
    proc = subprocess.run(
        [
            sys.executable,
            "scripts/normalize_openclaw_trace.py",
            str(trace_file),
            "--output",
            str(out_file),
        ],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[1]),
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert eval_trace_provenance_complete(payload)


def test_bench_pool_subcommand_splits_runs(tmp_path) -> None:
    """run_research_bench bench-pool is the production eligibility gate."""
    import subprocess
    import sys

    repo = Path(__file__).resolve().parents[1]
    complete = annotate_eval_trace({"case_id": "run-ok"})
    (tmp_path / "run-ok.json").write_text(
        json.dumps(complete), encoding="utf-8"
    )
    (tmp_path / "run-bad.json").write_text(
        json.dumps({"case_id": "run-bad"}), encoding="utf-8"
    )
    out = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "scripts/run_research_bench.py",
            "bench-pool",
            "--traces-dir",
            str(tmp_path),
            "--output",
            str(out),
        ],
        capture_output=True,
        text=True,
        cwd=str(repo),
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["eligible"] == ["run-ok"]
    assert report["incomplete"] == ["run-bad"]
