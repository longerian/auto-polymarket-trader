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
   Since #436 the checkpoint **write path is automated**: right after
   the settlement read, ``hindsight_checkpoint_sync.py`` registers the
   day's decision-miss markets into ``pending`` and migrates consumed
   (attribution-complete) subjects to ``analyzed`` — atomically,
   idempotently, fail-closed. ``reconcile_hindsight_checkpoint.py``
   stays a **dry-run audit layer** after the sync step (it only reports
   residual drift, never writes), replacing the manual
   reconcile+手工补登记 loop that caused the daily checkpoint drift.
4. **Daily report skeleton** — write the workspace-authoritative
   ``~/.openclaw/workspace/memory/polymarket/reviews/YYYY-MM-DD_daily.md``
   with the statistical sections filled deterministically and explicit
   ``<!-- LLM:FILL:... -->`` placeholder markers where the LLM orchestration
   layer must add attribution / tuning narrative. Idempotent: an existing
   file is never overwritten unless ``--force`` is passed.
5. **T-2 dual-lane capacity check** (issue #338, prompt step 6b) —
   deterministic SQL aggregation over ``automation_runs(kind='t2')`` for
   the Beijing-day window: per-slot peak, full status distribution
   (scheduled/running/completed/failed/missed), drained/not_drained
   metrics, fresh critical ``t2_capacity_*`` diagnostics, and the
   three-part scale-up verdict.
6. **Market-favorite baseline control line** (prompt step 7 「📈 胜率追踪」)
   — computed through ``trader.reporting_baseline`` (cumulative canonical
   projection), rendered via ``format_control_line``; coverage gaps are
   reported honestly, never estimated.
7. **Memory backup** (prompt steps 8/9a, ``--step backup``) — invoke
   ``backup_memory.sh`` as a subprocess and report its exit code and
   output tail. The script itself stays the single rsync+commit authority.

``--step`` selects a subset (default ``all`` = stats + t2-capacity +
baseline; ``backup`` always runs alone because it writes to the repo).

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
- ``5`` ``BACKUP_ERROR`` — backup step: script missing/failed.
- ``6`` ``INTERNAL_ERROR`` — unexpected non-DB exception outside the
                       DB read stage (e.g. skeleton rendering). Distinct
                       from ``DB_ERROR`` so triage does not chase the DB
                       when the DB itself was read fine; still fail-closed
                       (nothing written).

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
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# #352：复用同目录对账脚本入口（默认 dry-run，只报告 pending→analyzed
# 漂移差异，不落盘）。scripts/ 不是包，用 importlib 按路径加载。
import importlib.util as _ilu  # noqa: E402

from trader.dbpaths import guard_live_db, resolve_db_path  # noqa: E402
from trader.performance_query import (  # noqa: E402
    performance_summary,
)
from trader.reporting_baseline import (  # noqa: E402
    baseline_stats,
    format_control_line,
)

_RECONCILE_PATH = Path(__file__).with_name("reconcile_hindsight_checkpoint.py")
_recon_spec = _ilu.spec_from_file_location(
    "reconcile_hindsight_checkpoint", _RECONCILE_PATH
)
reconcile_hindsight_checkpoint = _ilu.module_from_spec(_recon_spec)
_recon_spec.loader.exec_module(reconcile_hindsight_checkpoint)

# #436：checkpoint 登记写路径（新 error market 注册 + pending→analyzed
# 迁移，pipeline 自动 apply）；reconcile 降级为对账/审计层（下见）。
_SYNC_PATH = Path(__file__).with_name("hindsight_checkpoint_sync.py")
_sync_spec = _ilu.spec_from_file_location(
    "hindsight_checkpoint_sync", _SYNC_PATH
)
hindsight_checkpoint_sync = _ilu.module_from_spec(_sync_spec)
_sync_spec.loader.exec_module(hindsight_checkpoint_sync)

TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_REVIEWS_DIR = (
    Path.home() / ".openclaw" / "workspace" / "memory" / "polymarket" / "reviews"
)
DEFAULT_HINDSIGHT_DIR = PROJECT_ROOT / "memory" / "data-assets" / "hindsight-gaps"

#: Issue #595: the *runtime* hindsight zone. ``data/hindsight-gaps`` is the
#: authoritative zone the staging lifecycle / delegations ledger write into
#: (both git-ignored). ``memory/data-assets/hindsight-gaps`` is only the
#: backup mirror synced by ``backup_memory.sh`` (rsync --delete from
#: ``data/``). Before #595 the checkpoint sync wrote registration/migration
#: state **only** into the mirror copy, so the very next backup rsync
#: clobbered it back to the stale runtime copy — registrations silently
#: vanished (the 2026-11-08 five-market batch: state.json mtime on the
#: runtime copy stayed 2026-11-07 21:13 while the 11-08 report claimed the
#: five were registered). The pipeline now mirrors state.json writes into
#: the runtime zone as well so both copies advance together.
RUNTIME_HINDSIGHT_DIR = PROJECT_ROOT / "data" / "hindsight-gaps"

#: Issue #595: bounded lookback (Beijing days, inclusive of the review day)
#: for the miss-registration rescan. 14 days covers cron outages and
#: post-21:00 settles while keeping the scan deterministic and cheap.
HINDSIGHT_REGISTER_LOOKBACK_DAYS = 14

EXIT_OK = 0
EXIT_INPUT_ERROR = 2
EXIT_DB_ERROR = 3
EXIT_WRITE_ERROR = 4
EXIT_BACKUP_ERROR = 5
EXIT_INTERNAL_ERROR = 6

STATUS_OK = "OK"
STATUS_NO_DATA = "NO_DATA"
STATUS_SKIPPED_EXISTING = "SKIPPED_EXISTING"
STATUS_INPUT_ERROR = "INPUT_ERROR"
STATUS_DB_ERROR = "DB_ERROR"
STATUS_WRITE_ERROR = "WRITE_ERROR"
STATUS_BACKUP_ERROR = "BACKUP_ERROR"
STATUS_INTERNAL_ERROR = "INTERNAL_ERROR"

T2_TERMINAL_STATUSES = ("completed", "failed", "missed")
T2_ALL_STATUSES = ("scheduled", "running") + T2_TERMINAL_STATUSES
DEFAULT_BACKUP_SCRIPT = (
    Path.home()
    / ".openclaw"
    / "workspace"
    / "memory"
    / "polymarket"
    / "backup_memory.sh"
)


def beijing_window_utc(date_str: str) -> tuple[str, str]:
    """Return the UTC ISO ``Z`` bounds of the Beijing [00:00,24:00) window
    of ``date_str`` (``YYYY-MM-DD``). Beijing is UTC+8, no DST."""
    from datetime import timedelta

    day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TZ)
    start_utc = day.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
    end_utc = (
        (day + timedelta(days=1))
        .astimezone(ZoneInfo("UTC"))
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    return start_utc, end_utc


def _ro_connect(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _runtime_hindsight_dir_for(hindsight_dir: Path) -> Path:
    """#595: resolve the runtime hindsight zone for a given sync target.

    In production the sync target (``--hindsight-dir`` / mirror zone) is
    ``memory/data-assets/hindsight-gaps`` and the runtime zone is the
    repo-root ``data/hindsight-gaps``. In tests the target is a tmp_path,
    so the runtime zone is derived as the sibling ``data/hindsight-gaps``
    under the tmp root (the same two-zone layout the tests construct)."""
    target = Path(hindsight_dir).resolve()
    if target == RUNTIME_HINDSIGHT_DIR.resolve():
        # sync already targets the runtime zone: no mirror needed
        return target
    if target == DEFAULT_HINDSIGHT_DIR.resolve():
        return RUNTIME_HINDSIGHT_DIR
    # tmp_path layout: <tmp>/hindsight-gaps (or mirror copy) with runtime
    # zone at <tmp>/data/hindsight-gaps
    return target.parent / "data" / "hindsight-gaps"


def query_backlog_settlements(
    conn: sqlite3.Connection, since_utc: str, end_utc: str
) -> list[dict[str, Any]]:
    """Issue #595: registration-scan settlements in [since_utc, end_utc).

    The #436 registration only ever saw the run's own Beijing day window,
    so decision misses resolved on a day whose 21:00 run did not execute
    (e.g. 2026-11-26) or resolved after the 21:00 run on the settlement
    day were silently never registered into the hindsight checkpoint and
    never drained. This rescan covers a bounded lookback
    (``HINDSIGHT_REGISTER_LOOKBACK_DAYS``); registration is then
    deduplicated by ``hindsight_checkpoint_sync.sync`` against
    already-registered market_ids (pending ∪ analyzed), so the overlap
    with the day window is harmless and idempotent.
    """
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
    rows = conn.execute(sql, (since_utc, end_utc)).fetchall()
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


def _minutes_between(a_utc: str, b_utc: str) -> float:
    """Elapsed minutes from ``a_utc`` to ``b_utc`` (ISO ...Z text).

    Uses ``julianday`` on both sides so legacy drifted timestamp formats
    are normalized the same way the settlement window filter does.
    """
    conn = sqlite3.connect(":memory:")
    try:
        row = conn.execute(
            "SELECT (julianday(?) - julianday(?)) * 1440.0", (b_utc, a_utc)
        ).fetchone()
    finally:
        conn.close()
    return float(row[0])


def settlement_freeze_check(
    conn: sqlite3.Connection, date_str: str, days: int = 3
) -> dict[str, Any]:
    """Issue #548 P2 — resolved-settlement freeze detection.

    The 11/8 lane batch-disable froze ``strategy_results`` new-resolved
    inflow for 17 days while every daily report kept showing the same
    cumulative numbers (reports show the number, never the *change*), so
    nobody questioned it. This check makes the freeze visible: for each
    of the trailing ``days`` Beijing days (ending at ``date_str``), count
    markets whose match started that day and rows newly resolved that
    day. Zero new resolved rows on every day that had started matches
    → FROZEN alert; zero resolved but also no started matches → normal
    quiet day (NOT frozen). Read-only, deterministic SQL only.
    """
    day = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=TZ)
    per_day: list[dict[str, Any]] = []
    for offset in range(days):
        d = day - timedelta(days=offset)
        d_str = d.strftime("%Y-%m-%d")
        start_utc, end_utc = beijing_window_utc(d_str)
        resolved = conn.execute(
            "SELECT COUNT(*) FROM strategy_results "
            "WHERE julianday(resolved_at) >= julianday(?) "
            "AND julianday(resolved_at) < julianday(?)",
            (start_utc, end_utc),
        ).fetchone()[0]
        started = conn.execute(
            "SELECT COUNT(*) FROM markets "
            "WHERE julianday(starts_at) >= julianday(?) "
            "AND julianday(starts_at) < julianday(?)",
            (start_utc, end_utc),
        ).fetchone()[0]
        per_day.append(
            {"date": d_str, "started_matches": int(started), "resolved_rows": int(resolved)}
        )
    # A day is "active" if any market started that day. Freeze = every
    # active day in the window resolved 0 rows AND at least one active day.
    active_days = [d for d in per_day if d["started_matches"] > 0]
    frozen = bool(active_days) and all(d["resolved_rows"] == 0 for d in active_days)
    return {
        "status": "FROZEN" if frozen else "OK",
        "window_days": days,
        "per_day": per_day,
        "active_days": len(active_days),
        (
            "problem"
            if frozen
            else "note"
        ): (
            f"resolved 样本连续 {len(active_days)} 个有比赛日零新增 — "
            "结算链路疑似冻结（参考 #548：T-2 lane 被批量禁用时"
            " exactly 出现此形态）"
            if frozen
            else "trailing window has new settlements or no active match days"
        ),
    }


def t2_capacity_check(
    conn: sqlite3.Connection,
    start_utc: str,
    end_utc: str,
    now_utc: str,
) -> dict[str, Any]:
    """Deterministic T-2 dual-lane capacity aggregation (prompt step 6b).

    Read-only. Buckets ``automation_runs(kind='t2')`` scheduled inside the
    Beijing-day window by ``scheduled_for`` prefix (UTC, 16 chars),
    computes per-slot status distribution, drained/not_drained metrics,
    fresh critical capacity diagnostics, and the three-part scale-up
    verdict. No estimation — every number is a SQL aggregation result.
    """
    rows = conn.execute(
        """
        SELECT status, scheduled_for, completed_at, claimed_at
          FROM automation_runs
        WHERE kind = 't2'
          AND julianday(scheduled_for) >= julianday(?)
          AND julianday(scheduled_for) < julianday(?)
        """,
        (start_utc, end_utc),
    ).fetchall()

    buckets: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        buckets.setdefault(str(row["scheduled_for"])[:16], []).append(row)

    slots: list[dict[str, Any]] = []
    criteria_hit: list[str] = []
    for slot in sorted(buckets):
        entries = buckets[slot]
        by_status = {s: 0 for s in T2_ALL_STATUSES}
        for e in entries:
            by_status[str(e["status"])] = by_status.get(str(e["status"]), 0) + 1
        drained = all(str(e["status"]) in T2_TERMINAL_STATUSES for e in entries)
        info: dict[str, Any] = {
            "slot_utc": slot,
            "task_count": len(entries),
            "status_distribution": by_status,
            "drained": drained,
        }
        if drained:
            # P3-b (i338 review): terminal automation rows always carry a
            # completed_at — trader/automation.py (~:1531) sets
            # completed_at=now for every terminal transition, so the
            # claimed_at/scheduled_for fallbacks below are purely defensive
            # against hand-edited or legacy rows. Falling back to
            # scheduled_for would understate drain duration (it equals
            # first_scheduled for the slot), so treat such rows as
            # corrupted and exclude them from the drain-duration metric
            # rather than reporting a misleading 0-minute drain.
            timestamps = [
                str(e["completed_at"] or e["claimed_at"])
                for e in entries
                if e["completed_at"] or e["claimed_at"]
            ]
            if timestamps:
                last_terminal = max(timestamps)
                first_scheduled = min(str(e["scheduled_for"]) for e in entries)
                drain_minutes = round(
                    _minutes_between(first_scheduled, last_terminal), 1
                )
                info["drain_duration_minutes"] = drain_minutes
                if drain_minutes > 90:
                    criteria_hit.append(
                        f"slot {slot} drain_duration {drain_minutes}min > 90"
                    )
            else:
                # defensive: legacy terminal rows without any completion
                # timestamp — cannot compute a meaningful drain duration
                info["drain_duration_minutes"] = None
                info["drain_duration_note"] = (
                    "terminal rows lack completed_at/claimed_at; "
                    "drain duration unavailable"
                )
        else:
            outstanding = sum(
                1 for e in entries if str(e["status"]) not in T2_TERMINAL_STATUSES
            )
            first_scheduled = min(str(e["scheduled_for"]) for e in entries)
            age_minutes = round(max(0.0, _minutes_between(first_scheduled, now_utc)), 1)
            info["outstanding"] = outstanding
            info["age_minutes"] = age_minutes
            if age_minutes > 90:
                criteria_hit.append(
                    f"slot {slot} not_drained age {age_minutes}min > 90"
                )
        slots.append(info)

    peak = max((s["task_count"] for s in slots), default=0)
    if peak > 8:
        criteria_hit.append(f"slot peak {peak} > 8")

    fresh_critical = conn.execute(
        """
        SELECT COUNT(*) FROM diagnostics
        WHERE code IN ('t2_capacity_pressure', 't2_capacity_overload')
          AND severity = 'critical'
          AND status != 'resolved'
          AND julianday(first_seen_at) >= julianday(?)
          AND julianday(first_seen_at) < julianday(?)
        """,
        (start_utc, end_utc),
    ).fetchone()[0]
    if fresh_critical:
        criteria_hit.append(
            f"{fresh_critical} fresh unresolved t2_capacity critical diagnostics"
        )

    return {
        "window_utc": [start_utc, end_utc],
        "slot_count": len(slots),
        "slot_peak": peak,
        "slots": slots,
        "fresh_critical_capacity_diagnostics": fresh_critical,
        "scale_up_criteria_hit": criteria_hit,
        "verdict": ("suggest_scale_up" if criteria_hit else "lanes_sufficient"),
    }


def compute_baseline(conn: sqlite3.Connection) -> dict[str, Any]:
    """Cumulative market-favorite baseline control line (prompt step 7).

    Numbers come exclusively from ``trader.reporting_baseline`` — the
    same module the CLI uses. No estimation, coverage reported honestly.
    """
    stats = baseline_stats(conn)
    return {
        "sample_count": stats.sample_count,
        "covered_count": stats.covered_count,
        "our_hit_count": stats.our_hit_count,
        "favorite_hit_count": stats.favorite_hit_count,
        "coverage": str(stats.coverage),
        "control_line": format_control_line(stats),
    }


def run_backup(backup_script: Path) -> dict[str, Any]:
    """Invoke ``backup_memory.sh`` and report exit code + output tail.

    The shell script stays the single rsync+commit authority; this only
    wraps it so the LLM never composes shell itself. Fail-closed: a
    missing script or nonzero exit → BACKUP_ERROR (exit 5).

    P3-d (i338 review): the 280s subprocess timeout stays under the
    prompt's hard single-exec cap of ≤300s so the pipeline backup step
    can never outlive the exec budget that launched it."""
    if not backup_script.is_file():
        return {
            "backup_script": str(backup_script),
            "exit_code": None,
            "error": f"backup script not found: {backup_script}",
        }
    try:
        proc = subprocess.run(
            ["bash", str(backup_script)],
            capture_output=True,
            text=True,
            timeout=280,
        )
    except subprocess.TimeoutExpired:
        return {
            "backup_script": str(backup_script),
            "exit_code": None,
            "error": "backup script timed out after 280s",
        }
    return {
        "backup_script": str(backup_script),
        "exit_code": proc.returncode,
        "output_tail": (proc.stdout + proc.stderr)[-2000:],
    }


def render_skeleton(
    date_str: str,
    day_rows: list[dict[str, Any]],
    canonical: dict[str, Any],
    hindsight: dict[str, Any],
    t2: dict[str, Any] | None = None,
    baseline: dict[str, Any] | None = None,
    hindsight_reconcile: dict[str, Any] | None = None,
    hindsight_sync: dict[str, Any] | None = None,
    lane_guard: dict[str, Any] | None = None,
    freeze: dict[str, Any] | None = None,
) -> str:
    """Deterministic report skeleton: stats filled, LLM sections left as
    explicit placeholder markers."""
    final = canonical["canonical"]["final_production_decision"]
    paper = canonical["canonical"]["paper_cash"]
    hit_rate_pct = (
        f"{float(final['hit_rate']) * 100:.1f}%" if final["sample_count"] else "n/a"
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
    lines.append("### 🚨 #548 监控盲区护栏")
    if lane_guard is not None:
        if lane_guard.get("status") == "OK":
            lines.append(
                f"- ✅ lane 存活：T-2 {lane_guard.get('t2_enabled')}/"
                f"{lane_guard.get('expected_t2_lanes')} + recovery "
                f"{lane_guard.get('recovery_enabled')}/"
                f"{lane_guard.get('expected_recovery_lanes')} 全部 enabled"
            )
        elif lane_guard.get("status") == "ALERT":
            lines.append(
                "- 🚨 lane 存活告警：T-2 dispatcher/recovery lane 有缺失或被禁用！"
            )
            for p in lane_guard.get("problems", []):
                lines.append(f"  - {p}")
            lines.append(
                "  - 处置：核查 gateway cron 列表并重新 enable（#548 事故形态）"
            )
        else:
            lines.append(
                f"- ⚠️ gateway 状态不可读（fail-soft，不阻塞本报告）："
                f"{lane_guard.get('error')}"
            )
    if freeze is not None:
        if freeze.get("status") == "FROZEN":
            lines.append(
                f"- 🚨 结算冻结告警：{freeze.get('problem')}"
            )
        else:
            per_day = freeze.get("per_day", [])
            recent = ", ".join(
                f"{d['date']}({d['resolved_rows']})" for d in per_day
            )
            lines.append(
                f"- ✅ 结算流动正常（近 {freeze.get('window_days')} 日新 resolved：{recent}）"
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
    if hindsight_sync is not None:
        # #436：checkpoint 自动同步结果小节（写路径，结算后自动 apply）
        if hindsight_sync.get("status") == "STATE_ERROR":
            lines.append(
                f"- ⚠️ checkpoint 同步 fail-closed："
                f"{hindsight_sync['error']}（零写入，待人工介入）"
            )
        elif hindsight_sync.get("status") == "WRITE_ERROR":
            lines.append(
                f"- ⚠️ checkpoint 同步写入失败："
                f"{hindsight_sync['error']}（零写入成功，待人工介入）"
            )
        else:
            registered = hindsight_sync.get("registered") or []
            migrated = hindsight_sync.get("migrated") or []
            if hindsight_sync.get("corrupt_lines"):
                corrupt = hindsight_sync["corrupt_lines"]
                lines.append(
                    f"- ⚠️ delegations jsonl 存在 {len(corrupt)} 行损坏行"
                    "（已跳过，事实源可能不完整，存在漏迁风险）："
                )
                for loc in corrupt:
                    lines.append(f"  - {loc}")
            if registered or migrated:
                lines.append(
                    f"- ✅ checkpoint 同步（#436 自动）：新登记 "
                    f"{len(registered)} 场 error market，迁移 "
                    f"{len(migrated)} 场 pending→analyzed"
                )
                for r in registered:
                    lines.append(
                        f"  - [注册] market={r['market_id']} "
                        f"{r.get('match') or ''}（{r.get('date')}）"
                    )
                for m in migrated:
                    lines.append(
                        f"  - [迁移] market={m['market_id']} "
                        f"{m.get('match') or ''} 来源={m['source']}"
                    )
            elif not hindsight_sync.get("corrupt_lines"):
                lines.append("- checkpoint 同步：无变更（登记与迁移均已一致）")
    if hindsight_reconcile is not None:
        # #352：对账结果小节（dry-run 差异报告）
        if hindsight_reconcile.get("status") == "STATE_ERROR":
            lines.append(
                f"- ⚠️ 对账 fail-closed：{hindsight_reconcile['error']}（不阻塞）"
            )
        elif hindsight_reconcile.get("status") == "WRITE_ERROR":
            # #354 P2-4：防御性——pipeline 恒 dry-run，正常不可达；
            # 与 STATE_ERROR 同样输出错误小节，避免未来复用者静默吞错
            lines.append(
                f"- ⚠️ 对账写入失败：{hindsight_reconcile['error']}（不阻塞）"
            )
        else:
            if hindsight_reconcile.get("corrupt_lines"):
                # #354 P1-1：损坏行不得静默——事实源可能不完整
                corrupt = hindsight_reconcile["corrupt_lines"]
                lines.append(
                    f"- ⚠️ delegations jsonl 存在 {len(corrupt)} 行损坏行"
                    "（已跳过，事实源可能不完整，存在漏迁风险）："
                )
                for loc in corrupt:
                    lines.append(f"  - {loc}")
            if hindsight_reconcile.get("candidates"):
                lines.append(
                    f"- ⚠️ 审计层检测到 {len(hindsight_reconcile['candidates'])} 场"
                    "残留漂移（已消费未迁移；#436 sync 已自动收敛后仍"
                    "存在，通常为手工回退，运行 reconcile "
                    "--apply 前先人工核实）："
                )
                for c in hindsight_reconcile["candidates"]:
                    lines.append(
                        f"  - market={c['market_id']} {c.get('match') or ''}"
                        f" 来源={c['source']} 动作={c['action']}"
                    )
            elif not hindsight_reconcile.get("corrupt_lines"):
                lines.append("- 对账一致：无 pending→analyzed 漂移（#352）")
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
    lines.append("### 🧬 进化复盘")
    lines.append("<!-- LLM:FILL:EVOLUTION evolution review 结果（6a） -->")
    lines.append("")
    lines.append("### 🚦 T-2 容量监控")
    if t2 is None:
        lines.append("<!-- LLM:FILL:T2_CAPACITY 本步未由管线执行 -->")
    else:
        verdict_cn = (
            "建议扩容" if t2["verdict"] == "suggest_scale_up" else "双 lane 充足"
        )
        lines.append(
            f"- 当日 slot 数 {t2['slot_count']}，slot 峰值 {t2['slot_peak']}，"
            f"结论：**{verdict_cn}**"
        )
        for s in t2["slots"]:
            if s["drained"]:
                lines.append(
                    f"- slot {s['slot_utc']}（UTC）：{s['task_count']} 任务，"
                    f"已排空，drain {s['drain_duration_minutes']} 分钟"
                )
            else:
                lines.append(
                    f"- slot {s['slot_utc']}（UTC）：{s['task_count']} 任务，"
                    f"未排空，outstanding {s['outstanding']}，"
                    f"age {s['age_minutes']} 分钟"
                )
        dist_total = {}
        for s in t2["slots"]:
            for k, v in s["status_distribution"].items():
                dist_total[k] = dist_total.get(k, 0) + v
        lines.append(
            "- 全状态分布："
            + "，".join(f"{k}={dist_total.get(k, 0)}" for k in T2_ALL_STATUSES)
        )
        if t2["scale_up_criteria_hit"]:
            lines.append("- 扩容判据命中：" + "；".join(t2["scale_up_criteria_hit"]))
    lines.append("")
    lines.append("### 📈 胜率追踪")
    if baseline is None:
        lines.append("<!-- LLM:FILL:BASELINE 本步未由管线执行 -->")
    else:
        lines.append(f"- **{baseline['control_line']}**")
    lines.append("### 经验教训")
    lines.append(
        "<!-- LLM:FILL:LESSONS 当日经验教训（数据须可追溯 canonical 输出） -->"
    )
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
        "step": args.step,
    }

    if args.step == "backup":
        info = run_backup(Path(args.backup_script))
        result["backup"] = info
        if info.get("error") or info.get("exit_code") != 0:
            result["status"] = STATUS_BACKUP_ERROR
            result["error"] = info.get("error") or (
                f"backup script exited {info.get('exit_code')}"
            )
            return EXIT_BACKUP_ERROR, result
        result["status"] = STATUS_OK
        return EXIT_OK, result

    want_stats = args.step in ("all", "stats")
    want_t2 = args.step in ("all", "t2-capacity")
    want_baseline = args.step in ("all", "baseline")
    want_guard = args.step in ("all", "stats")  # #548: guards ride the stats step
    want_freeze = want_guard
    now_utc = args.now or datetime.now(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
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
        day_rows = query_day_settlements(conn, start_utc, end_utc) if want_stats else []
        canonical = performance_summary(conn) if want_stats else None
        t2 = t2_capacity_check(conn, start_utc, end_utc, now_utc) if want_t2 else None
        baseline = compute_baseline(conn) if want_baseline else None
        # #548 P1：gateway T-2 lane 存活护栏（fail-soft：读不到 gateway 状态
        # 只报告 error，不阻塞复盘主体）
        lane_guard = None
        if want_guard:
            _gll_spec = _ilu.spec_from_file_location(
                "gateway_lane_liveness",
                Path(__file__).with_name("gateway_lane_liveness.py"),
            )
            _gll = _ilu.module_from_spec(_gll_spec)
            _gll_spec.loader.exec_module(_gll)

            lane_guard = _gll.check_lane_liveness(_gll.DEFAULT_STATE_DB)
        # #548 P2：结算冻结检测（同库只读 SQL，无额外 IO）
        freeze = settlement_freeze_check(conn, args.date) if want_freeze else None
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
        # #436 写路径：结算读取完成后立即同步 checkpoint——当日 decision
        # miss 市场自动注册进 pending、已消费（attribution 工件存在）的
        # pending 自动迁 analyzed；原子写、幂等、fail-closed（state 损坏
        # 时零写入并结构化报告，不阻塞结算统计）。pipeline --dry-run 时
        # 同步亦为 dry-run（零写入），只预览将要发生的变更。
        misses = [r for r in day_rows if not r["decision_hit"]]
        # #595 注册回看：#436 只扫当日窗口——run 缺席日（如 2026-11-26）
        # 结算的 miss、或结算日 21:00 run 之后才 resolve 的 miss（如
        # 2026-11-28 23:15）从未被注册、从未被 drain。现以有界回看窗口
        # 重扫（与当日窗口重叠部分由 sync 的 known_ids 去重，幂等）。
        try:
            lookback_start_dt = datetime.strptime(
                args.date, "%Y-%m-%d"
            ).replace(tzinfo=TZ) - timedelta(
                days=HINDSIGHT_REGISTER_LOOKBACK_DAYS - 1
            )
            lookback_start_utc = (
                lookback_start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            )
        except (ValueError, TypeError):
            lookback_start_utc = start_utc
        if want_stats and lookback_start_utc < start_utc:
            _scan_conn = _ro_connect(db_path)
            try:
                backlog_rows = query_backlog_settlements(
                    _scan_conn, lookback_start_utc, end_utc
                )
            finally:
                _scan_conn.close()
            for r in backlog_rows:
                if not r["decision_hit"] and r not in misses:
                    misses.append(r)
        sync_info = hindsight_checkpoint_sync.sync(
            Path(args.hindsight_dir),
            misses,
            review_date=args.date,
            apply=not args.dry_run,
        )
        # #595 双区镜像写：sync 默认只写 mirror 区（memory/data-assets），
        # 而运行时区（data/hindsight-gaps）从不变更 → 下一次
        # backup_memory.sh rsync --delete 会把 mirror 打回陈旧副本，
        # 注册静默消失（11-08 五场即此事故，state.json mtime 停在
        # 11-07 21:13 是直接证据）。修复：当运行时区存在且与 sync 目标
        # 不同目录时，把同一份写镜像到运行时区，保证两副本同进同退。
        runtime_dir = _runtime_hindsight_dir_for(args.hindsight_dir)
        mirror_dir = Path(args.hindsight_dir).resolve()
        if (
            sync_info.get("status") == "OK"
            and sync_info.get("written")
            and runtime_dir.is_dir()
            and runtime_dir.resolve() != mirror_dir
        ):
            try:
                runtime_state = runtime_dir / "state.json"
                runtime_state.write_text(
                    (Path(args.hindsight_dir) / "state.json").read_text(
                        encoding="utf-8"
                    ),
                    encoding="utf-8",
                )
                sync_info["runtime_mirror_written"] = str(runtime_state)
            except OSError as exc:
                sync_info["runtime_mirror_error"] = str(exc)
        if sync_info.get("status") not in ("OK", "STATE_ERROR") or (
            sync_info.get("registered") or sync_info.get("migrated")
        ):
            print(
                "[hindsight-sync] "
                + hindsight_checkpoint_sync._render_report(sync_info),
                file=sys.stderr,
            )
        result["hindsight_sync"] = sync_info
        # #352/#354 审计层：sync 之后对账应恒为一致；reconcile 降级为
        # dry-run 对账/审计（只报告残留差异不落盘，#354 评审约定保留），
        # 残留候选即 sync 未覆盖的漂移（如手工编辑引入的回退）。
        reconcile_info = reconcile_hindsight_checkpoint.reconcile(
            Path(args.hindsight_dir), apply=False
        )
        if reconcile_info.get("candidates"):
            print(
                "[hindsight-reconcile] 检测到漂移 "
                + reconcile_hindsight_checkpoint._render_report(reconcile_info),
                file=sys.stderr,
            )
        result["hindsight_reconcile"] = reconcile_info
        hindsight = read_hindsight_pending(Path(args.hindsight_dir))
        skeleton = (
            render_skeleton(
                args.date,
                day_rows,
                canonical,
                hindsight,
                t2,
                baseline,
                hindsight_reconcile=reconcile_info,
                hindsight_sync=sync_info,
                lane_guard=lane_guard,
                freeze=freeze,
            )
            if want_stats
            else None
        )
    except Exception as exc:  # noqa: BLE001 — fail-closed catch-all
        # P3-a (i338 review): the DB itself was read fine; a blow-up in
        # hindsight/skeleton rendering is NOT a DB error. Report it as
        # INTERNAL_ERROR (exit 6) so triage does not chase the DB.
        result["status"] = STATUS_INTERNAL_ERROR
        result["error"] = (
            f"unexpected pipeline failure in render stage: "
            f"{type(exc).__name__}: {exc}"
        )
        return EXIT_INTERNAL_ERROR, result
    if want_stats:
        result["day_settlements"] = day_rows
        result["resolved_count"] = len(day_rows)
        result["hit_count"] = sum(r["decision_hit"] for r in day_rows)
        result["canonical"] = canonical
        result["hindsight"] = hindsight
        result["skeleton_bytes"] = len(skeleton.encode("utf-8"))
    if want_t2:
        result["t2_capacity"] = t2
    if want_baseline:
        result["baseline"] = baseline
    if want_guard:
        result["lane_guard"] = lane_guard
    if want_freeze:
        result["settlement_freeze"] = freeze

    if not want_stats:
        # data-only steps: structured JSON out, no report write
        result["status"] = STATUS_OK
        if args.dry_run:
            # P2 (i338 review): --dry-run writes nothing — including --out.
            # The JSON on stdout is the preview; no disk write happens.
            result["note"] = (
                "dry-run: nothing written (report and --out both skipped)"
            )
            return EXIT_OK, result
        if args.out:
            try:
                _write_out(args.out, result)
            except OSError as exc:
                result["status"] = STATUS_WRITE_ERROR
                result["error"] = f"failed to write --out JSON: {exc}"
                return EXIT_WRITE_ERROR, result
        return EXIT_OK, result

    report_path = Path(args.reviews_dir) / f"{args.date}_daily.md"
    result["report_path"] = str(report_path)

    if report_path.exists() and not args.force:
        result["status"] = STATUS_SKIPPED_EXISTING
        result["note"] = "report already exists; pass --force to overwrite (idempotent)"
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
        result["status"] = STATUS_NO_DATA if not day_rows else STATUS_OK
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
        help="trader DB path (default: AUTO_POLYMARKET_DB_PATH env or data/trader.db)",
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
        "--step",
        default="all",
        choices=["all", "stats", "t2-capacity", "baseline", "backup"],
        help="pipeline step to run (default: all = stats + t2-capacity + "
        "baseline; backup runs alone, no DB needed)",
    )
    parser.add_argument(
        "--backup-script",
        default=str(DEFAULT_BACKUP_SCRIPT),
        help=f"backup_memory.sh path for --step backup "
        f"(default: {DEFAULT_BACKUP_SCRIPT})",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="override 'now' for T-2 age computation, ISO ...Z UTC "
        "(mainly for deterministic tests)",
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
