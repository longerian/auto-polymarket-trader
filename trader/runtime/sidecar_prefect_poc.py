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
state the run settles into is exactly what the 05B reader returns.
The reader's only 05C revision is the one additive field the revised
ADR permits: the safe integer ``run_count`` copied from the
same rows its two existing queries already return, so the
Prefect-recorded attempt count (2 on a task run whose one retry ran,
1 on a single-attempt task run) is read back directly instead of
being inferred from a fixture counter. Everything else about the
reader is untouched — no arguments, no caller selector, no new or
broader queries, no state history, no parameters, no result payload
— so no intermediate-attempt state is claimed anywhere, only the
terminal state plus its recorded attempt count.

V3-05E1 adds exactly one fixture-only schedule-description
characterization on top of the same isolated store: one explicitly
synthetic, future-only cron schedule persisted as paused-deployment
METADATA through the same direct local API loopback path the 05B
reader already uses, read back as normalized operational fields, and
interpreted to a first next-fire instant from an explicit fixed
timezone-aware observation instant supplied by the fixture. It is
documented by the frozen boundary ADR
``docs/architecture/2026-10-25-v3-05e1-prefect-schedule-metadata-adr.md``
and keeps every 05A–05D rule: no Prefect workflow/deployment serving
runtime (serve, worker, or comparable orchestration process),
deployment CLI, or flow/task execution of any kind is started or
invoked (the flow row is created from a name only, the deployment is
created paused with no entrypoint and no parameters, and no run of
any kind is created); the one service that starts is the explicitly
test-owned ephemeral loopback API process behind the pinned direct
local client — the exact 05A–05D-permitted exception — and the
test-owned teardown stops and reaps it. The store stays the isolated
temporary root, and every
field of the schedule is a frozen module literal — never derived
from the current time, the environment, config files, the host
machine timezone, or any production schedule. The measured
pinned-version facts this surface relies on, and must keep relying
on (established by the ADR's bounded probe before this code
existed): the local store persists schedule metadata only on a
deployment (a serialized schedule object alone is in-memory only);
a deployment read back returns the client transport cron model,
which carries the normalized fields but no date method, while the
pinned server cron model — the model the pinned server itself
reconstructs for persisted deployment schedules — provides the
deterministic date interpretation, returning wall-clock datetimes in
the schedule's own timezone which this surface normalizes to UTC;
and the pinned schema validates a malformed cron and an invalid
timezone name but silently ACCEPTS a missing timezone and a
timezone-naive observation instant (defaulting an omitted one to the
wall clock), so this surface rejects both itself, before any Prefect
call — a naive instant, a timezone-naive record, an unsupported
schedule type, or a malformed field raises instead of ever
producing a fire time. The frozen fixture's DST interpretation is
explained and pinned by an independent stdlib IANA-database
derivation in the tests: the ambiguous 01:30 local time on the
2026-11-01 fall-back boundary resolves to its first occurrence. A
persisted schedule, its next fire, and every read here remain
operational metadata and observations only: nothing here is or
creates a DomainJob, candidate, checkpoint, approval, trade, retry,
semantic outcome, or execution authority, and no real phase, cron,
or production schedule is in scope.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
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

#: Frozen names of the one synthetic schedule-metadata fixture
#: (V3-05E1): a uniquely named test-only flow and deployment inside
#: the isolated local store. No business flow body exists behind the
#: name anywhere — the flow row is metadata only, and nothing
#: carrying these names is ever executed.
POC_SCHEDULE_FLOW_NAME = "synthetic-schedule-metadata-poc-05e1"
POC_SCHEDULE_DEPLOYMENT_NAME = "future-only-fixture-schedule-05e1"

#: The one frozen synthetic schedule description: a literal cron
#: expression (01:30 on the first of every month), a named IANA
#: timezone, and the frozen day-or semantic. Every field is a module
#: literal — nothing is derived from the current time, the
#: environment, config files, the host machine timezone, or a
#: production schedule — and the first fire (2026-11-01 01:30 local,
#: far outside any bounded fixture run) can never become due inside
#: one, on a deployment that is persisted paused with no worker or
#: scheduler anywhere near it.
POC_SCHEDULE_CRON = "30 1 1 * *"
POC_SCHEDULE_TIMEZONE = "America/New_York"
POC_SCHEDULE_DAY_OR = True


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


@dataclass(frozen=True)
class SyntheticScheduleRecord:
    """One read-only observation of the persisted synthetic schedule.

    The normalized operational fields of the one frozen deployment
    schedule (V3-05E1): deployment identity, the paused flag, the
    schedule's active flag and type name, and the three
    behavior-bearing cron fields. Deliberately carries no parameters,
    no entrypoint, no storage/build/infrastructure detail, no result
    payload, and no timing beyond the description itself. Every
    record this module returns holds a non-empty ``timezone``; a
    record without one can still be constructed by a caller, but the
    fire-time interpretation rejects it fail-closed — the pinned
    schema itself would accept it.
    """

    deployment_id: str
    deployment_name: str
    paused: bool
    schedule_active: bool
    schedule_type: str
    cron: str
    timezone: str
    day_or: bool


def persist_local_synthetic_schedule() -> SyntheticScheduleRecord:
    """Persist the one frozen synthetic schedule as metadata (V3-05E1).

    Takes no argument: the schedule description is the frozen module
    constants, so no caller input of any kind reaches this surface.
    Through Prefect's direct local client API — the same pinned
    ephemeral loopback path the 05B reader already uses — one flow
    row is created from the frozen name only (no flow body exists or
    is imported) and one paused deployment holding exactly one active
    schedule is created, then read back through the reader below. The
    pinned cron schema validates the frozen description at
    construction, so a malformed constant fails closed before
    anything is persisted. Nothing is executed and no run of any
    kind is created: the returned record is operational metadata
    only — never a scheduling authority — and the paused deployment
    has no worker, scheduler, or execution path attached to it
    anywhere in this POC.
    """

    import asyncio

    from prefect.client.orchestration import get_client
    from prefect.client.schemas.actions import DeploymentScheduleCreate
    from prefect.client.schemas.schedules import CronSchedule

    async def _persist() -> None:
        async with get_client() as client:
            flow_id = await client.create_flow_from_name(
                POC_SCHEDULE_FLOW_NAME
            )
            await client.create_deployment(
                flow_id=flow_id,
                name=POC_SCHEDULE_DEPLOYMENT_NAME,
                schedules=[
                    DeploymentScheduleCreate(
                        schedule=CronSchedule(
                            cron=POC_SCHEDULE_CRON,
                            timezone=POC_SCHEDULE_TIMEZONE,
                            day_or=POC_SCHEDULE_DAY_OR,
                        ),
                        active=True,
                    )
                ],
                paused=True,
            )

    asyncio.run(_persist())
    return read_local_synthetic_schedule()


def read_local_synthetic_schedule() -> SyntheticScheduleRecord:
    """Read the persisted synthetic schedule back, read-only (V3-05E1).

    Queries the isolated local store through the pinned direct local
    client API for exactly the frozen deployment name — the function
    takes no argument, so no caller can point it at any other
    deployment — and normalizes the single schedule it must hold
    into the immutable record. Anything else fails closed: a
    deployment with no schedule or more than one, a schedule that is
    not the pinned cron model, or a persisted description with no
    timezone (the pinned schema accepts one) raises instead of
    returning a defaulted or coerced record. The read mutates
    nothing and interprets nothing; the fire-time interpretation is
    ``first_scheduled_fire_utc`` below.
    """

    import asyncio

    from prefect.client.orchestration import get_client
    from prefect.client.schemas.schedules import CronSchedule

    def _record(deployment: object) -> SyntheticScheduleRecord:
        schedules = list(getattr(deployment, "schedules", None) or ())
        if len(schedules) != 1:
            raise ValueError(
                "the synthetic schedule deployment must hold exactly "
                f"one schedule; found {len(schedules)}"
            )
        entry = schedules[0]
        schedule = getattr(entry, "schedule", None)
        if not isinstance(schedule, CronSchedule):
            raise ValueError(
                "unsupported schedule type on the synthetic deployment: "
                + type(schedule).__name__
            )
        timezone = getattr(schedule, "timezone", None)
        if not timezone:
            raise ValueError(
                "the persisted synthetic schedule has no timezone; "
                "refusing to default one"
            )
        return SyntheticScheduleRecord(
            deployment_id=str(deployment.id),
            deployment_name=str(deployment.name),
            paused=bool(getattr(deployment, "paused", False)),
            schedule_active=bool(getattr(entry, "active", False)),
            schedule_type="CRON",
            cron=str(schedule.cron),
            timezone=str(timezone),
            day_or=bool(schedule.day_or),
        )

    async def _read() -> SyntheticScheduleRecord:
        async with get_client() as client:
            deployment = await client.read_deployment_by_name(
                POC_SCHEDULE_FLOW_NAME + "/" + POC_SCHEDULE_DEPLOYMENT_NAME
            )
        return _record(deployment)

    return asyncio.run(_read())


def first_scheduled_fire_utc(
    record: SyntheticScheduleRecord, observation_instant: datetime
) -> datetime:
    """Interpret a record's first next fire (V3-05E1), deterministically.

    A pure observation over already-read metadata plus one explicit
    fixed timezone-aware observation instant supplied by the fixture —
    never the wall clock: the instant is a required argument, and a
    timezone-naive one is rejected before any Prefect call because
    the pinned schedule helper silently accepts it. The record's
    behavior-bearing fields are reconstructed into the pinned server
    cron model — the same reconstruction the pinned server performs
    for persisted deployment schedules, and the only pinned-version
    path that interprets dates (the read-back client model carries
    the fields but no date method) — which revalidates the cron and
    timezone fail-closed. Exactly the first next fire after the
    observation instant is returned, normalized to a plain stdlib
    timezone-aware UTC datetime — the pinned helper's Prefect
    pendulum datetime never crosses this surface; nothing is
    scheduled, waited for, or executed, and the returned instant is
    an operational observation only.
    """

    if observation_instant.tzinfo is None or (
        observation_instant.utcoffset() is None
    ):
        raise ValueError(
            "the observation instant must be an explicit fixed "
            "timezone-aware datetime; refusing a naive or defaulted anchor"
        )
    if record.schedule_type != "CRON":
        raise ValueError(
            "unsupported schedule type for fire interpretation: "
            + repr(record.schedule_type)
        )
    if not record.timezone:
        raise ValueError(
            "the schedule record has no timezone; refusing to default one"
        )

    import asyncio

    from prefect.server.schemas.schedules import (
        CronSchedule as ServerCronSchedule,
    )

    async def _first_fire() -> datetime:
        schedule = ServerCronSchedule(
            cron=record.cron,
            timezone=record.timezone,
            day_or=record.day_or,
        )
        dates = await schedule.get_dates(1, start=observation_instant)
        if not dates:
            raise ValueError(
                "no upcoming fire exists for the observation instant"
            )
        # The pinned helper returns Prefect's pendulum DateTime; this
        # surface hands back a plain stdlib timezone-aware UTC datetime,
        # so no Prefect or pendulum type ever crosses the observation
        # boundary the declared return type promises.
        fire = dates[0].in_timezone("UTC")
        return datetime(
            fire.year,
            fire.month,
            fire.day,
            fire.hour,
            fire.minute,
            fire.second,
            fire.microsecond,
            tzinfo=UTC,
        )

    return asyncio.run(_first_fire())
