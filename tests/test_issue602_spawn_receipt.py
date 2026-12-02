"""Issue #602: judge spawn-receipt 落盘机制（prompt 契约层）。

2026-11-30 22:40 实证形态：Run 1（sidecar）plan 落盘正常但 12 个 judge
spawn 在额度边缘未发出；Run 2（collect）只能靠 plan mtime 判断「今晚
跑没跑 Run 1」，无法区分「plan 新鲜但 spawn 未发生」，静默 NO_REPLY
收尾，judge 空转一晚无人知晓。结构性缺口：spawn 完成性自检
（#255 SPAWN-COUNT-MISMATCH）只输出到状态汇总文本，无机器可读落盘
凭证，Run 2 无法机器判定。

P1 修复为 prompt 契约层（与 #255 同层）：Run 1 在自检后落盘
judge-spawn-receipt.json（唯一写方）；Run 2 C1 新增 receipt 判定子
步骤——receipt 缺失或 spawned_ok 不足时不再静默 NO_REPLY。

Review 修复（PR #609 R1）：mtime 改为 plan_sha256 内容指纹（P1-1，
read 工具拿不到 mtime、时钟不可信）；Run 1 延迟护栏（P1-2，plan 落盘
<10min 且 receipt 缺失视为 Run 1 进行中，不告警不 respawn）；
receipt-missing 显式跳过 C2.5 respawn（P1-3，防与在途 Run 1 双发）；
cron-manifest 部署标记（P2-2，#363 前科）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SIDECAR = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"
COLLECT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-judge-collect.md"
MANIFEST = PROJECT_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"
SHA_TOOL = PROJECT_ROOT / "scripts" / "sha256_file.py"


def test_sidecar_pins_receipt_write_contract() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "Spawn-receipt 落盘" in prompt
    assert "Issue #602" in prompt
    assert "judge-spawn-receipt.json" in prompt
    assert "plan_sha256" in prompt
    assert "expected_spawn_count" in prompt
    assert "spawned_ok" in prompt
    assert "spawn_results" in prompt


def test_sidecar_receipt_hash_not_mtime() -> None:
    # P1-1：内容指纹替代时间戳（read 拿不到 mtime、时钟不可信）
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "plan_sha256" in prompt
    assert "SHA-256" in prompt
    assert "无时钟依赖" in prompt
    assert "plan_mtime" not in prompt


def test_sidecar_receipt_hash_source_d4_exempt() -> None:
    # 哈希来源：sha256_file.py 豁免白名单单命令；其余 shell 解析仍禁
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "sha256_file.py" in prompt
    assert "D4 豁免白名单" in prompt
    assert "禁止 python -c" in prompt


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


def test_collect_receipt_delay_guard() -> None:
    # P1-2：延迟护栏——plan 落盘 <10min 且 receipt 缺失 → Run 1 进行中
    # 不告警不 respawn（429 重试拖至 22:17+ 的实证形态）
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "< 10 分钟" in prompt
    assert "不告警、不 respawn" in prompt


def test_collect_receipt_missing_skips_respawn() -> None:
    # P1-3：真缺失形态显式跳过 C2.5，防与在途 Run 1 双发
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "跳过 C2.5 respawn" in prompt
    assert "双倍" in prompt


def test_collect_receipt_stale_detected_by_hash() -> None:
    # 陈旧 receipt 由 plan_sha256 不一致判定
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "plan_sha256" in prompt
    assert "陈旧" in prompt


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


def test_collect_receipt_corruption_handled() -> None:
    # P3-1 补：损坏（半写 JSON）视同缺失的显式关键词
    prompt = COLLECT.read_text(encoding="utf-8")
    assert "损坏" in prompt


def test_sidecar_existing_clauses_untouched() -> None:
    prompt = SIDECAR.read_text(encoding="utf-8")
    assert "成功 spawn 计数 == 2 × plan READY 数" in prompt
    assert "禁止 `sessions_yield` / 任何等待唤醒" in prompt
    assert "禁止使用 `sessions_spawn` 的 `attachments` 参数" in prompt
    assert "**Packet Digest:** sha256:..." in prompt
    assert "禁止 `python -c`" in prompt


def test_manifest_pins_deploy_markers() -> None:
    # P2-2：#363 前科——prompt 合并后必须同步 live job，manifest 留标记
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert "Issue #602" in manifest
    assert manifest.count("judge-spawn-receipt.json") >= 1
    assert "需同步 live job message" in manifest


def test_sha256_file_tool_matches_stdlib() -> None:
    # D4 豁免小工具正确性：输出与 hashlib 一致
    import hashlib

    target = MANIFEST
    out = subprocess.run(
        [sys.executable, str(SHA_TOOL), str(target)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert out == hashlib.sha256(target.read_bytes()).hexdigest()


def test_sha256_file_tool_missing_file_exit_2() -> None:
    # fail-closed：不可读文件 exit 2 不 crash
    out = subprocess.run(
        [sys.executable, str(SHA_TOOL), "/nonexistent/file"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2
