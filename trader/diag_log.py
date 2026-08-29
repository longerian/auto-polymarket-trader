"""Local diagnostic logging for operation failures.

The sanitized durable ``last_error`` and operator-facing stderr stay
masked by contract (issues #35/#80); the complete exception text and
traceback are appended only to ``logs/operation-failures.log`` for local
root-cause triage. The log never crosses into the database, channel
output, or stdout/stderr.

Silently no-ops under pytest so test suites cannot pollute the real
diagnostic log.
"""

from __future__ import annotations

import os
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path


def log_operation_failure(exc: BaseException, workflow_id: str | None = None) -> None:
    scope = f" workflow={workflow_id}" if workflow_id else ""
    print(f"[operation-failure{scope}] {type(exc).__name__}", file=sys.stderr)
    if os.environ.get("PYTEST_CURRENT_TEST"):
        # Tests exercise the failure paths constantly; skip file writes.
        return
    try:
        line = (
            f"{datetime.now(UTC).isoformat()}{scope} "
            f"{type(exc).__name__}: {exc}\n"
        )
        details = "".join(
            traceback.format_exception(type(exc), exc, exc.__traceback__)
        )
        Path("logs").mkdir(parents=True, exist_ok=True)
        with open("logs/operation-failures.log", "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.write(details)
            fh.write("\n")
    except OSError:
        # Diagnostics must never break the failure path itself.
        pass
