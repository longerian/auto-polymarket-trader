#!/usr/bin/env python3
"""Issue #548 P1 — T-2 lane liveness guard (deterministic, read-only).

Background: on 11/8 18:25-18:45 the gateway disabled the five T-2 cron
lanes (SQLite session reclamation checkpoint expired). ``failureAlert``
only fires when a job *run* fails; a *disabled* job produces no alert at
all — the lanes silently vanished from the cron system for 17 days while
every daily report stayed green.

Root fix (this script): compare the gateway's live cron job table against
the repository-declared expected lane topology. Any missing or disabled
lane is an ALERT (exit 2); inability to read gateway state is an ERROR
(exit 3, fail-closed — never silently healthy).

Deterministic, no LLM, no network. The gateway state DB is copied to a
private temp directory before inspection (external readers must not open
the live state DB in place); the copy is opened read-only.

Usage:
    python scripts/gateway_lane_liveness.py [--json] [--state-db PATH]

Exit codes:
    0 = healthy (all expected lanes present and enabled)
    2 = ALERT: at least one expected lane missing or disabled
    3 = ERROR: gateway state unreadable (fail-closed)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

DEFAULT_STATE_DB = Path.home() / ".openclaw" / "state" / "openclaw.sqlite"

# Expected topology mirrors trader/automation.py T2_WORKER_CONCURRENCY=4
# (lanes A-D) + the base recovery dispatcher (issue #548 timeline: five
# cron jobs were batch-disabled together, so the recovery lane must be
# guarded as well). Kept as data, not an import, so this script stays
# runnable standalone without the trader package import path; a CI test
# asserts sync with trader.automation.T2_WORKER_CONCURRENCY.
EXPECTED_T2_LANES = 4
EXPECTED_RECOVERY_LANES = 1
EXPECTED_TOTAL = EXPECTED_T2_LANES + EXPECTED_RECOVERY_LANES

# Gateway cron job names as registered by the operator (see
# openclaw/cron/cron-manifest.yaml). Lane A carries the legacy name
# without an explicit "Lane" suffix. Matching requires BOTH the dispatcher
# marker AND the fixed-15-minute marker, so a future non-lane T-2 observer
# job (e.g. a "T-2 Dispatcher 监控" watch cron) is NOT miscounted as a
# lane, while "... Dispatcher Lane B（固定15分钟）" still matches.
T2_NAME_MARKERS = ("t-2 dispatcher", "（固定15分钟）")
RECOVERY_NAME_MARKERS = ("recovery dispatcher",)

EXIT_OK = 0
EXIT_ALERT = 2
EXIT_ERROR = 3


def _job_matches(name: str, markers: tuple[str, ...]) -> bool:
    lowered = name.lower()
    return all(m in lowered for m in markers)


def _copy_state_db(state_db: Path) -> Path:
    """Copy the gateway state DB (+WAL/SHM) to a private temp dir.

    External readers must not open the live state DB under the active
    OpenClaw state directory; a private copy outside it is the sanctioned
    inspection path. Raises OSError on copy failure.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="i548-lane-liveness-"))
    dst = tmp_dir / "openclaw.sqlite"
    shutil.copy2(state_db, dst)
    for suffix in ("-wal", "-shm"):
        side = state_db.with_name(state_db.name + suffix)
        if side.is_file():
            shutil.copy2(side, dst.with_name(dst.name + suffix))
    return dst


def _fetch_lanes(db_copy: Path) -> list[dict[str, object]]:
    """Read-only query of cron_jobs for T-2 / recovery dispatcher rows."""
    uri = f"file:{db_copy}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT job_id, name, enabled, state_json FROM cron_jobs"
        ).fetchall()
    finally:
        conn.close()
    lanes = []
    for row in rows:
        name = str(row["name"])
        kind = None
        if _job_matches(name, T2_NAME_MARKERS):
            kind = "t2"
        elif _job_matches(name, RECOVERY_NAME_MARKERS):
            kind = "recovery"
        if kind is None:
            continue
        try:
            state = json.loads(row["state_json"] or "{}")
        except json.JSONDecodeError:
            state = {}
        lanes.append(
            {
                "job_id": row["job_id"],
                "name": name,
                "kind": kind,
                "enabled": int(bool(row["enabled"])),
                "last_run_status": state.get("lastRunStatus"),
                "last_run_at": state.get("lastRunAtMs"),
            }
        )
    return lanes


def check_lane_liveness(state_db: Path) -> dict[str, object]:
    """Compare live gateway cron lanes against the expected topology."""
    result: dict[str, object] = {
        "source": str(state_db),
        "expected_t2_lanes": EXPECTED_T2_LANES,
        "expected_recovery_lanes": EXPECTED_RECOVERY_LANES,
    }
    if not state_db.is_file():
        result["status"] = "ERROR"
        result["error"] = f"gateway state DB not found: {state_db}"
        return result
    try:
        db_copy = _copy_state_db(state_db)
    except OSError as exc:
        result["status"] = "ERROR"
        result["error"] = f"failed to copy gateway state DB: {exc}"
        return result
    try:
        lanes = _fetch_lanes(db_copy)
    except Exception as exc:  # noqa: BLE001 — fail-closed, temp dir cleanup
        result["status"] = "ERROR"
        result["error"] = (
            f"gateway state DB read failed: {type(exc).__name__}: {exc}"
        )
        return result
    finally:
        shutil.rmtree(db_copy.parent, ignore_errors=True)

    t2 = [l for l in lanes if l["kind"] == "t2"]
    recovery = [l for l in lanes if l["kind"] == "recovery"]
    result["lanes"] = lanes
    t2_enabled = [l for l in t2 if l["enabled"]]
    recovery_enabled = [l for l in recovery if l["enabled"]]

    problems: list[str] = []
    missing = EXPECTED_T2_LANES - len(t2)
    if missing > 0:
        problems.append(
            f"missing {missing} T-2 lane job(s): found {len(t2)}, "
            f"expected {EXPECTED_T2_LANES}"
        )
    disabled_t2 = [l["name"] for l in t2 if not l["enabled"]]
    if disabled_t2:
        problems.append("disabled T-2 lane(s): " + "; ".join(disabled_t2))
    missing_r = EXPECTED_RECOVERY_LANES - len(recovery)
    if missing_r > 0:
        problems.append(
            f"missing {missing_r} recovery dispatcher job(s): found "
            f"{len(recovery)}, expected {EXPECTED_RECOVERY_LANES}"
        )
    disabled_r = [l["name"] for l in recovery if not l["enabled"]]
    if disabled_r:
        problems.append("disabled recovery lane(s): " + "; ".join(disabled_r))

    result["t2_found"] = len(t2)
    result["t2_enabled"] = len(t2_enabled)
    result["recovery_found"] = len(recovery)
    result["recovery_enabled"] = len(recovery_enabled)
    if problems:
        result["status"] = "ALERT"
        result["problems"] = problems
    else:
        result["status"] = "OK"
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="T-2 lane liveness guard (issue #548 P1)"
    )
    parser.add_argument(
        "--state-db",
        default=os.environ.get("OPENCLAW_STATE_DB", str(DEFAULT_STATE_DB)),
        help="gateway state DB path "
        "(default: ~/.openclaw/state/openclaw.sqlite)",
    )
    parser.add_argument("--json", action="store_true", help="JSON output")
    args = parser.parse_args(argv)

    result = check_lane_liveness(Path(args.state_db))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    status = result["status"]
    print(
        f"gateway_lane_liveness: {status} "
        f"(t2_enabled={result.get('t2_enabled', '-')}/"
        f"{result.get('expected_t2_lanes', '-')}, "
        f"recovery_enabled={result.get('recovery_enabled', '-')}/"
        f"{result.get('expected_recovery_lanes', '-')})",
        file=sys.stderr,
    )
    if status == "ALERT":
        return EXIT_ALERT
    if status == "ERROR":
        return EXIT_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
