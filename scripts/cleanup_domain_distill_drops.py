#!/usr/bin/env python3
"""#373 一次性存量清理：把永久性 drop 的 attribution 文件吸收进 watermark.

背景（issue #373）：domain distiller 的 consumption watermark 原本只吸收
terminal-outcome（consumed）市场；被 drop 的文件不进 watermark，导致
永久不可提炼的文件（league_outside_domain_or_unavailable 等，自 2026-09-26
起 14 个）每晚被重试 + 重报，形成死循环。本修复已让 distiller 在运行期
自动吸收永久性 drop；本脚本负责把**存量**文件一次性灌入 watermark，
使下一晚的 emit-domain-insight 立即归于安静。

安全模型：
- 默认 dry-run：只打印将要写入的 watermark 条目，不落盘
- 显式 --apply 才写；写入为 read-merge-write，与 LessonRegistry
  共享 writer_lock（与 _emit_inner 的持久化路径同一互斥），原子替换
- fail-closed：任何读取/解析错误直接以非零码退出，绝不写半份状态

用法：
    python scripts/cleanup_domain_distill_drops.py            # dry-run
    python scripts/cleanup_domain_distill_drops.py --apply    # 真正写入
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trader.lessons.domain_distiller import (  # noqa: E402
    DISTILL_STATE_FILE,
    _load_consumed_state,
    _save_consumed_state,
    default_attributions_dir,
    default_trader_db,
    is_permanent_drop_reason,
    load_distill_cases,
)


def _validate_state_file(registry_root: Path) -> None:
    """Fail-closed check (#376 review P1-2).

    ``_load_consumed_state`` silently returns ``{}`` when the state
    file exists but cannot be parsed — an --apply run on top of that
    would clobber existing consumed entries. Detect "file exists but
    broken/suspicious" here and abort BEFORE any write. An empty
    object or a payload without a dict ``consumed`` key is suspicious
    because ``_save_consumed_state`` always writes a valid envelope.
    Raises ``ValueError`` on any such condition; returns quietly only
    when the file is absent or provably well-formed.
    """
    path = registry_root / DISTILL_STATE_FILE
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"state file unreadable/corrupt: {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"state file not a JSON object: {path}")
    if "consumed" not in data:
        raise ValueError(f"state file missing 'consumed' key: {path}")
    if not isinstance(data["consumed"], dict):
        raise ValueError(f"state 'consumed' is not an object: {path}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="#373: absorb permanent distiller drops into "
                    "the consumption watermark (dry-run by default)"
    )
    parser.add_argument(
        "--registry", default="data/lesson-registry",
        help="lesson registry root (watermark lives inside it)",
    )
    parser.add_argument("--ledgers-db", default=None)
    parser.add_argument("--attributions-dir", default=None)
    parser.add_argument("--trader-db", default=None)
    parser.add_argument(
        "--apply", action="store_true",
        help="actually write the watermark (default: dry-run)",
    )
    args = parser.parse_args()

    from trader.ledgers import DEFAULT_LEDGERS_PATH

    ledgers_db = Path(args.ledgers_db) if args.ledgers_db else DEFAULT_LEDGERS_PATH
    attributions_dir = (
        Path(args.attributions_dir) if args.attributions_dir
        else default_attributions_dir()
    )
    trader_db = Path(args.trader_db) if args.trader_db else default_trader_db()
    registry_root = Path(args.registry)

    try:
        _validate_state_file(registry_root)
        consumed_state = _load_consumed_state(registry_root)
    except Exception as exc:  # noqa: BLE001 — fail-closed
        print(f"FAIL: cannot read watermark state: {exc}", file=sys.stderr)
        return 2

    try:
        _, report = load_distill_cases(
            ledgers_db,
            attributions_dir=attributions_dir,
            trader_db=trader_db,
            skip_market_ids=frozenset(consumed_state),
        )
    except Exception as exc:  # noqa: BLE001 — fail-closed
        print(f"FAIL: cannot scan attributions: {exc}", file=sys.stderr)
        return 2

    now_iso = datetime.now(tz=timezone.utc).isoformat()
    pending: dict[str, dict[str, str]] = {}
    for entry in report.drops:
        if not is_permanent_drop_reason(entry["reason"]):
            continue
        mid = entry["market_id"]
        if mid in consumed_state or mid in pending:
            continue
        pending[mid] = {
            "at": now_iso,
            "outcome": f"dropped_permanent:{entry['reason']}",
        }

    print(f"registry root       : {registry_root}")
    print(f"attributions dir    : {attributions_dir}")
    print(f"watermark entries   : {len(consumed_state)} (existing)")
    print(f"permanent drops     : {len(pending)} (would absorb)")
    for mid, rec in sorted(pending.items()):
        print(f"  {mid}  ->  {rec['outcome']}")
    transient = [
        e for e in report.drops
        if not is_permanent_drop_reason(e["reason"])
    ]
    print(
        f"transient drops     : {len(transient)} "
        "(left retryable, NOT absorbed)"
    )

    if not pending:
        print("nothing to do — watermark already covers all permanent drops")
        return 0
    if not args.apply:
        print("dry-run: no writes performed (pass --apply to write)")
        return 0

    from trader.lessons.registry import LessonRegistry

    try:
        registry = LessonRegistry(registry_root)
        with registry.writer_lock():
            # re-read under the lock (merge, never clobber a
            # concurrent emit run's terminal outcomes); re-validate
            # fail-closed so a concurrent corrupt write can't slip in
            _validate_state_file(registry_root)
            fresh = _load_consumed_state(registry_root)
            fresh.update(pending)
            _save_consumed_state(registry_root, fresh)
    except Exception as exc:  # noqa: BLE001 — fail-closed
        print(f"FAIL: watermark write aborted: {exc}", file=sys.stderr)
        return 2

    state_path = registry_root / DISTILL_STATE_FILE
    try:
        written = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(
            f"FAIL: post-write verification read failed "
            f"(watermark may not be intact): {exc}",
            file=sys.stderr,
        )
        return 2
    try:
        consumed_len = len(written["consumed"])
    except (KeyError, TypeError) as exc:
        print(
            f"FAIL: post-write verification malformed "
            f"(no consumed mapping): {exc}",
            file=sys.stderr,
        )
        return 2
    print(
        f"applied: watermark now has {consumed_len} "
        f"entries ({len(pending)} absorbed) at {state_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
