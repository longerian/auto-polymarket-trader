"""Issue #368 回归测试：Run 2 投递闸门候选文件清理指令不得依赖 write 空内容。

根因：`daily-review-judge-collect.md`（Run 2 prompt，C5 收尾）原指令要求用
`write` 工具写入空字符串清空 `data/research-bench/.gate-candidate.txt`，但
OpenClaw write 工具拒绝空字符串/纯 whitespace 参数，导致该步骤连续失败 →
cron run 记为 error → failureAlert 误告警。

修复：prompt 指令改为 exec shell 截断（`truncate -s 0` / `: > file`），
同时保留「禁止 exec rm」约束。

本测试为 prompt 契约级回归（该步骤由 prompt 驱动 LLM 执行，无确定性脚本），
参照 tests/test_gap_round8.py 的 prompt 断言模式。
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RUN2_PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"


class TestIssue368GateCandidateCleanup:
    def test_prompt_exists(self) -> None:
        assert RUN2_PROMPT.is_file()

    def test_cleanup_uses_shell_truncation_not_write_empty(self) -> None:
        text = RUN2_PROMPT.read_text(encoding="utf-8")
        # 清理指令必须出现 shell 截断方式
        assert "truncate -s 0" in text, (
            "C5 收尾清理必须指定 exec shell 截断（truncate -s 0 / : > file），"
            "不得依赖 write 工具"
        )

    def test_prompt_forbids_write_empty_string(self) -> None:
        text = RUN2_PROMPT.read_text(encoding="utf-8")
        # 禁止再出现「write 工具写入空字符串」这一必然失败的指令措辞
        assert "写入空字符串覆盖" not in text, (
            "write 工具拒绝空字符串参数，prompt 不得再要求 write 空字符串置空"
        )
        assert "禁止用 `write` 工具写空字符串" in text or "禁止用 `write` 工具写空" in text, (
            "prompt 必须显式禁止用 write 工具写空内容（防止 LLM 回退旧行为）"
        )

    def test_prompt_still_forbids_rm(self) -> None:
        # review P3-3 约束保留：不得用 exec rm 删除候选文件
        text = RUN2_PROMPT.read_text(encoding="utf-8")
        assert "禁止 exec `rm`" in text or "禁止 exec rm" in text
