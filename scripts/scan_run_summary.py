#!/usr/bin/env python3
"""scan_run_summary — 收尾统计受测脚本（Issue #385 P2）.

替代 cron 扫描会话收尾时手写的 `cat brief | head -80 && echo ==== && python3 -c ...`
链式命令：那次 zsh 的 `=cmd` 展开把整链打成 exit 1 且 stderr 被吞，报告投递
被劫持（run 20261012T000510Z 案例）。

行为契约：
- stdout 只输出人类可读摘要（brief 头 + 候选行 + scan_batch 进度行）
- 所有错误显式写 stderr 并给出独立 exit code：
    0 = 正常
    2 = run 目录不存在
    3 = candidates.json 缺失或 JSON 解析失败
- 绝不吞错、绝不链式调用其它命令（自身失败即自身 exit code）

用法：
    python scripts/scan_run_summary.py --run 20261012T000510Z [--brief-lines 80]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_RUN_DIR_MISSING = 2
EXIT_CANDIDATES_INVALID = 3


def _load_candidates(run_dir: Path) -> list[dict]:
    path = run_dir / "candidates.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"candidates.json 不存在: {path}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"candidates.json JSON 解析失败: {path}: {exc}")
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("candidates"), list):
        return data["candidates"]
    raise ValueError(f"candidates.json 结构不符合契约（需 list 或 {{candidates: list}}）: {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描 run 收尾统计（Issue #385 P2）")
    parser.add_argument("--run", required=True, help="run id，如 20261012T000510Z")
    parser.add_argument(
        "--repo",
        default=".",
        help="repo 根目录（默认当前目录）",
    )
    parser.add_argument("--brief-lines", type=int, default=80, help="brief 头部行数")
    args = parser.parse_args(argv)

    if not args.run or Path(args.run).name != args.run or args.run in (".", ".."):
        print(f"ERROR: 非法 run id: {args.run!r}", file=sys.stderr)
        return EXIT_RUN_DIR_MISSING

    run_dir = Path(args.repo) / "runs" / args.run
    if not run_dir.is_dir():
        print(f"ERROR: run 目录不存在: {run_dir}", file=sys.stderr)
        return EXIT_RUN_DIR_MISSING

    try:
        candidates = _load_candidates(run_dir)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CANDIDATES_INVALID

    brief_path = run_dir / "research-brief.md"
    brief_lines: list[str] = []
    if brief_path.is_file():
        # 逐行读、读满即停：不整载超大文件（P3-2）
        try:
            with brief_path.open("r", encoding="utf-8") as fh:
                for i, line in enumerate(fh):
                    if i >= args.brief_lines:
                        break
                    brief_lines.append(line.rstrip("\n"))
        except (UnicodeDecodeError, OSError) as exc:
            # 文件存在但坏：按 missing-brief 同级处理，WARN 降级、不吞错也不炸（P2-1）
            print(f"WARN: research-brief.md 读取失败，按缺失处理: {brief_path}: {exc}", file=sys.stderr)
            brief_lines = []
    else:
        print(f"WARN: research-brief.md 不存在: {brief_path}", file=sys.stderr)
    if brief_lines:
        print("## research-brief.md (head %d)" % args.brief_lines)
        for line in brief_lines:
            print(line)

    print("\n## candidates")
    for item in candidates:
        compact = {
            k: item.get(k)
            for k in (
                "candidate_key",
                "market_id",
                "question",
                "home_team",
                "away_team",
                "kickoff_beijing",
                "competition",
            )
            if k in item
        }
        print(json.dumps(compact, ensure_ascii=False))

    research_dir = run_dir / "research"
    # 原始文件计数：含 research 目录下全部 *.json，可能与 candidates 无交集（P3-3 已注明）
    done = sorted(p.stem for p in research_dir.glob("*.json")) if research_dir.is_dir() else []
    total = len(candidates)
    print(
        f"\nscan: research_files={len(done)} total_candidates={total} "
        f"completed_keys={','.join(done) if done else 'none'}"
    )
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
