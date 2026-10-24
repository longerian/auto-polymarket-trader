"""Fixture/local-only Prefect orchestration POC (V3-05A).

This module is the one narrow Prefect experiment authorized by the
frozen boundary ADR
``docs/architecture/2026-10-25-v3-05a-prefect-local-operational-poc-adr.md``.
It proves only that a local, direct, synchronous Prefect invocation
can observe operational invocation, completion, failure, and a
fixture-bounded timeout around exactly one injected read-only
application port. It is not a scheduler, deployment, worker, retry
policy, recovery mechanism, or entrypoint, and it must never be
imported by any domain, application, persistence, candidate-store,
V2, CLI, trading, or OpenClaw/Gateway module. Prefect stays an
optional extra (``v3-prefect-poc``), absent from every normal
production install.

Dependency direction (ADR "Dependency direction and allowed files"):

.. code-block:: text

    Prefect flow/task -> this local runtime adapter
        -> injected read-only application port
            -> fixture fake returning one existing immutable V3
               daily-review continuation projection value

The port is declared here as the minimal structural protocol the
experiment codes against: one ``read_continuation`` operation whose
return value is the already-existing immutable continuation
projection value. The adapter imports no ``trader`` module (the
frozen import guards forbid that direction for this package), so the
projection value crosses the port as an opaque immutable object; the
hermetic tests in ``tests/test_v3_sidecar_prefect_poc.py`` build that
value with the pure deterministic continuation projector and prove
the returned observation equals it byte-for-byte.

The task and flow accept exactly one argument: the port. They accept
no raw database connection, no store, no writer, no user path, no
secret material, and no runtime configuration of any kind. There is
no path from here to a business writer, and nothing here advances a
job or checkpoint, nor creates, validates, upgrades, or verifies any
semantic outcome; any recorded green value stays an unverified claim.

The task carries a deliberately small ``timeout_seconds`` bound for
documentation only: per the Prefect v3 documentation checked in the
ADR, task timeouts cannot interrupt blocking work under the default
thread-pool runner, and the pinned version's enforcement on the
direct synchronous call path is platform-dependent — its cancellation
module never enforces a sync scope on Windows, while its POSIX alarm
scope can interrupt blocking work from the main thread. The POC's
portable bounded-timeout observation therefore uses a fixture that
enforces its own deterministic deadline; the hermetic tests
characterize the native bound per platform instead of claiming a
uniform outcome or that cancellation was observed.
"""

from typing import Protocol, runtime_checkable

from prefect import flow, task

#: Frozen names of the one flow and the one task of the experiment.
POC_FLOW_NAME = "daily-review-continuation-observation-poc"
POC_TASK_NAME = "observe-continuation-read"

#: Documentation-only task bound (seconds). Enforcement on the direct
#: synchronous call path is platform-dependent; see the module
#: docstring and ADR.
POC_TASK_TIMEOUT_SECONDS = 0.3


@runtime_checkable
class ContinuationReadPort(Protocol):
    """The one narrow injected read-only application port.

    ``read_continuation`` returns one already-existing immutable
    continuation projection value, or raises to surface a failure.
    Implementations in the POC are fixture fakes only; the adapter
    assumes no concrete implementation, holds no reference beyond the
    call, and offers no write, retry, scheduling, or recovery shape.
    Runtime-checkable so the flow's parameter validation rejects any
    injected object that is not shaped exactly like this port.
    """

    def read_continuation(self) -> object: ...


@task(name=POC_TASK_NAME, timeout_seconds=POC_TASK_TIMEOUT_SECONDS, retries=0)
def read_continuation_observation(port: ContinuationReadPort) -> object:
    """One operational observation: call the port's single read.

    Synchronous direct-call usage only. The returned value is the
    port's existing immutable read value, passed through untouched;
    it is an operational observation, never a business transition.
    """

    return port.read_continuation()


@flow(name=POC_FLOW_NAME)
def observe_continuation_read(port: ContinuationReadPort) -> object:
    """The one local fixture-only flow of the experiment.

    Invokes the single observation task synchronously and returns its
    observation. Completion is an operational fact only: it advances
    no job, appends no checkpoint, and asserts no semantic outcome.
    """

    return read_continuation_observation(port)
