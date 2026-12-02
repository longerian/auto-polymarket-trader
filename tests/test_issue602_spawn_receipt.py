"""Issue #602: judge spawn-receipt 落盘机制（prompt 契约层）。

2026-11-30 22:40 实证形态：Run 1（sidecar）plan 落盘正常但 12 个 judge
spawn 在额度边缘未发出；Run 2（collect）只能靠 plan mtime 判断「今晚
跑没跑 Run 1」，无法区分「plan 新鲜但 spawn 未发生」，静默 NO_REPLY
收尾，judge 空转一晚无人知晓。结构性缺口：spawn 完成性自检
（#255 SPAWN-COUNT-MISMATCH）只输出到状态汇总文本，无机器可读落盘
凭证，Run 2 无法机器判定。

P1 修复为 prompt 契约层（与 #255 同层）：Run 1 在自检后落盘
judge-spawn-receipt.json（唯一写方）；Run 2 C1 新增 receipt 判定子
步骤——receipt 缺失或 spawned_ok < 2x cases 不再静默 NO_REPLY。
"""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SIDECAR = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"
COLLECT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"


def test_sidecar_pins_receipt_write_contract() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "Spawn-receipt 落盘" in prompt
    assert "Issue #602" in prompt
    assert "judge-spawn-receipt.json" in prompt
    assert "plan_mtime" in prompt
    assert "expected_spawn_count" in prompt
    assert "spawned_ok" in prompt
    assert "spawn_results" in prompt


def test_sidecar_receipt_write_timing_and_tool() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "自检**完成后、写状态汇总前**" in prompt
    assert "`write` 工具" in prompt
    assert "禁止 jq/shell 解析、禁止 python -c" in prompt


def test_sidecar_receipt_single_writer_redline() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "Run 1 唯一写方" in prompt
    assert "不重试、不升级 run error" in prompt
    assert "expected_spawn_count: 0" in prompt


def test_collect_pins_receipt_gate() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "Spawn-receipt 判定（Issue #602，C1 强制子步骤）" in prompt
    assert "judge-spawn-receipt.json" in prompt
    assert "SPAWN-RECEIPT-MISSING" in prompt
    assert "禁止静默 NO_REPLY" in prompt


def test_collect_receipt_missing_paths_to_alerting_exit() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "COLLECT ok=0 且 missing>0" in prompt


def test_collect_receipt_stale_detection() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "视同 receipt 缺失" in prompt
    assert "plan_mtime" in prompt


def test_collect_receipt_partial_paths_to_respawn() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "C2.5 respawn" in prompt


def test_collect_redlines_untouched() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "receipt 只由 Run 1 写、本 run 只读" in prompt
    assert "不等待、不轮询" in prompt


def test_collect_existing_c1_clauses_untouched() -> None:
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "mtime 早于今天 21:00 北京时间" in prompt
    assert "C1 plan 陈旧/缺失/空 cases" in prompt


def test_sidecar_existing_clauses_untouched() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "成功 spawn 计数 == 2 × plan READY 数" in prompt
    assert "禁止 `sessions_yield` / 任何等待唤醒" in prompt
    assert "禁止使用 `sessions_spawn` 的 `attachments` 参数" in prompt
    assert "**Packet Digest:** sha256:..." in prompt
    assert "禁止 `python -c`" in prompt
