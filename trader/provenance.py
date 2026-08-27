"""Issue #104: shared provenance helpers for research runs and eval traces.

Both the T-24 delegation envelope (:func:`trader.k3_dispatch.
build_t24_envelope`) and eval traces need the same three ingredients:
the repo git revision, content hashes for versioned artifacts, and a
fail-closed rule — a provenance component that cannot be captured is
recorded with an explicit ``unavailable:<reason>`` marker instead of
being silently omitted, and completeness checks treat those markers as
missing (never as valid provenance).

Design notes (issue #104 / Kimi review):
- rubric and judge prompt CONTENT lives in git (``evals/research/``);
  traces and envelopes only record references (hashes), never copies.
- Nothing here touches trading/risk/execution authority.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Marker prefix used for fail-closed provenance components. A value
#: starting with this prefix means "capture attempted and failed";
#: completeness checks must treat it as missing.
UNAVAILABLE_PREFIX = "unavailable:"

#: Rubric / judge prompt entities live in git; traces record hashes only.
EVAL_RUBRIC_PATH = REPO_ROOT / "evals" / "research" / "judge-rubric.md"
EVAL_JUDGE_PROMPT_PATH = (
    REPO_ROOT / "evals" / "research" / "judge-prompt-template.md"
)

#: Required provenance keys on every new eval trace (Kimi acceptance 2).
EVAL_TRACE_PROVENANCE_KEYS = (
    "evaluator_revision",
    "rubric_version",
    "judge_prompt_hash",
)


def sha256_hex(text: str) -> str:
    """Deterministic sha256 of a utf-8 string (hex, no dashes)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unavailable(reason: str) -> str:
    return f"{UNAVAILABLE_PREFIX}{reason}"


def git_head_revision(
    repo_root: Path | None = None,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> str:
    """Return ``git rev-parse HEAD`` for *repo_root* (fail-closed).

    Never raises: on any failure (not a repo, git missing, no commits)
    returns an explicit ``unavailable:<reason>`` marker so callers can
    persist the failure durably instead of dropping the field.
    """
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    try:
        proc = runner(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _unavailable(f"git-revision-error:{type(exc).__name__}")
    if proc.returncode != 0:
        return _unavailable("git-revision-failed")
    revision = proc.stdout.strip()
    if not revision:
        return _unavailable("git-revision-empty")
    return revision


def file_sha256(path: Path) -> str:
    """sha256 of a git-tracked file, or an explicit unavailable marker."""
    if not path.is_file():
        return _unavailable(f"missing-file:{path.name}")
    return sha256_hex(path.read_text(encoding="utf-8"))


#: Backwards-compatible private alias (pre-R1 name).
_file_sha256 = file_sha256


def evaluator_provenance_block(
    repo_root: Path | None = None,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, str]:
    """Provenance block for one eval trace (Kimi acceptance 2).

    ``evaluator_revision`` is the git SHA of the repo carrying the
    evaluator code; ``rubric_version`` and ``judge_prompt_hash`` are
    sha256 fingerprints of the git-tracked rubric / judge prompt
    template files. Content stays in git; only hashes travel.
    """
    root = Path(repo_root) if repo_root is not None else REPO_ROOT
    # R1 (Kimi review): derive from the module-level constants so the
    # rubric/prompt paths cannot drift between definition and use.
    rubric_path = (
        EVAL_RUBRIC_PATH if repo_root is None else root / "evals/research/judge-rubric.md"
    )
    judge_path = (
        EVAL_JUDGE_PROMPT_PATH
        if repo_root is None
        else root / "evals/research/judge-prompt-template.md"
    )
    return {
        "evaluator_revision": git_head_revision(root, runner=runner),
        "rubric_version": file_sha256(rubric_path),
        "judge_prompt_hash": file_sha256(judge_path),
    }


def annotate_eval_trace(
    trace: dict[str, Any],
    repo_root: Path | None = None,
    *,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Return a shallow copy of *trace* with a provenance block attached.

    The block is stored under ``trace["provenance"]``; existing keys are
    never overwritten elsewhere in the trace. Idempotent per invocation:
    the block is derived from durable artifacts only.
    """
    annotated = dict(trace)
    annotated["provenance"] = evaluator_provenance_block(
        repo_root, runner=runner
    )
    return annotated


def is_available(value: Any) -> bool:
    """True when *value* is a non-empty, successfully captured marker."""
    return bool(value) and not str(value).startswith(UNAVAILABLE_PREFIX)


def eval_trace_provenance_complete(trace: dict[str, Any]) -> bool:
    """True when every required provenance key is present and available.

    An ``unavailable:*`` marker counts as MISSING (fail-closed): the
    trace cannot be treated as provenance-complete even though the run
    itself completed.
    """
    provenance = trace.get("provenance")
    if not isinstance(provenance, dict):
        return False
    return all(
        is_available(provenance.get(key)) for key in EVAL_TRACE_PROVENANCE_KEYS
    )


def select_bench_eligible_runs(
    run_ids: list[str],
    traces_by_run: dict[str, list[dict[str, Any]]],
) -> tuple[list[str], list[str]]:
    """Split *run_ids* into ``(eligible, incomplete)`` for research-bench.

    Issue #104 / Kimi acceptance 2: an incremental run is eligible for
    the research-bench usable sample pool only when it has at least one
    trace whose provenance block is complete. Runs without a complete
    trace are marked ``incomplete`` and excluded — but this is a pure
    selection function: it never raises, never blocks the caller's main
    flow, and never mutates inputs.
    """
    eligible: list[str] = []
    incomplete: list[str] = []
    for run_id in run_ids:
        traces = traces_by_run.get(run_id) or []
        if any(
            isinstance(t, dict) and eval_trace_provenance_complete(t)
            for t in traces
        ):
            eligible.append(run_id)
        else:
            incomplete.append(run_id)
    return eligible, incomplete
