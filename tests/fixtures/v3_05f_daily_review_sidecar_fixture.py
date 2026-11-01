"""V3-05F test-only fixture: the synthetic ``daily-review-sidecar``
Prefect flow/task pair and the deterministic read-only fixture port.

This module is the one importable deployment entrypoint the bounded
V3-05F Runner/ProcessWorker path may load inside a spawned flow-run
process. It is test-only per the frozen 05F ADR boundary:

- the frozen synthetic flow/task name ``daily-review-sidecar`` and
  the frozen fixed synthetic port result, as plain module literals;
- the frozen exact task-run name ``daily-review-sidecar`` with no
  generated suffix: Prefect's default task-run name is the task name
  plus a generated suffix (observed on the pinned 3.8.8 disposable
  Linux diagnostic as ``daily-review-sidecar-<suffix>``), and the
  V3-05F reader assertion expects the exact frozen literal, so each
  fixture task sets the pinned task decorator's supported
  ``task_run_name`` parameter — a plain-string template needing no
  parameters — instead of loosening the assertion to accept a suffix;
- exactly one fake port invocation per flow run: each flow calls its
  sole task once and the task calls the port once, and any second
  port invocation inside one flow-run process fails closed;
- two fixed outcomes only: the success port returns its fixed
  synthetic value and the failure port raises the one fixed,
  non-sensitive controlled exception (no message, no secret, no
  parameter/result surface);
- no production import (never the ``trader`` package, whose
  initializer parses the repository-root ``.env.local`` at import
  time), no network client, no credential, no repository or store
  handle, no filesystem path, and no business writer: nothing here
  creates, validates, promotes, or infers a
  DailyReviewSidecarSemanticOutcome, GREEN claim, or domain state.
"""

from __future__ import annotations

import prefect

#: The frozen synthetic flow and sole-task name (the V3-05F test
#: module literals ``_V3_05F_FLOW_NAME`` / ``_V3_05F_TASK_NAME``).
FIXTURE_FLOW_AND_TASK_NAME = "daily-review-sidecar"

#: The frozen fixed synthetic value the read-only port returns in the
#: success case (the V3-05F test module literal
#: ``_V3_05F_PORT_SUCCESS_RESULT``).
FIXED_SYNTHETIC_PORT_RESULT = "v3-05f-fixed-synthetic-port-result"


class FixedControlledPortFailure(Exception):
    """The one fixed, non-sensitive controlled fixture-port failure.

    Deliberately carries no message and no data: the observable
    surface of the controlled failure is only the terminal FAILED
    state types — never an exception message, parameters, results,
    state payloads, logs, or task inputs.
    """


#: One flow-run process is allowed exactly one fake port invocation;
#: the guard fails closed on any second invocation instead of letting
#: an unbounded call pattern pass silently.
_PORT_CALLS = 0


def _count_port_call() -> None:
    global _PORT_CALLS
    _PORT_CALLS += 1
    if _PORT_CALLS > 1:
        raise AssertionError(
            "the V3-05F fake port was invoked more than once in one "
            "flow-run process"
        )


def _fixed_read_only_port() -> str:
    """The injected read-only fixture port (success): fixed value."""

    _count_port_call()
    return FIXED_SYNTHETIC_PORT_RESULT


def _failing_read_only_port() -> None:
    """The injected read-only fixture port (controlled failure)."""

    _count_port_call()
    raise FixedControlledPortFailure


@prefect.task(
    # ``task_run_name`` (the pinned decorator's supported task-run-name
    # parameter, a plain-string template over no parameters) pins the
    # persisted task-run name to the exact frozen literal: the pinned
    # default appends a generated suffix the frozen 05F assertion
    # must not be loosened to accept.
    name=FIXTURE_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_FLOW_AND_TASK_NAME,
)
def daily_review_sidecar_task_success() -> str:
    # The sole task of the success scenario: one port invocation whose
    # fixed synthetic value is discarded — terminal COMPLETED states
    # are the only success observation and results are never read.
    return _fixed_read_only_port()


@prefect.flow(name=FIXTURE_FLOW_AND_TASK_NAME)
def daily_review_sidecar_flow_success() -> None:
    daily_review_sidecar_task_success()


@prefect.task(
    # Same deterministic frozen task-run name as the success task: no
    # generated suffix, so the frozen 05F assertion matches exactly.
    name=FIXTURE_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_FLOW_AND_TASK_NAME,
)
def daily_review_sidecar_task_failure() -> None:
    # The sole task of the controlled-failure scenario: one port
    # invocation that raises the one fixed exception, so the task and
    # flow become terminal FAILED (no retry, by design).
    _failing_read_only_port()


@prefect.flow(name=FIXTURE_FLOW_AND_TASK_NAME)
def daily_review_sidecar_flow_failure() -> None:
    daily_review_sidecar_task_failure()
