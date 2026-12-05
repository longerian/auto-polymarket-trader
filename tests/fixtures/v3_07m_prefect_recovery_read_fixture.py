"""Test-only readback of due recovery retry identifiers under Prefect."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from prefect import flow, task


class RecoveryEntrypointRefused(Exception):
    """Fixed refusal before importing the trader package."""


def _refuse_checkout_env_local(checkout_root: Path) -> Path:
    try:
        root = Path(checkout_root).resolve(strict=True)
    except OSError:
        raise RecoveryEntrypointRefused("recovery_entrypoint_refused") from None
    try:
        os.lstat(root / ".env.local")
    except FileNotFoundError:
        return root
    except OSError:
        raise RecoveryEntrypointRefused("recovery_entrypoint_refused") from None
    raise RecoveryEntrypointRefused("recovery_entrypoint_refused")


def _load_recovery_selector(checkout_root: Path | None = None):
    # Resolve and guard before importing trader: trader.__init__ reads and
    # retains checkout-root .env.local values. lstat only observes presence.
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
        from trader.net_recovery import (  # noqa: PLC0415
            RETRY_KIND_BASE_SCAN,
            due_network_retries,
        )
    except Exception:
        # Keep import failures free of exception messages and values.
        raise RuntimeError("recovery selector unavailable") from None
    return RETRY_KIND_BASE_SCAN, due_network_retries


_RETRY_KIND_BASE_SCAN, _due_network_retries = _load_recovery_selector()
_NOW = "2026-12-05T12:00:00Z"
_DUE_IDS = ("v3-07m-base-due-a", "v3-07m-base-due-b")
_EXCLUDED_IDS = (
    "v3-07m-base-future",
    "v3-07m-base-leased",
    "v3-07m-t2-passive",
)


def write_recovery_fixture(root: Path) -> Path:
    """Create the closed synthetic retry fixture without trader imports."""
    import sqlite3

    root.mkdir(parents=True, exist_ok=False)
    path = root / "retries.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE network_retries (
              id INTEGER PRIMARY KEY,
              failure_domain TEXT NOT NULL,
              retry_kind TEXT NOT NULL,
              scope_key TEXT NOT NULL,
              workflow_id TEXT,
              retry_reason TEXT NOT NULL,
              retry_count INTEGER NOT NULL DEFAULT 0,
              last_failure_at TEXT NOT NULL,
              next_retry_at TEXT NOT NULL,
              retry_after_source TEXT,
              payload_json TEXT NOT NULL DEFAULT '{}',
              lease_expires_at TEXT,
              UNIQUE(failure_domain, retry_kind, scope_key)
            )
            """
        )
        fixed_rows = (
            ("v3-07m-base-due-a", "base_scan", "2026-12-05T11:59:00Z", None),
            ("v3-07m-base-due-b", "base_scan", "2026-12-05T12:00:00Z", None),
            ("v3-07m-base-future", "base_scan", "2026-12-05T12:01:00Z", None),
            (
                "v3-07m-base-leased",
                "base_scan",
                "2026-12-05T11:59:00Z",
                "2026-12-05T12:01:00Z",
            ),
            ("v3-07m-t2-passive", "t2_candidate", "2026-12-05T11:59:00Z", None),
        )
        conn.executemany(
            """
            INSERT INTO network_retries(
              failure_domain, retry_kind, scope_key, workflow_id,
              retry_reason, retry_count, last_failure_at, next_retry_at,
              retry_after_source, payload_json, lease_expires_at
            ) VALUES (?, ?, ?, NULL, 'synthetic', 0,
                      '2026-12-05T11:55:00Z', ?, NULL, '{}', ?)
            """,
            [
                ("polymarket_proxy", kind, identifier, next_retry, lease)
                for identifier, kind, next_retry, lease in fixed_rows
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _inputs_root() -> Path:
    root = Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
    inputs = root / "recovery-inputs"
    if inputs.resolve(strict=True) != inputs:
        raise RuntimeError("recovery fixture path escaped its test root")
    return inputs


def _read_due_ids(inputs_root: Path | None = None) -> tuple[str, ...]:
    import sqlite3
    from datetime import UTC, datetime

    db_path = (
        _inputs_root() if inputs_root is None else inputs_root.resolve(strict=True)
    ) / "retries.db"
    uri = db_path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        rows = _due_network_retries(
            conn,
            now=datetime.fromisoformat(_NOW.replace("Z", "+00:00")).astimezone(UTC),
            retry_kinds=(_RETRY_KIND_BASE_SCAN,),
        )
        return tuple(sorted(row.scope_key for row in rows))
    finally:
        conn.close()


def _write_observation(ids: tuple[str, ...]) -> None:
    # This is synthetic test evidence under the isolated Prefect temp root,
    # separate from the closed input fixture and any authoritative store.
    path = (
        Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
        / "recovery-observation.json"
    )
    body = {"state": "scheduled_read_complete", "due_ids": list(ids)}
    encoded = (json.dumps(body, sort_keys=True, separators=(",", ":")) + "\n").encode()
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(path)


@task(
    name="recovery-read-exact",
    task_run_name="recovery-read-exact",
    retries=0,
    persist_result=False,
)
def _observe_due_ids() -> None:
    ids = _read_due_ids()
    if ids != _DUE_IDS:
        raise RuntimeError("unexpected scheduled recovery identifiers")
    if any(identifier in ids for identifier in _EXCLUDED_IDS):
        raise RuntimeError("excluded recovery identifier was selected")
    _write_observation(ids)


@task(
    name="recovery-read-boundary",
    task_run_name="recovery-read-boundary",
    retries=0,
    persist_result=False,
)
def _verify_selector_boundaries() -> None:
    ids = _read_due_ids()
    if "v3-07m-base-due-a" not in ids:
        raise RuntimeError("due base retry was omitted")
    for identifier in _EXCLUDED_IDS:
        if identifier in ids:
            raise RuntimeError("excluded recovery identifier was selected")


@flow(name="daily-review-sidecar", retries=0, persist_result=False, log_prints=False)
def recovery_read_flow():
    _observe_due_ids()
    _verify_selector_boundaries()
