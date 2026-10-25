"""Fixture/local-only Prefect orchestration POC (V3-05A).

This module is the one narrow Prefect experiment authorized by the
frozen boundary ADR
``docs/architecture/2026-10-25-v3-05a-prefect-local-operational-poc-adr.md``.
It proves only that a local, direct, synchronous Prefect invocation
can observe operational invocation, completion, failure, and a
fixture-bounded timeout around exactly one injected read-only
application port. It is not a scheduler, deployment, worker,
caller-configurable retry policy, recovery mechanism, or entrypoint,
and it must never be imported by any domain, application,
persistence, candidate-store, V2, CLI, trading, or OpenClaw/Gateway
module. Prefect stays an optional extra (``v3-prefect-poc``), absent
from every normal production install.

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

V3-05B adds exactly one additive capability on top of the runs above:
a narrow, read-only observation of the terminal flow/task history the
Prefect-owned local runtime store already retains
(``read_local_terminal_history``). It is documented by the frozen
boundary ADR
``docs/architecture/2026-10-25-v3-05b-prefect-runtime-store-history-adr.md``
and characterized in two OS processes by the same hermetic tests: one
process creates a completed and a failed run and exits; a fresh second
process reads both runs' identity, terminal state, and failure text
from the same isolated store. The reader performs no write of any
kind, starts no flow or task, and returns only run identity and state
text. Its scope admits no caller input of any kind: the flow-name
match is bound to ``POC_FLOW_NAME`` exactly (no selectable target),
and only runs whose state type is in the explicitly frozen terminal
set ``POC_TERMINAL_STATE_TYPES`` are returned — a store holding a
nonterminal run (the RUNNING/SCHEDULED run a crashed process can
leave behind) yields nothing for it, never a record misnamed
"terminal". Per the measured pinned-version behavior it deliberately
exposes
no run parameters: the local store persists flow-run parameters
including the serialized injected port object, so a reader that
surfaced them would surface fixture-held values that must stay
unrendered. Prefect COMPLETED, FAILED, and readable failure text
remain operational observations only — never business success,
semantic health, or a DomainJob/checkpoint transition.

V3-05C adds exactly one bounded operational setting on top of the
runs above: the POC task carries a fixed, strictly finite retry bound
(``POC_TASK_RETRIES`` — at most one retry after the initial attempt,
at most two total port calls) with a deterministic zero delay
(``POC_TASK_RETRY_DELAY_SECONDS``). It is documented by the frozen
boundary ADR
``docs/architecture/2026-10-25-v3-05c-prefect-fixture-retry-isolation-adr.md``
and characterized by the same hermetic tests: a transient attempt-one
failure followed by an attempt-two success, a fixed always-failing
port stopping at the bound with a terminal failure, and an
independent sibling run completing in the same isolated store after
an exhausted failure. Prefect task retries are operational attempts
only — completely independent of ``DomainJob`` attempts, checkpoint
state, retry-later meaning, sidecar semantic outcome, or GREEN — and
the measured pinned-version facts the tests rely on are: every failed
attempt consumes the bound (the engine applies no exception
classifier), a zero delay transitions the task run straight to an
immediate RUNNING-type ``Retrying`` state (no scheduled wait or
backoff), the retry re-runs the same task run (no second task-run
row, so the 05B store-shape observations hold), and the terminal
state the run settles into is exactly what the unchanged 05B reader
returns. The reader's only 05C revision is the one additive field the
revised ADR permits: the safe integer ``run_count`` copied from the
same rows its two existing queries already return, so the
Prefect-recorded attempt count (2 on a task run whose one retry ran,
1 on a single-attempt task run) is read back directly instead of
being inferred from a fixture counter. Everything else about the
reader is untouched — no arguments, no caller selector, no new or
broader queries, no state history, no parameters, no result payload
— so no intermediate-attempt state is claimed anywhere, only the
terminal state plus its recorded attempt count.
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from prefect import flow, task

#: Frozen names of the one flow and the one task of the experiment.
POC_FLOW_NAME = "daily-review-continuation-observation-poc"
POC_TASK_NAME = "observe-continuation-read"

#: Documentation-only task bound (seconds). Enforcement on the direct
#: synchronous call path is platform-dependent; see the module
#: docstring and ADR.
POC_TASK_TIMEOUT_SECONDS = 0.3

#: The frozen, strictly finite operational retry bound on the POC task
#: (V3-05C): at most ONE retry after the initial attempt — at most two
#: total port calls. Fixed here, never caller-supplied: no retry-count
#: argument, exception classifier, configurable delay, or policy object
#: exists anywhere on this surface. These are Prefect operational
#: attempts only, completely independent of ``DomainJob`` attempts,
#: checkpoint state, retry-later meaning, sidecar semantic outcome, or
#: GREEN.
POC_TASK_RETRIES = 1

#: The deterministic delay between those operational attempts: zero.
#: In the pinned Prefect version a zero delay is falsy in the task
#: engine, which therefore transitions the retried task run straight
#: to its immediate ``Retrying`` state (a RUNNING-type state) — no
#: scheduled wait, no backoff, no jitter — so the bounded retry is
#: deterministic in time as well as in count.
POC_TASK_RETRY_DELAY_SECONDS = 0

#: Explicit result bound for the read-only history queries. The pinned
#: Prefect version requires an integer limit on its run-filter
#: endpoints (an unset one is rejected), so the bound is part of the
#: measured read boundary, not an arbitrary choice.
POC_HISTORY_READ_LIMIT = 50

#: The explicitly frozen terminal flow/task state types the reader may
#: return: exactly the two terminal Prefect state types this POC's
#: characterization observed being written. A record named "terminal"
#: must actually be terminal — a crashed process can leave a
#: RUNNING/SCHEDULED run in the store, and any such run is excluded
#: here rather than returned. Other Prefect state types stay excluded
#: until a revision of the frozen ADR characterizes them.
POC_TERMINAL_STATE_TYPES = frozenset({"COMPLETED", "FAILED"})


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


@task(
    name=POC_TASK_NAME,
    timeout_seconds=POC_TASK_TIMEOUT_SECONDS,
    retries=POC_TASK_RETRIES,
    retry_delay_seconds=POC_TASK_RETRY_DELAY_SECONDS,
)
def read_continuation_observation(port: ContinuationReadPort) -> object:
    """One operational observation: call the port's single read.

    Synchronous direct-call usage only. The returned value is the
    port's existing immutable read value, passed through untouched;
    it is an operational observation, never a business transition.

    The task carries the frozen bounded operational retry setting
    (V3-05C): Prefect may re-invoke this one read once after a failed
    attempt — at most two total port calls, with a deterministic zero
    delay — and then stops. Those retries are engine-owned operational
    attempts only: the pinned version applies no exception classifier
    (every failure of an attempt consumes the bound), a retry re-runs
    the same task run, and no attempt here is a ``DomainJob`` attempt,
    a checkpoint transition, a recovery, or a semantic event of any
    kind.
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


@dataclass(frozen=True)
class TerminalRunRecord:
    """One read-only observation of a persisted run's terminal facts.

    Identity (stable id, generated run name, parent flow run for task
    runs) plus state text and one safe integer: ``run_count``, the
    engine-reported operational attempt count copied from the very
    same flow/task run rows the reader's two existing queries already
    return (V3-05C's one permitted additive field — the direct
    Prefect-side evidence that a bounded retry was recorded as
    attempts, never a state-history query). Deliberately carries no
    parameters, no result payload, and no timing or configuration
    detail: the local store persists flow-run parameters including the
    serialized injected port object, so a read surface that carried
    them would carry values that must stay unrendered. Only runs whose
    state type is in the frozen ``POC_TERMINAL_STATE_TYPES`` set ever
    take this shape: a run in any other state — including the
    RUNNING/SCHEDULED run a crashed process can leave behind, or a run
    whose state the read did not return — is excluded, never handed
    back as a record misnamed "terminal".
    """

    run_id: str
    name: str
    state_type: str
    state_name: str
    state_message: str
    run_count: int
    flow_run_id: str | None = None


@dataclass(frozen=True)
class LocalTerminalHistory:
    """The read terminal history of this POC's persisted runs."""

    flow_run_records: tuple[TerminalRunRecord, ...]
    task_run_records: tuple[TerminalRunRecord, ...]


def read_local_terminal_history() -> LocalTerminalHistory:
    """Read this POC's retained terminal run history (V3-05B), read-only.

    Queries the Prefect-owned local runtime store the isolated run
    pins, through Prefect's own client API: in the pinned version a
    client with no configured API target transparently uses Prefect's
    bounded ephemeral loopback service against that same store, so the
    caller's hermetic environment (scrubbed overrides, isolated empty
    working directory) governs where the history resolves — this
    adapter never configures a target itself. Only the two documented
    read queries run; nothing is created, written, retried, or
    executed, and the returned records are immutable observations.

    The query is bound to this POC's frozen flow name — the function
    takes no argument, so no caller can point it at any other flow's
    retained history — and only runs whose state type is in the frozen
    ``POC_TERMINAL_STATE_TYPES`` set are returned, so a nonterminal run
    left in the store by a crashed process is excluded rather than
    reported.

    The measured pinned-version read boundary this relies on, and must
    keep relying on: the run-filter endpoints take an exact ``like_``
    flow-name match (the ``any_`` name filter and the flow-listing
    endpoint return nothing for this store), an integer limit is
    required, and persisted task-run names carry a generated suffix,
    so task records are matched by the frozen task-name prefix. A
    store with no retained runs reads back empty — history is never
    fabricated or inferred.
    """

    import asyncio

    from prefect.client.orchestration import get_client
    from prefect.client.schemas.filters import FlowFilter, FlowFilterName
    from prefect.client.schemas.sorting import FlowRunSort, TaskRunSort

    def _terminal_record(run: object, parent: str | None) -> TerminalRunRecord | None:
        state = getattr(run, "state", None)
        state_type = getattr(state, "type", None)
        state_type_name = str(getattr(state_type, "value", "") or "")
        if state_type_name not in POC_TERMINAL_STATE_TYPES:
            return None
        return TerminalRunRecord(
            run_id=str(run.id),
            name=run.name,
            state_type=state_type_name,
            state_name=str(getattr(state, "name", "") or ""),
            state_message=str(getattr(state, "message", "") or ""),
            run_count=int(getattr(run, "run_count", 0) or 0),
            flow_run_id=parent,
        )

    async def _read() -> LocalTerminalHistory:
        name_filter = FlowFilter(name=FlowFilterName(like_=POC_FLOW_NAME))
        async with get_client() as client:
            flow_runs = await client.read_flow_runs(
                flow_filter=name_filter,
                sort=FlowRunSort.ID_DESC,
                limit=POC_HISTORY_READ_LIMIT,
            )
            task_runs = await client.read_task_runs(
                flow_filter=name_filter,
                sort=TaskRunSort.ID_DESC,
                limit=POC_HISTORY_READ_LIMIT,
            )
        return LocalTerminalHistory(
            flow_run_records=tuple(
                record
                for record in (_terminal_record(run, None) for run in flow_runs)
                if record is not None
            ),
            task_run_records=tuple(
                record
                for record in (
                    _terminal_record(run, str(run.flow_run_id))
                    for run in task_runs
                    if run.name.startswith(POC_TASK_NAME)
                )
                if record is not None
            ),
        )

    return asyncio.run(_read())
