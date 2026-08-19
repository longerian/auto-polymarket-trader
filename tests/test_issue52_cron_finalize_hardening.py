"""Issue #52 regression: daily-review cron finalize hardening contracts.

The 2026-08-14 incident: the review cron finished every substantive step,
then the final tuning update died on consecutive incremental edits against
AUTO_TUNING_RULES.md (stale oldText anchors after the first edit mutated
the file). The single tool error escalated to a failed run, cancelled
delivery, and a skipped memory backup (session baaeeddb, 2026-08-14 21:51;
the 2026-08-18 run 275c31d6 hit the same first-edit mismatch and only
survived by re-anchoring — and by re-doing every edit on a second,
diverged copy of the memory tree).

These tests pin the durable contract mirrors to the hardened finalize
semantics so the fragile pattern cannot silently return:

- one whole-file rewrite per memory file (never incremental edits),
- a single mutable copy (the OpenClaw workspace memory tree),
- aggregate report + memory backup ordered BEFORE the tuning rewrite,
- fuse-table format preservation (trader/fuse.py parses it positionally),
- a tail-step failure must not abort the run or cancel delivery.

Production-path style: the tests read the real repository contract files
(no mocks), following the issue #61 mirror-sync precedent in
tests/test_automation.py.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"
MANIFEST = PROJECT_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"
AUTOMATION_DOC = PROJECT_ROOT / "docs" / "automation.md"
LIVE_RULES = PROJECT_ROOT / "memory" / "patterns" / "AUTO_TUNING_RULES.md"

# The fuse-table header trader/fuse.py parses positionally
# (league / status / consecutive-wrong / fuse-expiry / trigger reason).
FUSE_HEADER = "| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_prompt_mandates_whole_file_rewrite_and_forbids_incremental_edits() -> None:
    prompt = _read(PROMPT)

    # The memory-write contract exists and names the incident file.
    assert "记忆文件写入契约" in prompt
    assert "AUTO_TUNING_RULES.md" in prompt
    # Read the full file, then rewrite it once.
    assert "读当前全文" in prompt or "读全文" in prompt
    assert "整文件重写" in prompt
    # Incremental edits on the same file are explicitly forbidden.
    assert "禁止对同一文件做增量 edit" in prompt
    assert "多次写入" in prompt


def test_prompt_pins_single_workspace_authority_for_memory_files() -> None:
    prompt = _read(PROMPT)

    assert "~/.openclaw/workspace/memory/polymarket/" in prompt
    # The repository memory tree is rsync destination only.
    assert "rsync 目的地" in prompt
    assert "绝不直接编辑" in prompt


def test_prompt_preserves_fuse_table_format_contract() -> None:
    prompt = _read(PROMPT)

    # The prompt documents the exact fuse-table columns and the parser.
    assert FUSE_HEADER in prompt
    assert "trader/fuse.py" in prompt
    # ...and the live rules file actually uses that header today, so the
    # documented format matches what the positional parser expects.
    assert FUSE_HEADER in _read(LIVE_RULES)


def test_prompt_orders_report_and_backup_before_tuning_persist() -> None:
    prompt = _read(PROMPT)
    flow = prompt.split("## 完整流程", 1)[1]

    report_at = flow.find("7. 聚合报告")
    backup_at = flow.find("8. 记忆备份")
    tuning_at = flow.find("9. 策略调优落盘")

    assert report_at != -1, "aggregate report step must exist in the flow"
    assert backup_at != -1, "memory backup step must exist in the flow"
    assert tuning_at != -1, "tuning persist step must exist in the flow"
    assert report_at < backup_at < tuning_at, (
        "core outputs (aggregate report, memory backup) must be persisted "
        "before the tuning-rules rewrite, per issue #52"
    )

    # The mid-flow tuning step is analysis-only; persistence is deferred.
    analysis_at = flow.find("6. 策略调优检查")
    assert analysis_at != -1
    assert "仅分析" in flow[analysis_at : analysis_at + 200]


def test_prompt_requires_no_abort_on_finalize_failure() -> None:
    prompt = _read(PROMPT)
    # The prompt wraps CJK lines; compare on a whitespace-stripped view.
    flat = "".join(prompt.split())

    assert "收尾失败不升级" in flat
    assert "不得中止run" in flat
    assert "不得放弃投递" in flat or "不取消投递" in flat


def test_manifest_mirror_carries_finalize_contract() -> None:
    manifest = _read(MANIFEST)
    review_job = manifest.split("Polymarket 每日赛后复盘", 1)[1]

    assert "聚合报告与记忆备份先于调优落盘" in review_job
    assert "整文件重写" in review_job
    assert "禁止对同一文件多次增量 edit" in review_job
    assert "~/.openclaw/workspace/memory/polymarket/" in review_job
    assert "不中止 run、不取消投递" in review_job


def test_automation_doc_mirror_carries_finalize_contract() -> None:
    doc = _read(AUTOMATION_DOC)
    section = doc.split("## Daily review finalize hardening (Issue #52)", 1)[1]

    section = section.split("## ", 1)[0]
    assert "whole-file write" in section
    assert "Single mutable copy" in section
    assert "aggregate report and the memory backup run" in section
    assert "trader/fuse.py" in section
    # The accepted propagation trade-off is documented (fuse authority
    # refreshes at the next backup_memory.sh execution, <= one scan slot).
    assert "≤6h" in section or "<=6h" in section or "6h" in section
