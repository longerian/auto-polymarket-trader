"""hindsight checkpoint 登记入口脚本（issue #436）。

背景
----
``reconcile_hindsight_checkpoint.py``（#352/#354）只治标：它以
delegations jsonl + attributions 工件为事实源对账 pending→analyzed
漂移，但 daily_review_pipeline 对它恒 dry-run（#354 评审约定），
``--apply`` 落盘是人工路径；而**新 error market 注册进 state.json
pending 更是从未有过代码入口**——结算后识别出的 miss 市场此前靠复盘
agent 手工编辑 state.json，导致 checkpoint 每日漂移反复复发
（2026-10-14 至 10-19 连续 5 日，均靠手工 reconcile --apply +
手工补登记追平）。

本脚本是根治写路径：以「结算 DB（当日新 resolved 的 decision miss）
+ delegations-*.jsonl + attributions/*.json 工件」为事实源，一次性完成：

1. **注册**：结算窗口内 decision miss 的 market（且 state.json 中
   尚未登记，无论 pending 还是 analyzed）→ 追加进 ``pending``，
   条目结构与既有手工条目一致（market_id/match/date/note）；
2. **迁移**：attribution 已消费（delegation ``completed_valid`` 且
   ``attributions/{market_id}.json`` 工件存在）却仍留 pending 的
   subject → 迁入 ``analyzed``（消费判定与 reconcile 脚本完全同源，
   复用 ``collect_consumed_subjects``，两者永不各说各话）。

为什么不改造 reconcile_hindsight_checkpoint.py 而另起新脚本：
reconcile 在 #354 评审约定中是**对账/审计层**（pipeline 恒 dry-run、
只报告差异），把它升级为 pipeline 的自动写路径会推翻既有评审约定、
并把审计与写入耦合进同一入口；新脚本通过复用其
``collect_consumed_subjects`` / ``load_state`` / ``_atomic_write_text``
保持判定与原子写行为完全一致（单一事实源），审计层照旧独立保留。

Scope 纪律（#436）：
- 不碰 ``hindsight_staging_lifecycle.py`` 的 pending→staged→promoted
  生命周期，不动 pending drain 逻辑本身；
- 不扩 state.json schema（注册条目字段与现有 pending 条目一致）；
- 原子写（同目录 tempfile + ``os.replace``）、幂等（重复跑零变更、
  零变更不落盘）、fail-closed（state.json 缺失/损坏 → 结构化报错
  退出码非 0、零写入）；
- delegations jsonl 损坏行（非法 JSON）→ 跳过但计数并显著告警
  （事实源可能不完整）；``--strict`` 下损坏行直接以退出码 2
  fail-closed（拒绝写盘）。

用法::

    python3 scripts/hindsight_checkpoint_sync.py --date 2026-10-19   # dry-run
    python3 scripts/hindsight_checkpoint_sync.py --date 2026-10-19 --apply
    python3 scripts/hindsight_checkpoint_sync.py --date 2026-10-19 --strict
    python3 scripts/hindsight_checkpoint_sync.py \\
        --data-dir memory/data-assets/hindsight-gaps --db data/trader.db
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCRIPTS_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = SCRIPTS_DIR.parent / "memory" / "data-assets" / "hindsight-gaps"
DEFAULT_DB = SCRIPTS_DIR.parent / "data" / "trader.db"
TZ = ZoneInfo("Asia/Shanghai")

# 与 reconcile_hindsight_checkpoint.py 同目录互载（scripts/ 不是包）
import importlib.util as _ilu  # noqa: E402

_RECONCILE_PATH = SCRIPTS_DIR / "reconcile_hindsight_checkpoint.py"
_recon_spec = _ilu.spec_from_file_location(
    "reconcile_hindsight_checkpoint", _RECONCILE_PATH
)
reconcile_hindsight_checkpoint = _ilu.module_from_spec(_recon_spec)
_recon_spec.loader.exec_module(reconcile_hindsight_checkpoint)

_collect_consumed_subjects = reconcile_hindsight_checkpoint.collect_consumed_subjects
_load_state = reconcile_hindsight_checkpoint.load_state
_read_attribution_class = reconcile_hindsight_checkpoint._read_attribution_class
_atomic_write_text = reconcile_hindsight_checkpoint._atomic_write_text

EXIT_OK = 0
EXIT_STATE_ERROR = 2  # state.json 缺失/损坏 / strict 违约 → fail-closed
EXIT_WRITE_ERROR = 3
EXIT_DB_ERROR = 4


def _beijing_date(resolved_at: str, fallback: str) -> str:
    """resolved_at（ISO ...Z UTC）→ 北京日期 YYYY-MM-DD。

    解析失败时回退到复盘日 ``fallback``（delegation 工件里的 date
    语义即北京结算日，宁可降级也不 fail 整个注册）。"""
    try:
        dt = datetime.fromisoformat(resolved_at.replace("Z", "+00:00"))
        return dt.astimezone(TZ).strftime("%Y-%m-%d")
    except ValueError:
        return fallback


def build_pending_entry(miss: dict[str, Any], review_date: str) -> dict[str, Any]:
    """构造与现有手工条目结构一致的 pending 登记条目。"""
    market_id = str(miss["market_id"])
    resolved_at = str(miss.get("resolved_at") or "")
    outcome = miss.get("winning_outcome") or "?"
    note = (
        f"new error market resolved {resolved_at} ({outcome}, decision miss); "
        f"auto-registered by hindsight_checkpoint_sync (#436); awaiting drain"
    )
    return {
        "market_id": market_id,
        "match": str(miss.get("market_title") or market_id),
        "date": _beijing_date(resolved_at, review_date),
        "note": note,
    }


def sync(
    data_dir: Path,
    misses: list[dict[str, Any]],
    *,
    review_date: str = "",
    apply: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    """同步入口：注册新 error market + 迁移已消费 pending。

    ``misses`` 为当日结算窗口内 decision miss 行（与
    daily_review_pipeline.query_day_settlements 返回结构一致；独立 CLI
    由 main() 从结算 DB 查询）。返回结构化结果 dict::

        {
          "status": "OK" | "STATE_ERROR" | "STRICT_VIOLATION"
                    | "WRITE_ERROR",
          "error": ...,            # 仅非 OK 时存在
          "data_dir": str,
          "registered": [          # 新登记明细
              {"market_id": ..., "match": ..., "date": ...}
          ],
          "migrated": [            # pending→analyzed 明细
              {"market_id": ..., "match": ..., "source": ...}
          ],
          "corrupt_lines": [...],  # delegations jsonl 损坏行
          "applied": bool, "written": bool,
          "pending_before": int, "pending_after": int,
        }
    """
    result: dict[str, Any] = {
        "data_dir": str(data_dir),
        "registered": [],
        "migrated": [],
        "corrupt_lines": [],
        "applied": apply,
        "written": False,
        "pending_before": 0,
        "pending_after": 0,
    }
    try:
        state = _load_state(data_dir / "state.json")
    except ValueError as exc:
        return {**result, "status": "STATE_ERROR", "error": str(exc)}

    state_path = data_dir / "state.json"
    # 过渡期并发防护（P3-1）：load 与 write 之间若 state.json 被并发修改
    # （如复盘 agent 手工编辑），拒绝写盘避免 last-write-wins 丢写
    try:
        mtime_before = state_path.stat().st_mtime_ns
    except OSError as exc:
        return {**result, "status": "STATE_ERROR", "error": str(exc)}

    pending = state.get("pending", [])
    analyzed = state.get("analyzed", [])
    if not isinstance(pending, list) or not isinstance(analyzed, list):
        return {
            **result,
            "status": "STATE_ERROR",
            "error": "state.json pending/analyzed is not a list",
        }
    result["pending_before"] = len(pending)

    # 去重口径：market_id 已出现在 pending 或 analyzed 任一处即视为已登记
    known_ids = {
        str(e.get("market_id"))
        for e in pending + analyzed
        if isinstance(e, dict) and e.get("market_id")
    }

    # ① 注册：结算 DB 中的 decision miss 且未登记 → 追加 pending
    new_entries: list[dict[str, Any]] = []
    for miss in misses:
        market_id = str(miss.get("market_id") or "")
        if not market_id or market_id in known_ids:
            continue
        entry = build_pending_entry(miss, review_date)
        new_entries.append(entry)
        known_ids.add(market_id)
        result["registered"].append(
            {
                "market_id": entry["market_id"],
                "match": entry["match"],
                "date": entry["date"],
            }
        )

    # ② 迁移：消费判定与 reconcile 完全同源（completed_valid + 工件存在）
    consumed, corrupt_lines = _collect_consumed_subjects(data_dir)
    result["corrupt_lines"] = corrupt_lines

    pending_after_registration = pending + new_entries
    # P3-2：analyzed 中已存在的 market_id 不再重复迁移（病态双登记防御）
    analyzed_ids = {
        str(e.get("market_id"))
        for e in analyzed
        if isinstance(e, dict) and e.get("market_id")
    }
    kept_pending: list[Any] = []
    new_analyzed: list[Any] = []
    for entry in pending_after_registration:
        subject = str(entry.get("market_id", "")) if isinstance(entry, dict) else ""
        if not subject:
            kept_pending.append(entry)
        elif subject in analyzed_ids and subject in consumed:
            # P3-2：病态双登记（已消费且已在 analyzed）→ 从 pending 移除、
            # 不重复追加 analyzed（去重，不产生重复条目）；未消费的
            # pending 副本保留，避免静默丢失待归因跟踪
            result["migrated"].append(
                {
                    "market_id": subject,
                    "match": entry.get("match"),
                    "source": "dedup_already_analyzed",
                }
            )
        elif subject in consumed:
            info = consumed[subject]
            cls = _read_attribution_class(Path(info["artifact"]))
            migrated_entry = dict(entry)
            if cls:
                migrated_entry["class"] = cls
            new_analyzed.append(migrated_entry)
            result["migrated"].append(
                {
                    "market_id": subject,
                    "match": entry.get("match"),
                    "source": info["source"],
                }
            )
        else:
            kept_pending.append(entry)
    result["pending_after"] = len(kept_pending)

    # 去重迁移仅改变 pending（无 new_analyzed），也计入变更触发落盘
    changed = bool(new_entries or new_analyzed or result["migrated"])
    if not (apply and changed):
        return {**result, "status": "OK"}

    # fail-closed-before-write：--strict 且存在损坏行时拒绝写盘
    if strict and corrupt_lines:
        return {
            **result,
            "status": "STRICT_VIOLATION",
            "error": (
                "strict 模式拒绝写盘：delegations 损坏行 "
                + ", ".join(corrupt_lines)
            ),
        }

    # 写前复核 mtime：并发修改 → 拒写（零写入）
    try:
        if state_path.stat().st_mtime_ns != mtime_before:
            return {
                **result,
                "status": "WRITE_ERROR",
                "error": (
                    "state.json 在本次同步期间被并发修改（mtime 变化），"
                    "拒绝写盘避免丢写"
                ),
            }
    except OSError as exc:
        return {**result, "status": "WRITE_ERROR", "error": str(exc)}

    state["pending"] = kept_pending
    state["analyzed"] = analyzed + new_analyzed
    state["updated_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        _atomic_write_text(
            state_path,
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        )
    except OSError as exc:
        return {**result, "status": "WRITE_ERROR", "error": str(exc)}
    result["written"] = True
    return {**result, "status": "OK"}


def _render_report(result: dict[str, Any]) -> str:
    lines: list[str] = []
    status = result.get("status")
    if status == "STATE_ERROR":
        lines.append(f"❌ state.json 同步失败（fail-closed）：{result['error']}")
        return "\n".join(lines)
    if status == "STRICT_VIOLATION":
        lines.append(f"❌ strict 模式拒绝写盘（fail-closed）：{result['error']}")
        return "\n".join(lines)
    if status == "WRITE_ERROR":
        lines.append(f"❌ state.json 写入失败：{result['error']}")
        return "\n".join(lines)
    lines.append(
        f"同步目录：{result['data_dir']}（applied={result['applied']}）"
    )
    lines.append(
        f"新登记 {len(result['registered'])} 场，迁移 "
        f"{len(result['migrated'])} 场"
        f"（pending {result['pending_before']} → {result['pending_after']}）"
    )
    corrupt = result.get("corrupt_lines") or []
    if corrupt:
        lines.append(
            f"⚠️ 警告：delegations jsonl 存在 {len(corrupt)} 行损坏行"
            "（已跳过，事实源可能不完整，存在漏迁风险）："
        )
        for loc in corrupt:
            lines.append(f"  - {loc}")
    for r in result["registered"]:
        lines.append(f"- [注册] market={r['market_id']} match={r['match']}")
    for m in result["migrated"]:
        lines.append(
            f"- [迁移] market={m['market_id']} match={m.get('match')}"
            f" 来源={m['source']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="hindsight checkpoint 登记同步（#436，默认 dry-run）"
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"hindsight-gaps 数据目录（默认 {DEFAULT_DATA_DIR}）",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB,
        help=f"结算 DB 路径（默认 {DEFAULT_DB}）",
    )
    parser.add_argument(
        "--date",
        required=True,
        help="复盘日 YYYY-MM-DD（北京时区 [00:00,24:00) 结算窗口）",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="落盘同步（默认 dry-run 只报告不动文件）",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="严格模式：delegations jsonl 存在损坏行时以退出码 2 "
        "fail-closed（默认仅告警、退出码 0）",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=1,
        help="注册扫描回看天数（含复盘日；#595：run 缺席日/深夜结算的 "
        "miss 需要 >1 天回看才能被注册；默认 1 = 仅当日窗口，与历史 "
        "行为一致；daily_review_pipeline 内部传 14）",
    )
    args = parser.parse_args(argv)

    # 复用 daily_review_pipeline 的窗口换算与结算查询（单一查询口径；
    # 按路径互载，避免与 pipeline 的模块级互载成环）
    _pipe_spec = _ilu.spec_from_file_location(
        "daily_review_pipeline", SCRIPTS_DIR / "daily_review_pipeline.py"
    )
    _pipe = _ilu.module_from_spec(_pipe_spec)
    _pipe_spec.loader.exec_module(_pipe)
    beijing_window_utc = _pipe.beijing_window_utc
    query_day_settlements = _pipe.query_day_settlements
    _query_backlog = getattr(_pipe, "query_backlog_settlements", None)

    if not args.db.is_file():
        print(f"❌ trader DB not found: {args.db}", file=sys.stderr)
        return EXIT_DB_ERROR
    import sqlite3

    try:
        conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        start_utc, end_utc = beijing_window_utc(args.date)
        day_rows = query_day_settlements(conn, start_utc, end_utc)
        # #595 回看扫描：覆盖 run 缺席日与深夜结算（与 pipeline 同一入口）
        lookback_days = max(1, int(args.lookback_days or 1))
        if lookback_days > 1 and _query_backlog is not None:
            from datetime import datetime, timedelta
            from zoneinfo import ZoneInfo

            day = datetime.strptime(args.date, "%Y-%m-%d").replace(
                tzinfo=_pipe.TZ
            )
            since = day - timedelta(days=lookback_days - 1)
            since_utc = since.astimezone(ZoneInfo("UTC")).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
            day_rows = _query_backlog(conn, since_utc, end_utc)
        conn.close()
    except (sqlite3.Error, ValueError) as exc:
        print(f"❌ 结算 DB 读取失败（fail-closed）：{exc}", file=sys.stderr)
        return EXIT_DB_ERROR

    misses = [r for r in day_rows if not r["decision_hit"]]
    result = sync(
        args.data_dir,
        misses,
        review_date=args.date,
        apply=args.apply,
        strict=args.strict,
    )
    print(_render_report(result))
    status = result.get("status")
    if status in ("STATE_ERROR", "STRICT_VIOLATION"):
        return EXIT_STATE_ERROR
    if status == "WRITE_ERROR":
        return EXIT_WRITE_ERROR
    # strict 退出码 2 仅在本会话存在潜在写入时触发（与 sync 内部
    # STRICT_VIOLATION 语义一致；dry-run/零变更时只告警不罚退出码）
    if (
        args.strict
        and result.get("corrupt_lines")
        and args.apply
        and (result.get("registered") or result.get("migrated"))
    ):
        return EXIT_STATE_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
