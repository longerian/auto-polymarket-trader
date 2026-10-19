"""hindsight state.json 对账脚本（issue #352）。

背景
----
hindsight-gaps 的 ``state.json`` 中 ``pending → analyzed`` 迁移此前不在任何
代码里，由复盘 agent 手工编辑 state.json。而 attribution 消费侧（复盘
agent 读 delegations-*.jsonl 判断哪些 subject 已完成归因并落盘
attributions/*.json）与手工迁移之间零原子性保障，导致 2026-09-30 出现
1 天漂移（issue #352）。

本脚本以 delegations jsonl + attributions 落盘工件为**事实源**做对账：
凡 ``status=completed_valid`` 且 attribution 工件存在、却仍留在
state.json pending 里的 subject_id，一律迁移到 analyzed。

Scope 纪律（#352 评审约定）：
- 不碰 ``hindsight_staging_lifecycle.py`` 的 pending→staged→promoted 生命周期；
- 默认 dry-run（只报告不动文件），``--apply`` 才落盘；
- 落盘走 tempfile（同目录唯一名）+ ``os.replace`` 原子写，写失败清理
  tmp、绝不残留半写文件（与 daily_review_pipeline.py 的
  ``_atomic_write_text`` 同款清理模式）；
- 对账幂等：重复跑无副作用；
- state.json 缺失/损坏 → fail-closed：结构化报错退出，不写任何文件；
- delegations jsonl 损坏行（非法 JSON）→ 跳过但计数，报告输出显著告警
  （事实源可能不完整）；``--strict`` 下损坏行直接以退出码 2 fail-closed；
- 评审约定（#354 review P3-7 → #436 更新）：daily_review_pipeline 对
  本对账恒以 dry-run 调用（只报告差异，不落盘）——#436 起 pipeline 的
  落盘写路径由 ``hindsight_checkpoint_sync.py`` 承担（自动注册新 error
  market + 自动迁移，见该脚本），本脚本降级为 sync 之后的**对账/审计
  层**：报告 sync 未覆盖的残留漂移，人工 ``--apply`` 仍是兜底修复路径。

用法::

    python3 scripts/reconcile_hindsight_checkpoint.py            # dry-run
    python3 scripts/reconcile_hindsight_checkpoint.py --apply    # 落盘
    python3 scripts/reconcile_hindsight_checkpoint.py --strict   # 损坏行→exit 2
    python3 scripts/reconcile_hindsight_checkpoint.py \
        --data-dir memory/data-assets/hindsight-gaps
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = (
    Path(__file__).resolve().parents[1] / "memory" / "data-assets" / "hindsight-gaps"
)

EXIT_OK = 0
EXIT_STATE_ERROR = 2  # state.json 缺失/损坏 → fail-closed
EXIT_WRITE_ERROR = 3


def collect_consumed_subjects(
    data_dir: Path,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """扫描 delegations-*.jsonl，返回（已消费 subject 表, 损坏行明细）。

    判定标准（事实源）：delegation 记录 ``status=completed_valid`` 且
    对应的 ``attributions/{subject_id}.json`` 工件存在。消费表为
    ``{subject_id: {"source": <jsonl 文件名>, "artifact": <工件路径>}}``。

    同 subject 多次委派时以最新一条 completed_valid 为准；后续失败的
    re-delegation（failed/quarantined 等）**不撤销**已成立的消费事实
    （工件在即消费）。jsonl 按文件名逐行顺序扫描即为时间序。

    非法 JSON 行被跳过并计入损坏行明细（``"文件名:行号"`` 列表）——
    损坏意味着事实源可能不完整，调用方必须在报告中告警（#354 P1-1）。
    """
    consumed: dict[str, dict[str, Any]] = {}
    corrupt_lines: list[str] = []
    for jsonl in sorted(data_dir.glob("delegations-*.jsonl")):
        try:
            text = jsonl.read_text(encoding="utf-8")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                corrupt_lines.append(f"{jsonl.name}:{lineno}")
                continue
            if rec.get("status") != "completed_valid":
                continue
            subject = str(rec.get("subject_id") or "")
            if not subject:
                continue
            artifact = data_dir / "attributions" / f"{subject}.json"
            if not artifact.is_file():
                continue
            consumed[subject] = {
                "source": jsonl.name,
                "artifact": str(artifact),
            }
    return consumed, corrupt_lines


def load_state(state_path: Path) -> dict[str, Any]:
    """读取 state.json；缺失/损坏 → raise ValueError（fail-closed）。"""
    if not state_path.is_file():
        raise ValueError(f"state.json not found at {state_path}")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"failed to read state.json: {exc}") from exc
    if not isinstance(state, dict):
        raise ValueError("state.json root is not a JSON object")
    return state


def _read_attribution_class(artifact_path: Path) -> str | None:
    """从 attribution 工件提取 attribution_class，损坏则返回 None。"""
    try:
        art = json.loads(artifact_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    cls = art.get("attribution_class")
    return str(cls) if cls else None


def reconcile(
    data_dir: Path, *, apply: bool = False, strict: bool = False
) -> dict[str, Any]:
    """对账入口：比对消费事实源与 state.json pending，报告/执行迁移。

    返回结构化结果 dict（供 daily_review_pipeline 前置步骤复用）::

        {
          "status": "OK" | "STATE_ERROR",
          "error": ...,           # 仅 STATE_ERROR 时存在
          "data_dir": str,
          "candidates": [         # 待迁移明细（market、来源、动作）
              {"market_id": ..., "match": ..., "source": ...,
               "action": "pending→analyzed"}
          ],
          "corrupt_lines": [...],  # delegations jsonl 损坏行（"文件:行号"）
          "migrated": int,        # 本次实际迁移数（dry-run 恒为 0）
          "applied": bool,
          "pending_before": int, "pending_after": int,
        }
    """
    result: dict[str, Any] = {
        "data_dir": str(data_dir),
        "candidates": [],
        "corrupt_lines": [],
        "migrated": 0,
        "applied": apply,
        "pending_before": 0,
        "pending_after": 0,
    }
    try:
        state = load_state(data_dir / "state.json")
    except ValueError as exc:
        return {
            **result,
            "status": "STATE_ERROR",
            "error": str(exc),
        }

    pending = state.get("pending", [])
    analyzed = state.get("analyzed", [])
    if not isinstance(pending, list) or not isinstance(analyzed, list):
        return {
            **result,
            "status": "STATE_ERROR",
            "error": "state.json pending/analyzed is not a list",
        }
    result["pending_before"] = len(pending)

    consumed, corrupt_lines = collect_consumed_subjects(data_dir)
    result["corrupt_lines"] = corrupt_lines
    candidates: list[dict[str, Any]] = []
    kept_pending: list[Any] = []
    new_analyzed: list[Any] = []
    for entry in pending:
        subject = str(entry.get("market_id", "")) if isinstance(entry, dict) else ""
        if subject and subject in consumed:
            info = consumed[subject]
            cls = _read_attribution_class(Path(info["artifact"]))
            migrated = dict(entry)
            if cls:
                migrated["class"] = cls
            new_analyzed.append(migrated)
            candidates.append(
                {
                    "market_id": subject,
                    "match": entry.get("match"),
                    "source": info["source"],
                    "action": "pending→analyzed",
                }
            )
        else:
            kept_pending.append(entry)

    result["candidates"] = candidates
    result["pending_after"] = len(kept_pending)

    if apply and candidates:
        # fail-closed-before-write：--strict 且存在损坏行时拒绝写盘（R2 P3）
        if strict and corrupt_lines:
            return {
                **result,
                "status": "STRICT_VIOLATION",
                "error": (
                    "strict 模式拒绝写盘：delegations 损坏行 "
                    + ", ".join(corrupt_lines)
                ),
            }
        state["pending"] = kept_pending
        state["analyzed"] = analyzed + new_analyzed
        state["updated_at"] = datetime.now(UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        try:
            _atomic_write_text(
                data_dir / "state.json",
                json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            )
        except OSError as exc:
            return {**result, "status": "WRITE_ERROR", "error": str(exc)}
        result["migrated"] = len(candidates)
    return {**result, "status": "OK"}


def _atomic_write_text(path: Path, text: str) -> None:
    """原子写：同目录 tempfile（唯一名，避免并发互踩）写入后
    ``os.replace``；任何异常清理 tmp 不残留（对齐 daily_review_pipeline
    的 except BaseException 清理模式，#354 P2-2/P3-6）。"""
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        # never leave a half-written temp file behind
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _render_report(result: dict[str, Any]) -> str:
    """人类可读对账明细（对账明细：market、来源、动作）。"""
    lines: list[str] = []
    if result.get("status") == "STATE_ERROR":
        lines.append(f"❌ state.json 对账失败（fail-closed）：{result['error']}")
        return "\n".join(lines)
    if result.get("status") == "STRICT_VIOLATION":
        lines.append(f"❌ strict 模式拒绝写盘（fail-closed）：{result['error']}")
        return "\n".join(lines)
    lines.append(
        f"对账目录：{result['data_dir']}（applied={result['applied']}）"
    )
    lines.append(
        f"待迁移 {len(result['candidates'])} 场"
        f"（pending {result['pending_before']} → {result['pending_after']}，"
        f"实际迁移 {result['migrated']}）"
    )
    corrupt = result.get("corrupt_lines") or []
    if corrupt:
        # #354 P1-1：损坏行不得静默——事实源可能不完整，必须显著告警
        lines.append(
            f"⚠️ 警告：delegations jsonl 存在 {len(corrupt)} 行损坏行"
            "（已跳过，事实源可能不完整，存在漏迁风险）："
        )
        for loc in corrupt:
            lines.append(f"  - {loc}")
    for c in result["candidates"]:
        lines.append(
            f"- market={c['market_id']} match={c.get('match')}"
            f" 来源={c['source']} 动作={c['action']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="对账 hindsight state.json pending→analyzed（#352，默认 dry-run）"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"hindsight-gaps 数据目录（默认 {DEFAULT_DATA_DIR}）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="落盘迁移（默认 dry-run 只报告不动文件）",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "严格模式：delegations jsonl 存在损坏行时以退出码 2 fail-closed"
            "（默认仅报告告警、退出码 0）"
        ),
    )
    args = parser.parse_args(argv)

    result = reconcile(args.data_dir, apply=args.apply, strict=args.strict)
    print(_render_report(result))
    status = result.get("status")
    if status == "STATE_ERROR":
        return EXIT_STATE_ERROR
    if status == "WRITE_ERROR":
        return EXIT_WRITE_ERROR
    if status == "STRICT_VIOLATION":
        return EXIT_STATE_ERROR
    if args.strict and result.get("corrupt_lines"):
        return EXIT_STATE_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
