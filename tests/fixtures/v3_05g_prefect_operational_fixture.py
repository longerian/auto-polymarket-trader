"""V3-05G test-only fixture: the synthetic Prefect
``daily-review-sidecar`` flows/tasks for the bounded-retry and
native-task-timeout scenarios.

This module is the importable deployment entrypoint the bounded
V3-05G Runner/ProcessWorker path may load inside a spawned flow-run
process. It is test-only per the frozen 05G ADR boundary:

- bounded retry: one task declaring exactly one Prefect retry
  (``retries=1`` with an explicit zero retry delay) whose sole
  test-owned fake read-only port raises the one fixed, non-sensitive
  controlled exception on its first call and returns the fixed
  synthetic value on its one allowed retry call; a third port call
  fails closed so no unbounded attempt pattern can pass silently;
- native task timeout: one task declaring a short, finite, explicit
  Prefect ``timeout_seconds`` with retries disabled (``retries=0``)
  whose sole
  test-owned fake read-only port blocks for one finite fixture
  duration strictly longer than that timeout; the port itself never
  raises a timeout of its own, so terminal FAILED evidence can only
  be attributed to Prefect's declared task timeout and never to a
  fixture-raised ``TimeoutError``; a second port call fails closed;
- every name is a plain frozen synthetic literal, and each task pins
  the pinned decorator's supported ``task_run_name`` parameter (a
  plain-string template over no parameters) so the persisted task-run
  name carries no generated suffix and downstream reader assertions
  stay exact;
- no production import (never the ``trader`` package, whose
  initializer parses the repository-root ``.env.local`` at import
  time), no network client, no credential, no repository or store
  handle, no filesystem path, and no business writer: the tasks only
  call their test-owned fake read-only port, and nothing here creates,
  validates, promotes, or infers a DomainJob attempt, checkpoint
  transition, semantic outcome, NO_TRADE result, recommendation, or
  GREEN claim — terminal COMPLETED/FAILED states and a persisted task
  ``run_count`` are runtime execution evidence only;
- the third V3-05G scenario (restart before claim) deliberately adds
  no fixture here: it reuses an already-frozen entrypoint and only
  exercises the isolated operational store.
"""

from __future__ import annotations

import time

import prefect

#: The frozen synthetic flow and sole-task name for both V3-05G
#: scenarios covered by this fixture: exactly the existing V3-05F
#: ``daily-review-sidecar`` name the operational slice extends (the
#: V3-05F test module literals ``_V3_05F_FLOW_NAME`` /
#: ``_V3_05F_TASK_NAME``), so the 05G runs share one synthetic flow
#: identity with the 05F scheduled sidecar rather than introducing a
#: new name.
FIXTURE_FLOW_AND_TASK_NAME = "daily-review-sidecar"

#: The frozen fixed synthetic value the read-only fixture ports
#: return in their returning cases.
FIXED_SYNTHETIC_PORT_RESULT = "v3-05g-fixed-synthetic-port-result"

#: The frozen short, finite, explicit Prefect task timeout (seconds)
#: for the native-task-timeout scenario.
FIXED_TASK_TIMEOUT_SECONDS = 1.0

#: The frozen finite fixture blocking duration (seconds) for the
#: native-task-timeout scenario's fake read-only port: strictly longer
#: than ``FIXED_TASK_TIMEOUT_SECONDS`` yet finite, so even an
#: unenforced timeout terminates on its own instead of hanging a
#: spawned flow-run process.
FIXED_BLOCKING_PORT_SECONDS = 10.0

#: The frozen exact number of recorded task attempts for the bounded
#: retry scenario: the initial failed attempt plus exactly one retry.
FIXED_RETRY_ATTEMPT_COUNT = 2


class FixedControlledRetryFailure(Exception):
    """The one fixed, non-sensitive controlled first-attempt failure.

    Deliberately carries no message and no data: the observable
    surface of the controlled failure is only the recorded failed
    attempt plus the terminal COMPLETED retry evidence — never an
    exception message, parameters, results, state payloads, logs, or
    task inputs.
    """


#: One flow-run process is allowed exactly the frozen bounded number
#: of fake port invocations per scenario; the guards fail closed on
#: any call beyond that bound instead of letting an unbounded call
#: pattern pass silently.
_RETRY_PORT_CALLS = 0
_TIMEOUT_PORT_CALLS = 0


def _count_retry_port_call() -> int:
    global _RETRY_PORT_CALLS
    _RETRY_PORT_CALLS += 1
    if _RETRY_PORT_CALLS > FIXED_RETRY_ATTEMPT_COUNT:
        raise AssertionError(
            "the V3-05G retry fake port was invoked beyond its one "
            "allowed retry"
        )
    return _RETRY_PORT_CALLS


def _retrying_read_only_port() -> str:
    """The injected read-only fixture port (bounded retry).

    The first call raises the one fixed controlled exception; the
    second call — the task's one allowed retry — returns the fixed
    synthetic value. Any further call fails closed.
    """

    if _count_retry_port_call() == 1:
        raise FixedControlledRetryFailure
    return FIXED_SYNTHETIC_PORT_RESULT


def _count_timeout_port_call() -> None:
    global _TIMEOUT_PORT_CALLS
    _TIMEOUT_PORT_CALLS += 1
    if _TIMEOUT_PORT_CALLS > 1:
        raise AssertionError(
            "the V3-05G timeout fake port was invoked more than once "
            "in one flow-run process"
        )


def _blocking_read_only_port() -> str:
    """The injected read-only fixture port (native task timeout).

    Blocks for exactly one finite fixture duration and then returns
    the fixed synthetic value. It never raises a timeout of its own:
    any terminal FAILED evidence must come from Prefect's declared
    task timeout, never from this fixture.
    """

    _count_timeout_port_call()
    time.sleep(FIXED_BLOCKING_PORT_SECONDS)
    return FIXED_SYNTHETIC_PORT_RESULT


@prefect.task(
    # ``task_run_name`` (the pinned decorator's supported task-run-name
    # parameter, a plain-string template over no parameters) pins the
    # persisted task-run name to the exact frozen literal: the pinned
    # default appends a generated suffix that exact reader assertions
    # must not be loosened to accept.
    name=FIXTURE_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_FLOW_AND_TASK_NAME,
    # Retry exactly once, with an explicit zero retry delay so the
    # bounded cycle is immediate and deterministic. The kwarg names are
    # the pinned decorator's supported ones — ``retry_delay_seconds``,
    # exactly as the pinned 05F source/tests freeze them — never the
    # deprecated aliases.
    retries=1,
    retry_delay_seconds=0,
)
def v3_05g_operational_recovery_task_retry() -> str:
    # The sole task of the bounded-retry scenario: the port's first
    # call raises the one fixed controlled exception and its second
    # call (the one allowed retry) returns the fixed synthetic value,
    # which is discarded — terminal states and the persisted task
    # run_count are the only observations and results are never read.
    return _retrying_read_only_port()


@prefect.flow(name=FIXTURE_FLOW_AND_TASK_NAME)
def v3_05g_operational_recovery_flow_retry() -> None:
    v3_05g_operational_recovery_task_retry()


@prefect.task(
    # Same deterministic frozen task-run name as the retry task: no
    # generated suffix, so exact reader assertions match exactly.
    name=FIXTURE_FLOW_AND_TASK_NAME,
    task_run_name=FIXTURE_FLOW_AND_TASK_NAME,
    # One short, finite, explicit timeout with retries disabled: one
    # attempt only, and terminal FAILED must come from Prefect's own
    # enforcement of this timeout on the verified Linux path. The kwarg
    # name is the pinned decorator's supported one —
    # ``timeout_seconds``, exactly as the pinned 05F source/tests
    # freeze them — never the deprecated alias.
    timeout_seconds=FIXED_TASK_TIMEOUT_SECONDS,
    retries=0,
)
def v3_05g_operational_recovery_task_timeout() -> None:
    # The sole task of the native-task-timeout scenario: the port
    # blocks for the finite fixture duration strictly longer than the
    # declared timeout; the port's eventual fixed synthetic value is
    # discarded — a completed port return is never success evidence
    # for this scenario.
    _blocking_read_only_port()


@prefect.flow(name=FIXTURE_FLOW_AND_TASK_NAME)
def v3_05g_operational_recovery_flow_timeout() -> None:
    v3_05g_operational_recovery_task_timeout()
