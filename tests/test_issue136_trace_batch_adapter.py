"""Issue #136 regression: trace-normalization batch adapter + eval sidecar
non-fatal contract.

The 2026-09-01 incident: the daily-review cron's Step 5a asked the Agent to
hand-roll a `for data/eval-traces/raw/*.jsonl` traversal; when the raw dir
was empty, zsh glob semantics (``no matches found`` before ``ls`` even
starts) escalated into a failed run. Per the ChatGPT triage, the fix is a
deterministic Python batch adapter plus explicit failure-domain hardening
for Steps 5/5a/5b/5c — never a shell-loop rephrasing, and no new
architecture (no trading authority / scheduler / live-strategy changes).

Production-path style: CLI behavior is exercised via real subprocess runs
against the actual script (no mocks), and prompt/docs contracts are pinned
against the real repository files, following tests/test_issue52_cron_finalize_hardening.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "scripts" / "normalize_openclaw_trace.py"
PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"  # issue #142 P0-A: eval steps live in the sidecar prompt (Run 1)
RUN2_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"  # issue #226 方案 B: finalize/投递契约载体（Run 2）
EVALS_DOC = (
    PROJECT_ROOT
    / ".agents"
    / "skills"
    / "run-polymarket-daily"
    / "references"
    / "evals.md"
)


def _completed_trace(run_id: str = "run-done") -> str:
    events = [
        {"type": "run_started", "run_id": run_id, "job_id": "job-1"},
        {
            "type": "tool_call_started",
            "run_id": run_id,
            "tool_name": "exec",
            "params": {"command": "python trader.py sync"},
        },
        {"type": "run_ended", "run_id": run_id, "success": True},
    ]
    return "\n".join(json.dumps(e) for e in events) + "\n"


def _active_trace(run_id: str = "run-live") -> str:
    events = [
        {"type": "run_started", "run_id": run_id, "job_id": "job-2"},
        {
            "type": "tool_call_started",
            "run_id": run_id,
            "tool_name": "exec",
            "params": {"command": "python trader.py sync"},
        },
    ]
    return "\n".join(json.dumps(e) for e in events) + "\n"


def _run_batch(raw_dir: Path, normalized_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--raw-dir",
            str(raw_dir),
            "--normalized-dir",
            str(normalized_dir),
            "--skip-if-active",
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )


def _load_normalized(normalized_dir: Path, name: str) -> dict:
    return json.loads((normalized_dir / name).read_text(encoding="utf-8"))


# --- 1/2. empty / missing raw dir → deterministic NOOP, exit 0 ------------


def test_batch_missing_raw_dir_is_noop_exit_zero(tmp_path: Path) -> None:
    result = _run_batch(tmp_path / "no-such-raw", tmp_path / "normalized")
    assert result.returncode == 0
    assert "NOOP" in result.stdout
    assert not (tmp_path / "normalized").exists() or not any(
        (tmp_path / "normalized").glob("*")
    )


def test_batch_empty_raw_dir_is_noop_exit_zero(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    result = _run_batch(raw, tmp_path / "normalized")
    assert result.returncode == 0
    assert "NOOP" in result.stdout
    assert "SUMMARY: total=0 normalized=0 skipped=0 errors=0" in result.stdout


# --- 3. one completed trace → normalized ----------------------------------


def test_batch_normalizes_completed_trace(tmp_path: Path) -> None:
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "run-done.jsonl").write_text(_completed_trace(), encoding="utf-8")
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "NORMALIZE: run-done.jsonl" in result.stdout
    data = _load_normalized(normalized, "run-done.json")
    assert data["facts"]["openclaw"]["run_id"] == "run-done"
    assert data["facts"]["openclaw"]["success"] is True
    assert "SUMMARY: total=1 normalized=1 skipped=0 errors=0" in result.stdout


# --- 4. active-only trace → SKIP, no artifact, exit 0 ---------------------


def test_batch_skips_active_only_trace(tmp_path: Path) -> None:
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "run-live.jsonl").write_text(_active_trace(), encoding="utf-8")
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "SKIP: run-live.jsonl is still active" in result.stdout
    assert not (normalized / "run-live.json").exists()
    assert "SUMMARY: total=1 normalized=0 skipped=1 errors=0" in result.stdout


# --- 5. already normalized unchanged → no reprocessing --------------------


def test_batch_skips_unchanged_normalized_trace(tmp_path: Path) -> None:
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "run-done.jsonl").write_text(_completed_trace(), encoding="utf-8")
    first = _run_batch(raw, normalized)
    assert first.returncode == 0
    # Ensure normalized mtime is strictly older than any raw touch below.
    time.sleep(0.05)
    out = normalized / "run-done.json"
    before = out.read_text(encoding="utf-8")
    before_mtime = out.stat().st_mtime
    second = _run_batch(raw, normalized)
    assert second.returncode == 0
    assert "SKIP: run-done.jsonl already normalized and unchanged" in second.stdout
    assert out.read_text(encoding="utf-8") == before
    assert out.stat().st_mtime == before_mtime
    assert "SUMMARY: total=1 normalized=0 skipped=1 errors=0" in second.stdout


# --- 6. raw gained run_ended after normalization → re-normalize ----------


def test_batch_renormalizes_when_raw_gains_run_ended(tmp_path: Path) -> None:
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    raw_path = raw / "run-done.jsonl"

    # True legacy scenario (Issue #136 review blocker 1): the raw trace was
    # ACTIVE (no run_ended) when a legacy single-trace invocation (without
    # --skip-if-active) produced a normalized artifact with success=None.
    raw_path.write_text(_active_trace("run-done"), encoding="utf-8")
    normalized.mkdir()
    out_path = normalized / "run-done.json"
    legacy = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(raw_path),
            "--output",
            str(out_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stale = _load_normalized(normalized, "run-done.json")
    assert stale["facts"]["openclaw"]["success"] is None

    # Explicit mtime control (no sleep-based timing): the normalized
    # artifact is stamped strictly older than the raw trace update below.
    out_mtime = out_path.stat().st_mtime_ns - 1_000_000_000
    os.utime(out_path, ns=(out_mtime, out_mtime))

    # Later the raw trace gains run_ended (the run finished after the
    # legacy normalization pass). Batch must re-normalize and overwrite
    # the stale success=None artifact.
    raw_path.write_text(
        _active_trace("run-done")
        + json.dumps({"type": "run_ended", "run_id": "run-done", "success": True})
        + "\n",
        encoding="utf-8",
    )
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "RE-NORMALIZE: run-done.jsonl" in result.stdout
    fresh = _load_normalized(normalized, "run-done.json")
    assert fresh["facts"]["openclaw"]["success"] is True
    assert legacy is not None


# --- malformed trace → ERROR status, batch continues, exit 0 --------------


def test_batch_malformed_trace_best_effort_continues(tmp_path: Path) -> None:
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "aaa-broken.jsonl").write_text("{not valid json\n", encoding="utf-8")
    (raw / "zzz-good.jsonl").write_text(_completed_trace("run-good"), encoding="utf-8")
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "ERROR: aaa-broken.jsonl" in result.stderr
    assert "NORMALIZE: zzz-good.jsonl" in result.stdout
    assert "SUMMARY: total=2 normalized=1 skipped=0 errors=1" in result.stdout
    assert (normalized / "zzz-good.json").exists()


# --- per-file I/O failure → ERROR + continue, exit 0 (review blocker 2) ----


def test_batch_output_write_failure_does_not_kill_remaining_traces(
    tmp_path: Path,
) -> None:
    """A write-path failure on ONE output (not the normalize step itself)
    must count as ERROR and never stop the batch: subsequent good traces
    are still normalized and the process still exits 0 with errors>0."""
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "aaa-blocked.jsonl").write_text(
        _completed_trace("aaa-blocked"), encoding="utf-8"
    )
    (raw / "zzz-good.jsonl").write_text(_completed_trace("zzz-good"), encoding="utf-8")
    normalized.mkdir()
    # Make the FIRST output path unwritable: a directory where the file
    # should go → write_text() raises IsADirectoryError inside the per-file
    # boundary (freshness/stat/mkdir/write are all inside try, blocker 2).
    blocked = normalized / "aaa-blocked.json"
    blocked.mkdir()
    # Explicit mtime control: force raw strictly NEWER than the blocked
    # output so the batch takes the RE-NORMALIZE branch and actually
    # attempts the write (instead of SKIP via the freshness check).
    future_ns = blocked.stat().st_mtime_ns + 10_000_000_000
    os.utime(raw / "aaa-blocked.jsonl", ns=(future_ns, future_ns))
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "ERROR: aaa-blocked.jsonl" in result.stderr
    assert "NORMALIZE: zzz-good.jsonl" in result.stdout
    assert (normalized / "zzz-good.json").exists()
    assert "SUMMARY: total=2 normalized=1 skipped=0 errors=1" in result.stdout


def test_batch_stat_failure_does_not_kill_remaining_traces(
    tmp_path: Path,
) -> None:
    """Freshness-check stat() failure on ONE output must also stay inside
    the per-file boundary: ERROR + continue + exit 0."""
    raw, normalized = tmp_path / "raw", tmp_path / "normalized"
    raw.mkdir()
    (raw / "aaa-stat.jsonl").write_text(_completed_trace("aaa-stat"), encoding="utf-8")
    (raw / "zzz-good.jsonl").write_text(_completed_trace("zzz-good"), encoding="utf-8")
    normalized.mkdir()
    # Pre-existing artifact with a dangling sort of existence: a symlink
    # loop makes both exists() and stat() raise OSError inside the
    # freshness branch.
    import os as _os

    loop = normalized / "aaa-stat.json"
    _os.symlink(loop, loop)
    result = _run_batch(raw, normalized)
    assert result.returncode == 0
    assert "ERROR: aaa-stat.jsonl" in result.stderr
    assert "NORMALIZE: zzz-good.jsonl" in result.stdout
    assert "SUMMARY: total=2 normalized=1 skipped=0 errors=1" in result.stdout


def test_single_trace_mode_still_works(tmp_path: Path) -> None:
    trace = tmp_path / "single.jsonl"
    trace.write_text(_completed_trace("run-single"), encoding="utf-8")
    out = tmp_path / "single.json"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(trace),
            "--output",
            str(out),
            "--skip-if-active",
        ],
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )
    assert result.returncode == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["facts"]["openclaw"]["run_id"] == "run-single"
    # And its stdout is still the rendered JSON (no SUMMARY banner).
    assert "SUMMARY:" not in result.stdout


# --- 7. prompt: no Agent-side for-loop over raw/*.jsonl --------------------


def test_prompt_has_no_agent_side_raw_glob_traversal() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "遍历 data/eval-traces/raw/*.jsonl" not in prompt
    assert "data/eval-traces/raw/<run-id>.jsonl" not in prompt


def test_prompt_step5a_retired_no_nightly_invocation() -> None:
    """Issue #323 (方案 A): Step 5a retired from the nightly sidecar run.

    The prompt must carry the retirement note (scripts retained for manual
    provenance tracing) and must NOT contain the old batch CLI / production
    trajectory auto-grading invocations — the nightly report no longer
    emits the daily deterministic trace NOOP line.
    """
    prompt = PROMPT.read_text(encoding="utf-8")
    # Retirement note present, with scripts kept for manual provenance.
    assert "已退役" in prompt
    assert "#323" in prompt
    assert "scripts/normalize_openclaw_trace.py" in prompt
    assert "scripts/run_production_trajectory.py" in prompt
    # Old nightly invocations and artifacts are gone from the prompt.
    assert ".venv/bin/python scripts/normalize_openclaw_trace.py" not in prompt
    assert "--raw-dir data/eval-traces/raw" not in prompt
    assert "--normalized-dir data/eval-traces/normalized" not in prompt
    assert "run_production_trajectory.py --db" not in prompt
    assert "trajectory-latest.json" not in prompt
    # 5b dependency wording updated: no longer "after Trace Normalization".
    assert "Trace Normalization 后执行" not in prompt


# --- 8. prompt: Steps 5/5a/5b/5c non-fatal eval sidecar contract (issue #142 P0-A: asserted against the SIDECAR prompt) -----------


def test_prompt_pins_eval_sidecar_non_fatal_contract() -> None:
    """Issue #226 方案 B 后（#240 双 cron 拆分）：Run 1 持有 Step 5/5a/5b
    的非致命契约（5c/human-review 已迁 Run 2）；Run 2 持有自身收尾链的
    非 fail-closed 放松禁止。fail-closed 语义跨两个 prompt 合计不变。"""
    prompt = PROMPT.read_text(encoding="utf-8")
    flat = "".join(prompt.split())

    assert "evalsidecar非致命契约".replace(" ", "") in flat
    assert "Step5/5a/5b".replace(" ", "") in flat
    assert "best-effort收尾链".replace(" ", "") in flat
    assert "不得中止daily-reviewrun".replace(" ", "") in flat
    assert "不得取消#polymarket最终日报投递".replace(" ", "") in flat
    assert "EvalFAIL本身是业务评估结果" in flat

    # Run 2（collect + finalize + 投递）承接原 Step 5b 后半段/5c 收尾链，
    # 同样禁止把 CLI 失败升级为 run error（非致命语义不因拆分而放松）。
    run2_flat = "".join(RUN2_PROMPT.read_text(encoding="utf-8").split())
    assert "exec失败不得升级为runerror" in run2_flat
    assert "跳过后续对应步骤" in run2_flat


# --- 9. docs mirror consistency --------------------------------------------


def test_evals_doc_mirrors_batch_usage_and_contract() -> None:
    doc = EVALS_DOC.read_text(encoding="utf-8")
    assert "--raw-dir data/eval-traces/raw" in doc
    assert "--normalized-dir data/eval-traces/normalized" in doc
    assert "--skip-if-active" in doc
    # The doc forbids hand-rolled loops, same as the prompt.
    assert "for raw/*.jsonl" in doc  # ...only inside the prohibition sentence
    assert "Do **not** hand-roll" in doc
    # And mirrors the non-fatal sidecar semantics.
    assert "never aborted by the eval sidecar" in doc
