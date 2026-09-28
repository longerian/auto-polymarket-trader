#!/usr/bin/env python3
"""Issue #322 root fix — deterministic daily-review pipeline entrypoint.

Background: the 21:00 daily-review cron (OpenClaw job ``dec9d961``) failed
repeatedly (9/22–9/27) because the isolated-session LLM improvised
multi-step chained shell on the fly — inline ``python - <<EOF`` heredocs,
``for`` loops over runs/ JSON, chained ``&&`` pipelines — which either
tripped the exec security model or saturated the 1200s run budget
(#297 artifact verifier documented the silent-no-artifact failure mode;
#322 tracks the root cause). Ruling: **freeze the mechanical review steps
into this deterministic script; the LLM orchestration layer only invokes
this single entrypoint and reads its outputs — it must never compose
inline python / loops / chained commands itself.**

What this script does (fully deterministic, read-only except for the
report skeleton; no network, no LLM):

1. **Settlement window stats** — read ``strategy_results`` rows newly
   resolved inside the Beijing-time ``[date 00:00, date+1 00:00)`` window
   from the trader DB (market_id, decision_hit, execution_status,
   realized_pnl, resolved_at, match title).
2. **Canonical cumulative stats** — computed through the authoritative
   ``trader.performance_query.performance_summary`` canonical projection
   (SCOPE_FINAL distinct-markets / hit-rate semantics, issue #82). This is
   the same quantitative entrypoint the ``performance-summary`` CLI uses —
   never a raw ad-hoc ``COUNT(strategy_results)``.
3. **Hindsight pending list** — read-only dump of the ``pending`` array in
   ``data/hindsight-gaps/state.json`` (issue #250 zone). A missing or
   corrupt hindsight zone is reported as an error field, not fatal: the
   settlement stats and report skeleton remain valid.
4. **Daily report skeleton** — write ``memory/reviews/YYYY-MM-DD_daily.md``
   with the statistical sections filled deterministically and explicit
   ``<!-- LLM:FILL:... -->`` placeholder markers where the LLM orchestration
   layer must add attribution / tuning narrative. Idempotent: an existing
   file is never overwritten unless ``--force`` is passed.

``--dry-run`` prints the full structured JSON result and the skeleton but
writes nothing (neither the report nor ``--out``).

Exit codes / statuses (fail-closed: any doubt → nonzero, nothing written)
--------------------------------------------------------------------------
- ``0`` ``OK``         — pipeline succeeded; ``resolved_count`` may be 0
                         (an empty settlement day is a *valid* outcome —
                         the skeleton is still produced) or the report
                         already existed and was left untouched
                         (``skipped_existing``).
- ``2`` ``INPUT_ERROR``— bad ``--date`` format, bad paths.
- ``3`` ``DB_ERROR``   — DB missing/unreadable/corrupt (fail-closed:
                         no report written on a DB error, so a broken DB
                         can never masquerade as an "empty day").
- ``4`` ``WRITE_ERROR``— report write failed.

Usage::

    python scripts/daily_review_pipeline.py
    python scripts/daily_review_pipeline.py --date 2026-09-27
    python scripts/daily_review_pipeline.py --dry-run
    python scripts/daily_review_pipeline.py --force
    python scripts/daily_review_pipeline.py \\
        --db /tmp/t/trader.db --reviews-dir /tmp/t/reviews \\
        --hindsight-dir /tmp/t/hindsight-gaps --out /tmp/t/result.json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.dbpaths import guard_live_db, resolve_db_path  # noqa: E402
from trader.performance_query import (  # noqa: E402
    performance_summary,
)

TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_REVIEWS_DIR = PROJECT_ROOT / "memory" / "reviews"
DEFAULT_HINDSIGHT_DIR = PROJECT_ROOT / "memory" / "data-assets" / "hindsight-gaps"

EXIT_OK = 0
EXIT_INPUT_ERROR = 2
EXIT_DB_ERROR = 3
EXIT_WRITE_ERROR = 4

STATUS_OK = "OK"
STATUS_NO_DATA = "NO_DATA"
STATUS_SKIPPED_EXISTING = "SKIPPED_EXISTING"
STATUS_INPUT_ERROR = "INPUT_ERROR"
STATUS_DB_ERROR = "DB_ERROR"
STATUS_WRITE_ERROR = "WRITE_ERROR"


def beijing_window_utc(date_str: str) -> tuple[str, str]:
    """Return the UTC ISO ``Z`` bounds of the Beijing [00:00,24:00) window
    of ``date_str`` (``YYYY-MM-DD``). Beijing is UTC+8, no DST."""
    from datetime import datetime, timedelta

    day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TZ)
    start_utc = day.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    end_utc = (day + timedelta(days=1)).astimezone(ZoneInfo("UTC")).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    return start_utc, end_utc


def _ro_connect(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def query_day_settlements(
    conn: sqlite3.Connection, start_utc: str, end_utc: str
) -> list[dict[str, Any]]:
    """Newly resolved ``strategy_results`` rows in the window (raw ledger
    view — includes paper_settled and every execution_status; the canonical
    dedup lives in the cumulative stats section). ``resolved_at`` is stored
    as normalized ISO-8601 ``...Z`` UTC text (``_normalize_timestamp``),
    but the window filter deliberately uses a **double-sided
    ``julianday`` comparison** (``julianday(resolved_at) >= julianday(start)
    AND < julianday(end)``) rather than raw lexical text comparison:
    ``julianday`` normalizes legacy drifted timestamp formats so the
    window bounds stay exact even for non-canonical rows (see
    performance_query P3 hardening)."""
    sql = """
    SELECT strategy_results.strategy_id,
           strategy_results.market_id,
           strategy_results.resolved_at,
           strategy_results.winning_outcome,
           strategy_results.decision_hit,
           strategy_results.execution_status,
           strategy_results.realized_pnl,
           markets.title AS market_title
    FROM strategy_results
    LEFT JOIN markets ON markets.market_id = strategy_results.market_id
    WHERE julianday(strategy_results.resolved_at) >= julianday(?)
      AND julianday(strategy_results.resolved_at) < julianday(?)
    ORDER BY strategy_results.resolved_at, strategy_results.strategy_id
    """
    rows = conn.execute(sql, (start_utc, end_utc)).fetchall()
    return [
        {
            "strategy_id": row["strategy_id"],
            "market_id": row["market_id"],
            "resolved_at": row["resolved_at"],
            "winning_outcome": row["winning_outcome"],
            "decision_hit": int(bool(row["decision_hit"])),
            "execution_status": row["execution_status"],
            "realized_pnl": row["realized_pnl"],
            "market_title": row["market_title"],
        }
        for row in rows
    ]


def read_hindsight_pending(hindsight_dir: Path) -> dict[str, Any]:
    """Read-only pending dump from ``state.json``. Missing/corrupt zone is
    reported (error field), never fatal — settlement stats stay valid."""
    state_path = hindsight_dir / "state.json"
    if not hindsight_dir.is_dir() or not state_path.is_file():
        return {
            "pending": [],
            "pending_count": 0,
            "source": str(state_path),
            "error": f"hindsight zone not found at {hindsight_dir}",
        }
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "pending": [],
            "pending_count": 0,
            "source": str(state_path),
            "error": f"failed to read hindsight state.json: {exc}",
        }
    pending = state.get("pending", [])
    if not isinstance(pending, list):
        pending = []
    return {
        "pending": pending,
        "pending_count": len(pending),
        "updated_at": state.get("updated_at"),
        "source": str(state_path),
    }


def render_skeleton(
    date_str: str,
    day_rows: list[dict[str, Any]],
    canonical: dict[str, Any],
    hindsight: dict[str, Any],
) -> str:
    """Deterministic report skeleton: stats filled, LLM sections left as
    explicit placeholder markers."""
    final = canonical["canonical"]["final_production_decision"]
    paper = canonical["canonical"]["paper_cash"]
    hit_rate_pct = (
        f"{float(final['hit_rate']) * 100:.1f}%"
        if final["sample_count"]
        else "n/a"
    )
    hits = sum(r["decision_hit"] for r in day_rows)
    miss_rows = [r for r in day_rows if not r["decision_hit"]]
    lines: list[str] = []
    lines.append(f"# 📊 每日复盘 {date_str}（📝纸盘模式）")
    lines.append("")
    lines.append(
        "> 骨架由 `scripts/daily_review_pipeline.py` 于确定性管线生成"
        "（issue #322 根治）；归因/调优段落由 LLM 编排层填写占位标记。"
    )
    lines.append("")
    lines.append("### 今日结算")
    lines.append(
        f"- 北京时间 {date_str} [00:00,24:00) 窗口："
        f"**{len(day_rows)} 条 strategy_results 新 resolved 行"
        f"（命中 {hits}）**"
    )
    if day_rows:
        lines.append("")
        lines.append("| market_id | 比赛 | hit | execution | pnl | resolved_at |")
        lines.append("|---|---|---|---|---|---|")
        for r in day_rows:
            title = (r["market_title"] or "?").replace("|", "\\|")
            lines.append(
                f"| {r['market_id']} | {title} | {'✅' if r['decision_hit'] else '❌'}"
                f" | {r['execution_status']} | {r['realized_pnl']}"
                f" | {r['resolved_at']} |"
            )
    else:
        lines.append("- 当日无新结算（空窗日为合法结果）")
    lines.append("")
    lines.append("### Canonical 累计")
    lines.append(
        f"- **{final['distinct_markets']} distinct markets，"
        f"{final['hit_count']} 命中，{hit_rate_pct}**"
        f"（口径：performance_query SCOPE_FINAL canonical 投影，"
        f"sample_count={final['sample_count']}；"
        f"decision_cumulative_return={final['decision_cumulative_return']}）"
    )
    lines.append(
        f"- paper_cash：{paper['settled_count']} 笔结算，"
        f"realized_pnl {paper['realized_pnl']} USD"
        f"（另排除重复结算 "
        f"{paper['duplicate_settlements']['excluded_count']}"
        f" 笔 {paper['duplicate_settlements']['excluded_realized_pnl']} USD"
        f"，#296 口径）"
    )
    lines.append("")
    lines.append("### 归因分析")
    if miss_rows:
        lines.append(
            f"<!-- LLM:FILL:ATTRIBUTION 当日 {len(miss_rows)} 个未命中样本待归因："
            + ", ".join(r["market_id"] for r in miss_rows)
            + " -->"
        )
    else:
        lines.append("<!-- LLM:FILL:ATTRIBUTION 当日无未命中样本或空窗，按需说明 -->")
    lines.append("")
    lines.append("### 🔍 Hindsight Gap")
    if hindsight.get("error"):
        lines.append(
            f"- ⚠️ hindsight 状态不可读：{hindsight['error']}（fail-noted，不阻塞）"
        )
    else:
        lines.append(f"- pending 维持 {hindsight['pending_count']} 场")
    lines.append("<!-- LLM:FILL:HINDSIGHT 当日 hindsight 推进/委派情况 -->")
    lines.append("")
    lines.append("### 🎚️ 策略调优")
    lines.append("<!-- LLM:FILL:TUNING 当日调优评估、参数变更、熔断状态 -->")
    lines.append("")
    lines.append("### 📌 遗留观察")
    lines.append("<!-- LLM:FILL:WATCHLIST 遗留观察项 -->")
    lines.append("")
    return "\n".join(lines)


def run_pipeline(args: argparse.Namespace) -> tuple[str, dict[str, Any]]:
    """Returns (exit_code, result_json_dict). Never raises for expected
    failure modes — everything is captured in the structured result."""
    result: dict[str, Any] = {
        "date": args.date,
        "db": str(args.db),
        "dry_run": args.dry_run,
    }
    try:
        start_utc, end_utc = beijing_window_utc(args.date)
    except ValueError as exc:
        result["status"] = STATUS_INPUT_ERROR
        result["error"] = f"bad --date {args.date!r}: {exc}"
        return EXIT_INPUT_ERROR, result
    result["window_utc"] = [start_utc, end_utc]

    db_path = Path(args.db)
    if not db_path.is_file():
        result["status"] = STATUS_DB_ERROR
        result["error"] = f"trader DB not found: {db_path}"
        return EXIT_DB_ERROR, result
    try:
        guard_live_db(db_path)
        conn = _ro_connect(db_path)
        day_rows = query_day_settlements(conn, start_utc, end_utc)
        canonical = performance_summary(conn)
        conn.close()
    except sqlite3.Error as exc:
        result["status"] = STATUS_DB_ERROR
        result["error"] = f"DB read failed: {exc}"
        return EXIT_DB_ERROR, result
    except Exception as exc:  # noqa: BLE001 — fail-closed catch-all (P2-2)
        result["status"] = STATUS_DB_ERROR
        result["error"] = f"unexpected pipeline failure: {type(exc).__name__}: {exc}"
        return EXIT_DB_ERROR, result

    try:
        hindsight = read_hindsight_pending(Path(args.hindsight_dir))
        skeleton = render_skeleton(args.date, day_rows, canonical, hindsight)
    except Exception as exc:  # noqa: BLE001 — fail-closed catch-all (P2-2)
        result["status"] = STATUS_DB_ERROR
        result["error"] = f"unexpected pipeline failure: {type(exc).__name__}: {exc}"
        return EXIT_DB_ERROR, result
    result["day_settlements"] = day_rows
    result["resolved_count"] = len(day_rows)
    result["hit_count"] = sum(r["decision_hit"] for r in day_rows)
    result["canonical"] = canonical
    result["hindsight"] = hindsight
    result["skeleton_bytes"] = len(skeleton.encode("utf-8"))

    report_path = Path(args.reviews_dir) / f"{args.date}_daily.md"
    result["report_path"] = str(report_path)

    if report_path.exists() and not args.force:
        result["status"] = STATUS_SKIPPED_EXISTING
        result["note"] = (
            "report already exists; pass --force to overwrite (idempotent)"
        )
        if args.dry_run:
            # P3-3: dry-run must still surface the skeleton preview even
            # when the report already exists (nothing is written).
            result["skeleton_preview"] = skeleton
            result["note"] = (
                "dry-run: report already exists; nothing written, "
                "skeleton preview shown"
            )
            return EXIT_OK, result
        if args.out:
            try:  # P3-4: OSError handling consistent with the main path
                _write_out(args.out, result)
            except OSError as exc:
                result["status"] = STATUS_WRITE_ERROR
                result["error"] = f"failed to write --out JSON: {exc}"
                return EXIT_WRITE_ERROR, result
        return EXIT_OK, result

    if args.dry_run:
        result["status"] = (
            STATUS_NO_DATA if not day_rows else STATUS_OK
        )
        result["skeleton_preview"] = skeleton
        result["note"] = "dry-run: nothing written"
        return EXIT_OK, result

    try:
        Path(args.reviews_dir).mkdir(parents=True, exist_ok=True)
        _atomic_write_text(report_path, skeleton)
    except OSError as exc:
        result["status"] = STATUS_WRITE_ERROR
        result["error"] = f"failed to write report: {exc}"
        return EXIT_WRITE_ERROR, result

    result["status"] = STATUS_NO_DATA if not day_rows else STATUS_OK
    if args.out:
        try:
            _write_out(args.out, result)
        except OSError as exc:
            result["status"] = STATUS_WRITE_ERROR
            result["error"] = f"failed to write --out JSON: {exc}"
            return EXIT_WRITE_ERROR, result
    return EXIT_OK, result


def _write_out(out_path: str, payload: dict[str, Any]) -> None:
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def _atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically (P2-1): write to a temp file
    in the same directory, then ``os.replace``. A crash mid-write can
    never leave a truncated file at ``path`` — which would otherwise be
    permanently locked in by the SKIPPED_EXISTING idempotency guard."""
    tmp_path = path.with_name(f".{path.name}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)
    except BaseException:
        # never leave a half-written temp file behind
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic daily-review pipeline (issue #322)"
    )
    parser.add_argument(
        "--date",
        default=None,
        help="review date YYYY-MM-DD (default: today, Asia/Shanghai)",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="trader DB path (default: AUTO_POLYMARKET_DB_PATH env or "
        "data/trader.db)",
    )
    parser.add_argument(
        "--reviews-dir",
        default=str(DEFAULT_REVIEWS_DIR),
        help=f"daily report directory (default: {DEFAULT_REVIEWS_DIR})",
    )
    parser.add_argument(
        "--hindsight-dir",
        default=str(DEFAULT_HINDSIGHT_DIR),
        help=f"hindsight-gaps zone (default: {DEFAULT_HINDSIGHT_DIR})",
    )
    parser.add_argument(
        "--out", default=None, help="optional path for the structured JSON"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing report (default: skip, idempotent)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print everything, write nothing (report, --out, dirs)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.date is None:
        from datetime import datetime

        args.date = datetime.now(TZ).strftime("%Y-%m-%d")
    args.db = args.db or resolve_db_path()

    code, result = run_pipeline(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result.get("status")
    print(
        f"daily_review_pipeline: {status} (date={args.date}, "
        f"resolved={result.get('resolved_count', '-')}) exit={code}",
        file=sys.stderr,
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
