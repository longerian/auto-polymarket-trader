"""Issue #142 P0-A regression: daily-review core / sidecar physical split.

Production A/B evidence (2026-09-01): the same 21:00 prompt failed
`error + not-delivered` while a 21:10 rerun with the byte-identical prompt
succeeded — daily-report delivery depended on whether the LLM orchestrator
happened to sample the intended tool plan for the eval sidecar steps.
The fix is structural: eval/judge work moves to a separate fixed cron
(sidecar) so it is physically incapable of cancelling core delivery.

Pinned contracts (issue #142 acceptance):

1. core prompt (`daily-review.md`) contains no Step 5/5a/5b/5c eval
   execution path;
2. sidecar prompt (`daily-review-sidecar.md`) owns those steps and cannot
   write the finalized daily report;
3. the #52 finalize / single-write / backup contracts still hold in core;
4. core `failureAlert.after=1` and the new sidecar job are represented in
   the cron manifest mirror;
5. docs mirror (`docs/automation.md`) documents the split.

Production-path style: reads the real repository contract files (no mocks).
"""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

CORE_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"
SIDECAR_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"
RUN2_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"  # issue #226 方案 B（#240）：Step 5b 后半段（finalize/audit/投递）拆到 Run 2
MANIFEST = PROJECT_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"
AUTOMATION_DOC = PROJECT_ROOT / "docs" / "automation.md"

# Eval execution markers that MUST NOT appear in the core prompt.
EVAL_EXECUTION_MARKERS = (
    "run_continuous_eval.py",
    "normalize_openclaw_trace.py",
    "run_production_trajectory.py",
    "discover_judge_cases.py",
    "polymarket-judge-a",
    "polymarket-judge-b",
    "sessions_spawn",
    "mark_case_completed",
    "blind-packet",
    # human-review notification route is sidecar-only
    "1536535757907566652",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Core prompt has no eval execution path
# ---------------------------------------------------------------------------

def test_core_prompt_has_no_eval_execution_markers() -> None:
    core = _read(CORE_PROMPT)
    leaked = [m for m in EVAL_EXECUTION_MARKERS if m in core]
    assert leaked == [], f"core prompt still contains eval-sidecar markers: {leaked}"


def test_core_prompt_pins_physical_split_notice() -> None:
    core = _read(CORE_PROMPT)
    assert "已物理拆分" in core
    assert "daily-review-sidecar" in core
    assert "禁止执行任何" in core
    # structural isolation replaces the prose-only non-fatal contract
    assert "物理隔离" in core


def test_core_report_format_no_longer_contains_eval_section() -> None:
    core = _read(CORE_PROMPT)
    assert "### 🧪 Agent Production Eval" not in core


# ---------------------------------------------------------------------------
# 2. Sidecar owns the eval steps and cannot touch the finalized report
# ---------------------------------------------------------------------------

def test_sidecar_prompt_owns_eval_steps() -> None:
    """Issue #226 方案 B 拆分后 eval 步骤的契约归属：Run 1（sidecar）持有
    eval/trace/prepare+spawn；mark_case_completed 由 finalize 适配器调用，
    契约迁移到 Run 2（judge-collect）。两个 prompt 合计覆盖原有标记。"""
    run1 = _read(SIDECAR_PROMPT)
    for marker in (
        "run_continuous_eval.py",
        "normalize_openclaw_trace.py",
        "discover_judge_cases.py",
        "polymarket-judge-a",
        "polymarket-judge-b",
    ):
        assert marker in run1, f"Run 1 (sidecar) prompt missing eval marker: {marker}"
    run2 = _read(RUN2_PROMPT)
    for marker in (
        "finalize_dual_judge.py",
        "mark_case_completed",
    ):
        assert marker in run2, f"Run 2 (judge-collect) prompt missing eval marker: {marker}"


def test_sidecar_prompt_cannot_write_finalized_daily_report() -> None:
    sidecar = _read(SIDECAR_PROMPT)
    assert "绝不写入/改写" in sidecar
    # P1 wording regression (subagent review): no inherited "写入当日报告"
    assert "写入当日报告" not in sidecar
    assert "写入当日日报" not in sidecar
    assert "YYYY-MM-DD_daily.md" in sidecar
    assert "零核心权威" in sidecar
    # prerequisites are durable-only; missing prerequisites are NOOP/DEGRADED
    assert "不依赖" in sidecar or "只依赖持久状态" in sidecar
    assert "NOOP/DEGRADED" in sidecar
    # zero-noise NO_REPLY contract
    assert "NO_REPLY" in sidecar


def test_sidecar_keeps_delivery_clean_contracts() -> None:
    """#98/#136 delivery contracts survive the migration verbatim.

    Issue #226 方案 B 拆分后，投递清洗契约（normalized fields、@owner
    human-review、零噪音）的载体是 Run 2（judge-collect）prompt；Run 1
    保留 evolve 投递目标与零噪音 NO_REPLY。
    """
    run1 = _read(SIDECAR_PROMPT)
    assert "1536535757907566652" in run1  # #evolve
    assert "零噪音规则" in run1

    run2 = _read(RUN2_PROMPT)
    assert "1536535757907566652" in run2  # #evolve（逐条投递目标）
    assert "normalized fields" in run2
    assert "零噪音规则" in run2
    assert "<@1124593678384631829>" in run2  # human-review @owner


# ---------------------------------------------------------------------------
# 3. #52 finalize contracts still hold in core
# ---------------------------------------------------------------------------

def test_core_keeps_52_finalize_contract() -> None:
    core = _read(CORE_PROMPT)
    assert "记忆文件写入契约" in core
    # #492-baseline (2026-12-05): write contract updated — single write
    # with full content carry-over; lesson-stats.md goes incremental with
    # a mandatory post-write self-check (root cause 737800e fix).
    assert "一次写入完成" in core
    assert "写后自检" in core
    assert "backup_memory.sh" in core
    assert "日报一次成型" in core


# ---------------------------------------------------------------------------
# 4. Manifest mirror: core failureAlert after=1 + sidecar job
# ---------------------------------------------------------------------------

def _manifest_daily_review_block() -> str:
    manifest = _read(MANIFEST)
    start = manifest.index('- name: "Polymarket 每日赛后复盘"')
    end = manifest.index("- name:", start + 10)
    return manifest[start:end]


def test_manifest_core_has_failure_alert_after_one() -> None:
    block = _manifest_daily_review_block()
    assert "failureAlert:" in block
    assert "after: 1" in block
    assert "1535132427918385212" in block


def test_manifest_has_sidecar_job() -> None:
    manifest = _read(MANIFEST)
    # Anchor on the exact sidecar job header; slice to the next top-level
    # section marker so description length cannot silently shift the window.
    anchor = '- name: "Polymarket 每日复盘 Eval Sidecar'
    start = manifest.index(anchor)
    end = manifest.index("# ============================================================", start)
    block = manifest[start:end]
    assert '"30 21 * * *"' in block
    assert "Asia/Shanghai" in block
    assert "sessionTarget: isolated" in block
    assert "prompts/daily-review-sidecar.md" in block
    assert "1536535757907566652" in block  # delivery → #evolve
    assert "after: 2" in block  # sidecar alert tolerance
    assert "1535132427918385212" in block  # ops alerts → #polymarket
    # separate failure domain: distinct job name/id from core
    assert "Eval Sidecar" in block


def test_manifest_core_and_sidecar_are_separate_jobs() -> None:
    manifest = _read(MANIFEST)
    core_block = _manifest_daily_review_block()
    assert "prompts/daily-review.md" in core_block
    assert "prompts/daily-review-sidecar.md" not in core_block


# ---------------------------------------------------------------------------
# 5. Docs mirror documents the split
# ---------------------------------------------------------------------------

def test_automation_doc_documents_split() -> None:
    doc = _read(AUTOMATION_DOC)
    assert "core / sidecar split (Issue #142 P0-A)" in doc
    assert "daily-review-sidecar.md" in doc
    assert "after: 1" in doc
