"""Issue #322 regression: daily-review cron prompt-side hardening contracts.

The 2026-09-22 / 2026-09-23 incidents: the review cron timed out two nights
in a row (single tool call saturating the run-level 1200s budget), and the
2026-09-23 21:28 retry failed outright on an ad-hoc inline shell loop
(`for f in runs/... | python -c json.loads(...)`) that the cron LLM composed
on the fly — a quoting/escaping error, not a repository regression.

These tests pin the prompt-side hard constraints so the fragile patterns
cannot silently return:

- no improvised inline `for ... python -c` loops over runs/ JSON,
- batch runs/ or DB-derived reads must go through a temp .py file in /tmp
  or an existing deterministic script/CLI,
- a single exec's timeoutSeconds must stay well below the run budget of
  1200s, with long phases (hindsight research, settlement search) split
  across multiple short execs.

Production-path style: reads the real repository prompt file (no mocks).
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_prompt_forbids_inline_shell_loops_over_runs() -> None:
    prompt = _read(PROMPT)

    # Issue #338 renamed and strengthened the #322 section: all improvised
    # shell data-fetching is banned, data access goes through script
    # entrypoints only.
    assert "数据获取只经脚本入口" in prompt
    assert "禁止 LLM 直接拼 shell 命令做数据获取" in prompt
    # The historically failing patterns are named concretely.
    assert "内联" in prompt
    assert "heredoc" in prompt
    assert "/tmp" in prompt
    assert "#338" in prompt
    # The #322 incident reference is preserved.
    assert "2026-09-23" in prompt
    assert "#322" in prompt


def test_prompt_provides_safe_alternatives_for_batch_reads() -> None:
    prompt = _read(PROMPT)

    # Issue #338: single deterministic pipeline entrypoint + whitelisted
    # scripts; /tmp scripts are no longer a sanctioned path.
    assert "daily_review_pipeline.py" in prompt
    assert "--step" in prompt
    assert "paper_settle.py" in prompt
    assert "performance-summary" in prompt
    assert "verify_daily_review_artifact.py" in prompt


def test_prompt_caps_single_exec_timeout_below_run_budget() -> None:
    prompt = _read(PROMPT)

    assert "单条 exec 超时预算" in prompt
    # Run-level budget 1200s; single-exec cap pinned at 300s (hard constraint).
    assert "必须 ≤300s" in prompt
    # Anchor the run-level budget figure without binding rationale wording.
    assert "1200" in prompt
    # Long phases must be split across multiple short execs.
    assert "拆分" in prompt
    assert "hindsight" in prompt


def test_new_constraints_do_not_conflict_with_step0_anchor() -> None:
    prompt = _read(PROMPT)

    # The step-0 anchor still defines the run-level budget that the new
    # single-exec guidance refers to (no redefinition or contradiction).
    assert "run_started_at_epoch" in prompt
    assert "timeoutSeconds=1200" in prompt
    # The budget guard's remaining-time check is untouched.
    assert "remaining >= 180" in prompt
