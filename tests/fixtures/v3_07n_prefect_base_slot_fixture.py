"""V3-07N read-only Base slot observations under Prefect."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from prefect import flow, task


class BaseSlotEntrypointRefused(Exception):
    """Fixed refusal before importing the trader package."""


_SYNTHETIC_WORKFLOW_ID = "v3-07n-synthetic-workflow"
_INPUT_TIMES_UTC = (
    "2026-12-05T15:59:59Z",
    "2026-12-05T16:00:01Z",
    "2026-12-05T23:59:59Z",
    "2026-12-06T00:00:01Z",
    "2026-12-06T11:59:59Z",
    "2026-12-06T12:00:01Z",
)


def _refuse_checkout_env_local(checkout_root: Path) -> Path:
    try:
        root = Path(checkout_root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise BaseSlotEntrypointRefused("base_slot_entrypoint_refused") from None
    try:
        os.lstat(root / ".env.local")
    except FileNotFoundError:
        return root
    except OSError:
        raise BaseSlotEntrypointRefused("base_slot_entrypoint_refused") from None
    raise BaseSlotEntrypointRefused("base_slot_entrypoint_refused")


def _load_base_helpers(checkout_root: Path | None = None):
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
            automation_run_id,
            base_scheduled_for,
            build_base_directive,
            next_base_occurrence,
        )
    except Exception:
        raise RuntimeError("Base slot helpers unavailable") from None
    return (
        automation_run_id,
        base_scheduled_for,
        build_base_directive,
        next_base_occurrence,
    )


def _as_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def observe_base_slots() -> list[dict[str, str]]:
    (
        automation_run_id,
        base_scheduled_for,
        build_base_directive,
        next_base_occurrence,
    ) = _load_base_helpers()
    rows: list[dict[str, str]] = []
    for input_utc in _INPUT_TIMES_UTC:
        instant = _as_utc(input_utc)
        slot = base_scheduled_for(instant)
        next_slot = next_base_occurrence(instant)
        directive = build_base_directive(_SYNTHETIC_WORKFLOW_ID, instant)
        if directive.scheduled_for != slot:
            raise RuntimeError("Base directive slot mismatch")
        rows.append(
            {
                "input_utc": input_utc,
                "slot_utc": slot.isoformat().replace("+00:00", "Z"),
                "next_slot_utc": next_slot.isoformat().replace("+00:00", "Z"),
                "run_id": automation_run_id(directive),
            }
        )
    return rows


def _write_observation(rows: list[dict[str, str]]) -> None:
    # PREFECT_HOME is the harness-owned temporary root; output contains only
    # bounded timestamps and the synthetic occurrence identifier.
    root = Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
    path = root / "base-slot-observation.json"
    encoded = (json.dumps(rows, sort_keys=True, separators=(",", ":")) + "\n").encode()
    temporary = root / "base-slot-observation.tmp"
    temporary.write_bytes(encoded)
    temporary.replace(path)


@task(
    name="daily-review-sidecar",
    task_run_name="daily-review-sidecar",
    retries=0,
    persist_result=False,
)
def _observe_base_slots() -> None:
    _write_observation(observe_base_slots())


@flow(name="daily-review-sidecar", retries=0, persist_result=False, log_prints=False)
def base_slot_flow() -> None:
    _observe_base_slots()
