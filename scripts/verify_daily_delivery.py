#!/usr/bin/env python3
"""Issue #142 P1-C — Silent not-delivered delivery verifier (alert-only).

Deterministic, read-only CLI that inspects the daily-review CORE cron
(default id dec9d961-20b6-496c-881d-d39ebe05606e, 21:00 Asia/Shanghai) and
classifies the LAST occurrence for TODAY (Asia/Shanghai) into exactly one of:

  DELIVERED          ok + delivered            -> silent NOOP, exit 0
  EXECUTION_ERROR    error (any delivery)      -> native failureAlert owns it;
                                                  annotate only, exit 0
  DELIVERY_ANOMALY   ok + not-delivered        -> print alert text + compact
                                                  machine-readable JSON line,
                                                  exit nonzero
                      (also: no occurrence for today after the expected
                       window closed — the job silently never ran)
  NO_OCCURRENCE_YET  today's 21:00 window not closed yet and no occurrence
                      for today -> NOOP, exit 0

Hard constraints (issue #142 P1-C spec):
  * Read-only vs the gateway: the ONLY subprocess allowed is
    `openclaw cron get <job-id>` (no --json flag in OpenClaw 2026.7.1; the
    command already prints JSON).
  * NEVER reruns settlement / Hindsight / any business workflow to "repair"
    delivery. Alert-only first, no auto-replay, no retries.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, List, Optional
from zoneinfo import ZoneInfo

DEFAULT_JOB_ID = "dec9d961-20b6-496c-881d-d39ebe05606e"
DEFAULT_WINDOW_MINUTES = 45
DEFAULT_SCHEDULE_HOUR = 21
DEFAULT_SCHEDULE_MINUTE = 0
TZ = ZoneInfo("Asia/Shanghai")

# Exit codes: 0 = no operator action required, 3 = delivery anomaly alert.
EXIT_OK = 0
EXIT_DELIVERY_ANOMALY = 3

CLASS_DELIVERED = "DELIVERED"
CLASS_EXECUTION_ERROR = "EXECUTION_ERROR"
CLASS_DELIVERY_ANOMALY = "DELIVERY_ANOMALY"
CLASS_NO_OCCURRENCE_YET = "NO_OCCURRENCE_YET"

# The ONLY gateway-touching command this tool is ever allowed to issue.
READONLY_CRON_GET_ARGV_PREFIX = ["cron", "get"]


def build_cron_get_argv(job_id: str, openclaw_bin: str = "openclaw") -> List[str]:
    """Argv for the single read-only gateway call (no side effects possible)."""
    return [openclaw_bin, "cron", "get", job_id]


def run_cron_get(argv: List[str]) -> dict:
    """Invoke `openclaw cron get <id>` (read-only) and parse its JSON stdout.

    Kept as a small module-level seam so tests can monkeypatch it and assert
    the argv used never contains a side-effect subcommand.
    """
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(
            f"openclaw cron get failed (rc={proc.returncode}): {proc.stderr.strip()[:500]}"
        )
    return json.loads(proc.stdout)


@dataclass
class Verdict:
    classification: str
    exit_code: int
    reason: str
    # machine-readable extras (never contain secrets)
    job_id: str = ""
    last_run_at_ms: Optional[int] = None
    last_run_status: Optional[str] = None
    last_delivery_status: Optional[str] = None
    checked_at_ms: int = 0
    window_start_ms: int = 0
    window_end_ms: int = 0
    extras: dict = field(default_factory=dict)


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _shanghai(dt_ms: int) -> datetime:
    return datetime.fromtimestamp(dt_ms / 1000, tz=TZ)


def classify(job_payload: dict, *, now_ms: int, window_minutes: int) -> Verdict:
    """Pure classification of the last core occurrence vs today's window."""
    job_id = str(job_payload.get("id", ""))
    state = job_payload.get("state") or {}

    today = _shanghai(now_ms).date()
    window_start = datetime(
        today.year,
        today.month,
        today.day,
        DEFAULT_SCHEDULE_HOUR,
        DEFAULT_SCHEDULE_MINUTE,
        tzinfo=TZ,
    )
    window_end = window_start + timedelta(minutes=window_minutes)
    window_start_ms = _ms(window_start)
    window_end_ms = _ms(window_end)

    base = dict(
        job_id=job_id,
        checked_at_ms=now_ms,
        window_start_ms=window_start_ms,
        window_end_ms=window_end_ms,
    )

    last_run_at_ms = state.get("lastRunAtMs")
    last_run_status = state.get("lastRunStatus")
    last_delivery_status = state.get("lastDeliveryStatus")
    if last_run_at_ms is not None:
        last_run_at_ms = int(last_run_at_ms)
        base.update(
            last_run_at_ms=last_run_at_ms,
            last_run_status=last_run_status,
            last_delivery_status=last_delivery_status,
        )

    enabled = job_payload.get("enabled", True)
    if not enabled:
        # Job disabled: a configuration problem, not a delivery anomaly per
        # se — but the report will silently stop arriving, so alert-classify
        # regardless of window position (10:00 no-run is already wrong).
        return Verdict(
            classification=CLASS_DELIVERY_ANOMALY,
            exit_code=EXIT_DELIVERY_ANOMALY,
            reason="job_disabled",
            extras={"enabled": False},
            **base,
        )

    occurrence_today = (
        last_run_at_ms is not None
        and window_start_ms <= last_run_at_ms <= max(now_ms, window_end_ms)
    )

    if now_ms < window_start_ms:
        # Before today's 21:00 — nothing to verify yet.
        return Verdict(
            classification=CLASS_NO_OCCURRENCE_YET,
            exit_code=EXIT_OK,
            reason="before_window",
            **base,
        )

    if not occurrence_today:
        if now_ms < window_end_ms:
            # Window still open: the run may just not have started yet.
            return Verdict(
                classification=CLASS_NO_OCCURRENCE_YET,
                exit_code=EXIT_OK,
                reason="within_window_not_run_yet",
                **base,
            )
        # Window closed and no occurrence for today: the job silently never
        # ran — same operator-facing anomaly class (2026-09-01 family).
        return Verdict(
            classification=CLASS_DELIVERY_ANOMALY,
            exit_code=EXIT_DELIVERY_ANOMALY,
            reason="no_occurrence_after_window",
            **base,
        )

    # We have today's occurrence; classify it.
    if last_run_status == "error":
        # Native failureAlert (after=1) owns alerting for execution errors.
        return Verdict(
            classification=CLASS_EXECUTION_ERROR,
            exit_code=EXIT_OK,
            reason="execution_error_native_failurealert_owns_it",
            **base,
        )

    delivered = (
        last_delivery_status == "delivered" or state.get("lastDelivered") is True
    )
    if last_run_status == "ok" and delivered:
        return Verdict(
            classification=CLASS_DELIVERED,
            exit_code=EXIT_OK,
            reason="ok_and_delivered",
            **base,
        )

    if last_run_status == "ok" and not delivered:
        return Verdict(
            classification=CLASS_DELIVERY_ANOMALY,
            exit_code=EXIT_DELIVERY_ANOMALY,
            reason="ok_but_not_delivered",
            **base,
        )

    # Unknown status combinations (skipped, pending, future field drift):
    # fail loud-but-not-destabilizing — annotate, treat as anomaly only if the
    # window has closed, otherwise keep waiting.
    if now_ms < window_end_ms:
        return Verdict(
            classification=CLASS_NO_OCCURRENCE_YET,
            exit_code=EXIT_OK,
            reason=f"unrecognized_status_wait:{last_run_status}/{last_delivery_status}",
            **base,
        )
    return Verdict(
        classification=CLASS_DELIVERY_ANOMALY,
        exit_code=EXIT_DELIVERY_ANOMALY,
        reason=f"unrecognized_status_after_window:{last_run_status}/{last_delivery_status}",
        **base,
    )


ALERT_TEMPLATE = (
    "🚨 DELIVERY ANOMALY (issue #142 P1-C): daily-review core cron {job_id} "
    "for {date} reports status={last_run_status} delivery={last_delivery_status} "
    "(reason={reason}). The #polymarket daily report was NOT delivered. "
    "This is an alert-only verifier: it does NOT rerun settlement/Hindsight/"
    "review. Operator action required: inspect the gateway occurrence log and "
    "decide on a manual replay."
)


def format_outputs(verdict: Verdict) -> tuple[str, str]:
    """Return (human_text, machine_json_line)."""
    date = _shanghai(verdict.checked_at_ms).strftime("%Y-%m-%d")
    human = (
        f"[verify_daily_delivery] job={verdict.job_id} class={verdict.classification} "
        f"reason={verdict.reason} lastRunStatus={verdict.last_run_status} "
        f"lastDeliveryStatus={verdict.last_delivery_status}"
    )
    if verdict.classification == CLASS_DELIVERY_ANOMALY:
        human = ALERT_TEMPLATE.format(
            job_id=verdict.job_id,
            date=date,
            last_run_status=verdict.last_run_status,
            last_delivery_status=verdict.last_delivery_status,
            reason=verdict.reason,
        )
    machine = json.dumps(
        {
            "tool": "verify_daily_delivery",
            "issue": 142,
            "class": verdict.classification,
            "reason": verdict.reason,
            "jobId": verdict.job_id,
            "checkedAtMs": verdict.checked_at_ms,
            "windowStartMs": verdict.window_start_ms,
            "windowEndMs": verdict.window_end_ms,
            "lastRunAtMs": verdict.last_run_at_ms,
            "lastRunStatus": verdict.last_run_status,
            "lastDeliveryStatus": verdict.last_delivery_status,
            "exitCode": verdict.exit_code,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return human, machine


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Issue #142 P1-C silent not-delivered delivery verifier "
            "(read-only vs gateway; alert-only, no auto-recovery)"
        )
    )
    parser.add_argument("--job-id", default=DEFAULT_JOB_ID)
    parser.add_argument(
        "--window-minutes",
        type=int,
        default=DEFAULT_WINDOW_MINUTES,
        help="expected completion window after 21:00 Asia/Shanghai (default 45)",
    )
    parser.add_argument(
        "--now",
        default=None,
        help=(
            "override 'now' for tests: ISO-8601 (assumed Asia/Shanghai when "
            "naive) or epoch milliseconds"
        ),
    )
    parser.add_argument(
        "--fixture-file",
        default=None,
        type=Path,
        help="read the cron-get payload from a JSON file instead of invoking "
        "the gateway (tests / offline dry runs)",
    )
    parser.add_argument(
        "--openclaw-bin",
        default="openclaw",
        help="openclaw binary path (default: openclaw on PATH)",
    )
    return parser.parse_args(argv)


def resolve_now_ms(raw: Optional[str]) -> int:
    if raw is None:
        return int(datetime.now(tz=ZoneInfo("UTC")).timestamp() * 1000)
    stripped = raw.strip()
    if stripped.isdigit():
        return int(stripped)
    dt = datetime.fromisoformat(stripped)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return _ms(dt)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    now_ms = resolve_now_ms(args.now)

    if args.fixture_file is not None:
        payload: dict = json.loads(args.fixture_file.read_text(encoding="utf-8"))
    else:
        payload = run_cron_get(
            build_cron_get_argv(args.job_id, args.openclaw_bin)
        )

    verdict = classify(payload, now_ms=now_ms, window_minutes=args.window_minutes)
    human, machine = format_outputs(verdict)
    print(human)
    if verdict.classification == CLASS_DELIVERY_ANOMALY:
        print(machine)
    return verdict.exit_code


if __name__ == "__main__":
    sys.exit(main())
