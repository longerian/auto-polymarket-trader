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
    # Read the full file, then write once.
    assert "读当前全文" in prompt or "读全文" in prompt
    # #492-baseline (2026-12-05): the contract now mandates
    # single-write with FULL content carry-over (new = old + delta)
    # and lesson-stats.md switches to incremental edits with a
    # post-write self-check; the old bare "整文件重写" wording was
    # the root cause of the 2026-11-16 ledger truncation (737800e).
    assert "一次写入完成" in prompt
    assert "增量编辑" in prompt
    assert "写后自检" in prompt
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
    # Post-tuning re-propagation (review 4970493821 P0-1).
    assert "二次 backup_memory.sh" in review_job
    assert "下一次 dispatcher invocation" in review_job
    assert "即时可见" in review_job
    assert "留痕不升级" in review_job


def test_automation_doc_mirror_carries_finalize_contract() -> None:
    doc = _read(AUTOMATION_DOC)
    section = doc.split("## Daily review finalize hardening (Issue #52)", 1)[1]

    section = section.split("## ", 1)[0]
    assert "whole-file write" in section
    assert "Single mutable copy" in section
    assert "aggregate report and the memory backup run" in section
    assert "trader/fuse.py" in section
    # Post-tuning re-propagation contract (review 4970493821 P0-1): a
    # best-effort second backup right after the tuning rewrite.
    assert "Post-tuning re-propagation" in section
    assert "NEXT dispatcher invocation" in section
    assert "NOT accepted" in section
    # The old accepted-by-design <=6h fuse-activation-lag trade-off is gone.
    assert "accepted by design" not in section


def test_prompt_mandates_post_tuning_repropagation_for_fuse_visibility() -> None:
    """Review 4970493821 P0-1: immediately after the tuning rewrite the run
    must re-propagate (a second best-effort backup_memory.sh) so a
    review-evening fuse edit is visible to the NEXT dispatcher invocation
    — the contract must not accept <=6h fuse activation lag."""
    prompt = _read(PROMPT)
    flow = prompt.split("## 完整流程", 1)[1]

    tuning_at = flow.find("9. 策略调优落盘")
    reprop_at = flow.find("9a.")
    assert tuning_at != -1, "tuning persist step must exist in the flow"
    assert reprop_at != -1, "post-tuning second propagation step must exist"
    assert reprop_at > tuning_at, (
        "the second propagation must come after the tuning rewrite"
    )

    clause = flow[reprop_at : reprop_at + 900]
    assert "backup_memory.sh" in clause
    assert "trader/fuse.py" in clause
    assert "下一次 dispatcher invocation" in clause
    assert "best-effort" in clause
    # Fuse authority visibility is immediate, not next-scan-slot.
    assert "不可接受" in clause
    # The second propagation failure is non-fatal but must leave a trace.
    flat = "".join(clause.split())
    assert "不中止run" in flat or "不得中止run" in flat
    assert "留痕" in flat


def test_prompt_finalizes_daily_report_at_step7() -> None:
    """Review 4970736571 P1-1: the persisted daily report is finalized by
    step 7 (and backed up at step 8); step 9/9a status must never be
    written back into reviews/YYYY-MM-DD_daily.md — it only reaches the
    execution-status summary of the final delivered message."""
    prompt = _read(PROMPT)

    # The memory-write contract carries the finalized-report rule as item 5.
    assert "日报一次成型" in prompt
    contract = prompt.split("记忆文件写入契约", 1)[1].split("## 完整流程", 1)[0]
    flat = "".join(contract.split())
    # No second write to the daily report file after step 7...
    assert "第7步之后禁止再次写入或改写该文件" in flat
    # ...tail status lives only in the delivered message's summary.
    assert "只进入**最终投递消息**" in flat

    flow = prompt.split("## 完整流程", 1)[1]
    step7 = flow.find("7. 聚合报告")
    assert step7 != -1, "aggregate report step must exist in the flow"
    step7_clause = "".join(flow[step7 : step7 + 400].split())
    # i338 review P3-c: under the dual-write model (pipeline skeleton +
    # LLM finalize) "唯一一次写入" is literally false; pin the accurate
    # post-finalize immutability wording instead.
    assert "LLM定稿写入后不得再改写" in step7_clause

    # The report format notes the delivered summary is the superset that
    # carries the tail steps' final status.
    fmt = prompt.split("## 报告格式", 1)[1]
    fmt_flat = "".join(fmt.split())
    assert "追加第9/9a/9b步的最终状态" in fmt_flat


def test_prompt_routes_step9_status_to_delivery_summary_only() -> None:
    """Steps 9 and 9a must each state that their final status goes to the
    delivered message's execution summary and does NOT rewrite the daily
    report file (review 4970736571 P1-1)."""
    prompt = _read(PROMPT)
    flow = prompt.split("## 完整流程", 1)[1]

    step9 = flow.find("9. 策略调优落盘")
    step9a = flow.find("9a.")
    for start, name in ((step9, "step 9"), (step9a, "step 9a")):
        assert start != -1, f"{name} must exist in the flow"
        flat = "".join(flow[start : start + 700].split())
        assert "最终投递消息" in flat, (
            f"{name} final status must target the delivered message summary"
        )
        assert "不回写" in flat, f"{name} must not rewrite the daily report"


def test_mirrors_pin_delivery_only_tail_status() -> None:
    """Manifest + docs mirrors pin the same contract: tail status goes to
    the delivered summary only, the report file is never rewritten after
    its step-7 write + step-8 backup."""
    manifest = _read(MANIFEST)
    review_job = manifest.split("Polymarket 每日赛后复盘", 1)[1]
    review_job = review_job.split("大标题", 1)[0]
    flat = "".join(review_job.split())
    assert "只记入最终投递消息" in flat
    assert "不再回写" in flat

    doc = _read(AUTOMATION_DOC)
    section = doc.split("## Daily review finalize hardening (Issue #52)", 1)[1]
    section = " ".join(section.split("## ", 1)[0].split())
    assert "Finalized daily report" in section
    assert "never reopen or rewrite" in section
    assert "ONLY in the execution-status summary" in section
    assert "final delivered" in section


def test_no_mirror_accepts_fuse_activation_lag_tradeoff() -> None:
    """No contract mirror may (re)document the <=6h fuse-authority lag as an
    accepted trade-off (review 4970493821 P0-1)."""
    prompt = _read(PROMPT)
    manifest = _read(MANIFEST)
    doc = _read(AUTOMATION_DOC)

    assert "最多滞后一个扫描周期" not in prompt
    assert "熔断语义为天粒度，可接受" not in prompt
    assert "Trade-off, accepted by design" not in doc
    assert "Trade-off, accepted by design" not in manifest
    # And the immediate re-propagation duty lives in the prompt + doc.
    assert "下一次 dispatcher invocation" in prompt
    assert "NEXT dispatcher invocation" in doc
