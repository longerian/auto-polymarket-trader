"""V3-07O read-only T-2 window observations under Prefect."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from prefect import flow, task


class T2WindowEntrypointRefused(Exception):
    """Fixed refusal before importing the trader package."""


# One fixed synthetic kickoff batch: a plain same-UTC-day instant, a
# negative-offset aware representation, and one instant carried twice —
# once in UTC and once Beijing-aware — so the two kickoff-relative pure
# helpers are characterized on their exact UTC normalization, their
# kickoff - 2h / kickoff - 60s edges, and the UTC-day rollover those
# subtractions cross at midnight.
_INPUT_KICKOFFS = (
    "2026-12-06T12:00:00Z",
    "2026-12-06T16:30:45-05:00",
    "2026-12-07T00:00:00Z",
    "2026-12-07T08:00:00+08:00",
)


def _refuse_checkout_env_local(checkout_root: Path) -> Path:
    try:
        root = Path(checkout_root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise T2WindowEntrypointRefused("t2_window_entrypoint_refused") from None
    try:
        os.lstat(root / ".env.local")
    except FileNotFoundError:
        return root
    except OSError:
        raise T2WindowEntrypointRefused("t2_window_entrypoint_refused") from None
    raise T2WindowEntrypointRefused("t2_window_entrypoint_refused")


def _load_t2_helpers(checkout_root: Path | None = None):
    # The scheduled child refuses checkout configuration before importing
    # trader; lstat observes only whether the node exists, never its contents.
    supplied = (
        Path(__file__).resolve().parents[2]
        if checkout_root is None
        else Path(checkout_root)
    )
    _refuse_checkout_env_local(supplied)
    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    try:
        from trader.automation import (  # noqa: PLC0415
            t2_scheduled_for,
            t2_usable_until,
        )
    except Exception:
        raise RuntimeError("T-2 window helpers unavailable") from None
    return (t2_scheduled_for, t2_usable_until)


def _utc_stamp(value: datetime) -> str:
    # Kickoff INPUT normalization only: a synthetic batch entry may
    # deliberately carry a non-UTC aware representation.
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _require_utc_stamp(value: datetime) -> str:
    # Helper OUTPUTS are never normalized: a naive or non-UTC window
    # edge is itself the regression, so fail closed on it instead of
    # silently converting it, and serialize the already-UTC value
    # directly.
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise RuntimeError("T-2 window helper returned a non-UTC datetime")
    return value.isoformat().replace("+00:00", "Z")


def observe_t2_windows() -> list[dict[str, str]]:
    (t2_scheduled_for, t2_usable_until) = _load_t2_helpers()
    rows: list[dict[str, str]] = []
    for kickoff_input in _INPUT_KICKOFFS:
        kickoff = datetime.fromisoformat(kickoff_input.replace("Z", "+00:00"))
        rows.append(
            {
                "kickoff_input": kickoff_input,
                "kickoff_utc": _utc_stamp(kickoff),
                "scheduled_for_utc": _require_utc_stamp(
                    t2_scheduled_for(kickoff)
                ),
                "usable_until_utc": _require_utc_stamp(
                    t2_usable_until(kickoff)
                ),
            }
        )
    return rows


def _write_observation(rows: list[dict[str, str]]) -> None:
    # PREFECT_HOME is the harness-owned temporary root; output contains
    # only bounded timestamps — the fixed kickoff inputs and their two
    # kickoff-relative window edges.
    root = Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
    path = root / "t2-window-observation.json"
    encoded = (json.dumps(rows, sort_keys=True, separators=(",", ":")) + "\n").encode()
    temporary = root / "t2-window-observation.tmp"
    temporary.write_bytes(encoded)
    temporary.replace(path)


@task(
    name="daily-review-sidecar",
    task_run_name="daily-review-sidecar",
    retries=0,
    persist_result=False,
)
def _observe_t2_windows() -> None:
    _write_observation(observe_t2_windows())


@flow(name="daily-review-sidecar", retries=0, persist_result=False, log_prints=False)
def t2_window_flow() -> None:
    _observe_t2_windows()
