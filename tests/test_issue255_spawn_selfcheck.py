"""Issue #255: Run 1 spawn completeness self-check (fail-visible).

2026-09-16 21:30 incident (4th failure mode): prepare + blind packet read
succeeded, but the orchestrator finished with ZERO sessions_spawn and a
silent NO_REPLY (77s, run surface ok). Same prompt/code spawned 12/12 fine
on 9/17 — a probabilistic LLM compliance failure with no fail-visible net.

P1 fix is prompt-level (code-level spawn sink is a separate architecture
issue): the sidecar prompt must pin a spawn-count self-check contract —
after spawn, verify spawned_ok == 2 * plan READY count; on mismatch,
status summary MUST carry an explicit `SPAWN-COUNT-MISMATCH` marker and
alert #evolve; silent NO_REPLY closing is banned.
"""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"


def test_prompt_pins_spawn_count_selfcheck_contract() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "Run 1 spawn 完成性自检" in prompt
    assert "Issue #255" in prompt
    # invariant: spawned == 2 * plan READY count
    assert "成功 spawn 计数 == 2 × plan READY 数" in prompt


def test_prompt_pins_mismatch_marker_and_alert() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "SPAWN-COUNT-MISMATCH" in prompt
    assert "#evolve" in prompt
    assert "禁止以 `NO_REPLY` 静默收尾" in prompt


def test_prompt_pins_ready_count_source_compatible_with_d4() -> None:
    # READY count source: prepare stdout summary; fallback is the `read`
    # tool (D4-compatible) — jq / shell JSON parsing stays banned.
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "prepare CLI 的 stdout 汇总" in prompt
    assert "`read` 工具读 judge-plan.json 的 counts.ready" in prompt
    assert "禁止 jq/任何 shell 解析" in prompt


def test_prompt_pins_no_retry_no_escalation_semantics() -> None:
    # Fail-visible only: no retry, no supplemental spawn, no run error
    # escalation — mirrors the existing Run 1 non-fatal / no-retry stance.
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "不重试、不补 spawn、不升级 run error" in prompt
    assert "fail-visible" in prompt


def test_prompt_existing_clauses_untouched() -> None:
    # Zero-relaxation check (#127/#142/#195/#218/#226): key existing
    # clauses still present after the #255 append.
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "**Packet Digest:** sha256:..." in prompt  # #195
    assert "禁止使用 `sessions_spawn` 的 `attachments` 参数" in prompt  # #218
    assert "禁止 `python -c`" in prompt  # #142 D4
    assert "禁止 jq 及任何 shell JSON 解析自查" in prompt  # #226
    assert "--max-batch 6" in prompt  # #226 quota cap
    assert "禁止 `sessions_yield` / 任何等待唤醒" in prompt  # Run 1 closeout
