"""Isolated V3-07C child programs: API-handler-only schedule-update cleanup.

Test-only harness of the V3-07C slice of
``docs/architecture/2026-12-03-v3-07c-sidecar-schedule-api-boundary-fixture-adr.md``.
Executed exclusively by ``tests/test_v3_05e3_prefect_scheduler.py`` as
short-lived subprocesses; never imported by the parent test process
except from its exact source path for pure static/drift checks. This
module's top level imports nothing beyond the standard library and
performs no side effect. The module never imports the ``trader``
package (whose initializer parses the repo-root ``.env.local``).

This probe is INDEPENDENT of the frozen 05E3/07A/07B harness
(``tests/v3_05e3_prefect_scheduler_probe.py``): that file is never
edited here, and none of its capabilities are broadened. Each child
loads the frozen harness from its exact source path for one purpose —
to REUSE its intact 05E3 process protections verbatim (the fail-closed
network guard, the credential-scrubbed minimal allowlisted
environment, the exact pin set, the isolated-cwd boundary recorder,
the retained provably-closed event-loop discipline, the events-client
constructor trap, and the read-only SQLite count observation). The
frozen harness's top level is standard-library-only and side-effect
free (proven by its existing static guards), so loading it imports no
Prefect.

``api-boundary <state_root> <secret>`` — the one isolated test-owned
V3-07C probe child. After applying the exact 05E3 child boundary
(scrubbed allowlisted environment, exact pins, fail-closed network
guard, empty isolated cwd — all before the first Prefect import), it
answers exactly one bounded question against pinned Prefect 3.8.8 at
source SHA ``b73b09dc3699489c799dbb40ac5ed2da459e391c``: what does the
genuine in-process API handler
``prefect.server.api.deployments.update_deployment_schedule`` — called
ONCE, with one exact synthetic deployment id, one exact synthetic
schedule id, one typed ``DeploymentScheduleUpdate(active=False)``
action, and a fresh temporary SQLite Prefect DB interface — actually
delete? The fixture is the smallest complete synthetic shape: one
flow; a target deployment carrying the named schedule (initially
active) plus one second schedule; one other deployment carrying its
own schedule; and six synthetic flow-run rows covering every class of
the pinned cleanup predicate (two eligible future auto-scheduled rows
attributed to the two target-deployment schedules, a hand-created
manual future row, a past auto-scheduled row, an
``AwaitingConcurrencySlot`` non-eligible control row, and an eligible
row owned by the other deployment). All IDs are explicit synthetic
UUID constants and all timestamps are explicit UTC constants safely
far in the future (2100-01-01) and past (2000-01-01) — no clock
faking, no sleeps, and no scheduler/Docket/Worker/task/flow execution
of any kind (this scenario never runs ``schedule_deployments``). The
handler alone performs the deletion through its own
``_delete_scheduled_runs`` call inside its own bounded transaction;
this probe NEVER calls a deletion entry point or issues DELETE SQL.
The bounded complete pre-state over the exact owner scope (every
flow-run row of the fresh store, since the store holds only the
fixture) is captured read-only before the call, the post-state after
it, and the exact per-row delta, the surviving rows' byte-identical
field snapshots, the committed active flag of the exact named
schedule, and the untouched flags of the other schedules are recorded
under the shared safe-output mode: only synthetic IDs, counts,
booleans, fixed labels, state names, UTC timestamps, the interpreter
version, and safe exception classes ever reach an output surface —
never an environment value, filesystem path, traceback, raw child
stream, business payload, or logs. A mismatched deployment/schedule
negative boundary is deliberately OMITTED: it would require a second
handler invocation, and this scenario allows exactly one.

``reader-07c <db_path> <secret>`` — the single bounded read-only
reader child of the scenario: it never imports Prefect (it is
standard library plus the frozen stdlib-only 05E3 helper's
guard/allowlist), opens the store through a read-only SQLite URI
only, performs zero socket operations of any kind, and returns
exactly the fixed allow-listed safe fields for the surviving rows
(identifiers, schedule attribution, state type and name, run count,
auto-scheduling, and the UTC scheduled timestamp), the three schedule
active flags, and the two store counts. Its metadata carries only the
role name, the cwd-isolation boolean (checked internally against this
reader's own redirected HOME/TMPDIR — the path itself is never
emitted), the allowlisted environment NAMES, a boolean clean-network
flag, and the interpreter version; a failure records only a fixed
stage label and the safe exception class.

The observed rows are operational Prefect state only: no DomainJob,
candidate, checkpoint, approval, trade, execution result, or semantic
outcome is created, implied, or claimed; no cadence, cancellation,
recovery, readiness, or production fact is asserted anywhere here.
"""

import importlib.util
import inspect
import json
import os
import sqlite3
import subprocess
import sys
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

API_BOUNDARY_PROBE_RESULT_MARK = "V3-07C-API-BOUNDARY-PROBE "
API_BOUNDARY_READER_RESULT_MARK = "V3-07C-API-BOUNDARY-READER "
API_BOUNDARY_READER_META_MARK = "V3-07C-API-BOUNDARY-READER-META "

#: This module's own resolved source path, captured before any chdir:
#: the reader child re-executes it directly and never imports a package.
_SOURCE_PATH = Path(__file__).resolve()

#: The frozen 05E3/07A/07B harness, loaded from its exact source path
#: only for its intact process protections (its top level is proven
#: standard-library-only and side-effect free by its existing static
#: guards). Never edited, never broadened by this probe.
_SHARED_05E3_HELPER_PATH = (
    _SOURCE_PATH.parent / "v3_05e3_prefect_scheduler_probe.py"
)

#: The exact pinned handler module/function this scenario may touch —
#: the ONLY ``prefect.server.api`` module any mode of this probe may
#: import (enforced by a static guard in the parent test module).
HANDLER_MODULE_NAME = "prefect.server.api.deployments"
HANDLER_FUNCTION_NAME = "update_deployment_schedule"

#: The frozen synthetic fixture identity (metadata rows only — no flow
#: body, entrypoint, storage, infrastructure, or port).
FIXTURE_FLOW_NAME = "synthetic-api-boundary-probe-flow-07c"
TARGET_DEPLOYMENT_NAME = "synthetic-api-boundary-target-deployment-07c"
OTHER_DEPLOYMENT_NAME = "synthetic-api-boundary-other-deployment-07c"
TARGET_NAMED_SCHEDULE_SLUG = "fixture-api-boundary-named-schedule-07c"
TARGET_SECOND_SCHEDULE_SLUG = "fixture-api-boundary-second-schedule-07c"
OTHER_DEPLOYMENT_SCHEDULE_SLUG = (
    "fixture-api-boundary-other-deployment-schedule-07c"
)
#: The same frozen UTC cron shape as the 05E3 fixture. It is metadata
#: only here: this scenario never runs the scheduler, so no run is
#: ever materialized from it.
FIXTURE_CRON = "* * * * *"
FIXTURE_TIMEZONE = "UTC"
FIXTURE_DAY_OR = True

#: The explicit synthetic fixture UUIDs (never generated at runtime):
#: one flow, the target deployment with its two schedules (the named
#: schedule the handler updates, and the second schedule that
#: establishes the measured cleanup scope), the other deployment with
#: its own schedule, and the six flow-run rows.
FLOW_ID = uuid.UUID("00000000-0000-4000-8000-0000000007c0")
TARGET_DEPLOYMENT_ID = uuid.UUID("00000000-0000-4000-8000-0000000007c1")
NAMED_SCHEDULE_ID = uuid.UUID("00000000-0000-4000-8000-0000000007c2")
SECOND_SCHEDULE_ID = uuid.UUID("00000000-0000-4000-8000-0000000007c3")
OTHER_DEPLOYMENT_ID = uuid.UUID("00000000-0000-4000-8000-0000000007c4")
OTHER_DEPLOYMENT_SCHEDULE_ID = uuid.UUID(
    "00000000-0000-4000-8000-0000000007c5"
)
RUN_ELIGIBLE_NAMED_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d1")
RUN_ELIGIBLE_SECOND_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d2")
RUN_MANUAL_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d3")
RUN_PAST_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d4")
RUN_AWAITING_SLOT_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d5")
RUN_OTHER_DEPLOYMENT_ID = uuid.UUID("00000000-0000-4000-8000-0000000007d6")

#: The explicit synthetic UTC boundary timestamps: far enough in the
#: future (2100) and past (2000) that the pinned handler's
#: ``future_only`` comparison against the real wall clock needs no
#: clock faking, minute sleep, or any other time trick. Every row
#: carries the same value in ``expected_start_time`` and
#: ``next_scheduled_start_time`` (the predicate column).
FUTURE_RUN_TIME = datetime(2100, 1, 1, 0, 0, 0, tzinfo=UTC)
PAST_RUN_TIME = datetime(2000, 1, 1, 0, 0, 0, tzinfo=UTC)
FIXTURE_STATE_TIMESTAMP = datetime(2000, 1, 1, 0, 0, 0, tzinfo=UTC)

#: The fixed row labels of the six fixture rows (fixed stage labels
#: only — the sole row naming on any output surface).
ROW_LABEL_ELIGIBLE_NAMED = "eligible-future-auto-named-schedule"
ROW_LABEL_ELIGIBLE_SECOND = "eligible-future-auto-second-schedule"
ROW_LABEL_MANUAL = "manual-future"
ROW_LABEL_PAST = "auto-past"
ROW_LABEL_AWAITING_SLOT = "auto-awaiting-concurrency-slot"
ROW_LABEL_OTHER_DEPLOYMENT = "other-deployment-eligible"

#: The pinned ``state_name`` spellings of the fixture rows: a plain
#: SCHEDULED state's derived default name, and the exact name the
#: pinned cleanup predicate excludes.
STATE_NAME_SCHEDULED = "Scheduled"
STATE_NAME_AWAITING_CONCURRENCY_SLOT = "AwaitingConcurrencySlot"

#: The fixed allow-listed fields of one observed flow-run row:
#: identifiers, schedule attribution, state type and name, run count,
#: auto-scheduling, and the UTC scheduled timestamp only — never
#: paths, environment values, parameters, task inputs or results,
#: state payloads, or logs.
API_BOUNDARY_READER_ROW_FIELDS: tuple[str, ...] = (
    "flow_run_id",
    "deployment_id",
    "schedule_id",
    "created_by_type",
    "state_type",
    "state_name",
    "run_count",
    "auto_scheduled",
    "next_scheduled_start_time_utc",
)
#: The fixed allow-listed store counts the reader may report.
API_BOUNDARY_READER_COUNT_FIELDS: tuple[str, ...] = (
    "flow_run",
    "task_run",
)

#: The exact store shape this scenario asserts at its observation
#: points: the fixture (one flow, two deployments, three schedules,
#: six flow-run rows, zero task-run rows) and the endpoint after the
#: single handler call (exactly the two eligible target-deployment
#: rows removed; nothing else changed).
EXPECTED_COUNTS_API_BOUNDARY_FIXTURE = {
    "flow": 1,
    "deployment": 2,
    "deployment_schedule": 3,
    "flow_run": 6,
    "task_run": 0,
}
EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER = {
    "flow": 1,
    "deployment": 2,
    "deployment_schedule": 3,
    "flow_run": 4,
    "task_run": 0,
}

#: The bounded exit wait for the single read-only reader child, and
#: the bounded second-chance reap window after killing an exact child
#: handle on a timeout path — cleanup waits are never unbounded.
READER_DEADLINE_SECONDS = 30.0
KILL_REAP_SECONDS = 10.0


def _load_shared_05e3_helper():
    """Load the frozen 05E3 harness from its exact source path.

    The frozen harness's top level imports only the standard library
    and performs no side effect (proven by its existing static guards),
    so loading it here imports no Prefect. Only its intact process
    protections are used: the fail-closed network guard, the
    credential-scrubbed minimal child environment, the exact pin set,
    the isolated-cwd boundary recorder, the retained provably-closed
    event-loop discipline, the events-client constructor trap, and the
    read-only SQLite count observation.
    """

    spec = importlib.util.spec_from_file_location(
        "v3_05e3_prefect_scheduler_probe", _SHARED_05E3_HELPER_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The frozen 05E3/07A/07B helper module, loaded once from its exact
#: source path for its intact process protections. Loaded lazily on
#: first use (never at import time of this module).
_SHARED_05E3_HELPER = None


def _shared_05e3_helper():
    global _SHARED_05E3_HELPER
    if _SHARED_05E3_HELPER is None:
        _SHARED_05E3_HELPER = _load_shared_05e3_helper()
    return _SHARED_05E3_HELPER


def _orm_model(name: str):
    """One pinned Prefect 3.8.8 ORM model, resolved by exact name.

    The pinned server keeps its SQLAlchemy ORM models at
    ``prefect.server.database.orm_models``. This scenario uses ORM
    rows for its fixture and read-backs exactly like the frozen 05E3
    harness; its only call outside the ORM is the single pinned API
    handler invocation. Fails closed if the exact model name is
    absent. Deferred import: the boundary is already applied.
    """

    from prefect.server.database import orm_models as prefect_orm_models

    model = getattr(prefect_orm_models, name, None)
    if model is None:
        raise AttributeError(
            f"pinned Prefect 3.8.8 ORM model missing from "
            f"prefect.server.database.orm_models: {name}"
        )
    return model


def _normalize_utc(value: object) -> datetime:
    """Normalize one persisted timestamp to a plain aware UTC datetime.

    The same fail-closed rule as the frozen readers: a missing or
    timezone-naive value fails closed instead of being interpreted,
    and a pendulum datetime is normalized to a plain stdlib
    timezone-aware UTC datetime.
    """

    if value is None:
        raise ValueError("missing scheduled timestamp; refusing to default one")
    if value.utcoffset() is None:
        raise ValueError("timezone-naive scheduled timestamp; refusing to interpret")
    if hasattr(value, "in_timezone"):
        value = value.in_timezone("UTC")
    else:
        value = value.astimezone(UTC)
    return datetime(
        value.year,
        value.month,
        value.day,
        value.hour,
        value.minute,
        value.second,
        value.microsecond,
        tzinfo=UTC,
    )


def _state_type_name(value: object) -> str:
    return str(getattr(value, "value", value) or "")


def _created_by_fields(value: object) -> dict[str, str | None]:
    """Extract the flow run's ``created_by`` origin fields, or None."""

    if value is None:
        return {"type": None, "id": None}
    if isinstance(value, dict):
        raw_type = value.get("type")
        raw_id = value.get("id")
    else:
        raw_type = getattr(value, "type", None)
        raw_id = getattr(value, "id", None)
    return {
        "type": None if raw_type is None else str(raw_type),
        "id": None if raw_id is None else str(raw_id),
    }


def _flow_run_observation(run: object) -> dict:
    """Project one ORM flow-run row to the fixed allow-listed fields."""

    created_by = _created_by_fields(getattr(run, "created_by", None))
    return {
        "flow_run_id": str(run.id),
        "deployment_id": str(run.deployment_id),
        "schedule_id": created_by["id"],
        "created_by_type": created_by["type"],
        "state_type": _state_type_name(run.state_type),
        "state_name": (
            None if run.state_name is None else str(run.state_name)
        ),
        "run_count": int(run.run_count),
        "auto_scheduled": bool(run.auto_scheduled),
        "next_scheduled_start_time_utc": _normalize_utc(
            run.next_scheduled_start_time
        ).isoformat(),
    }


def _sorted_rows(rows: list[dict]) -> list[dict]:
    return sorted(
        rows,
        key=lambda row: (
            row["next_scheduled_start_time_utc"],
            row["flow_run_id"],
        ),
    )


async def _api_boundary_async(payload: dict, db_path: Path) -> None:
    """The one bounded V3-07C handler-only scenario, inside one loop.

    The exact 05E3 deferred-import discipline: the caller has already
    scrubbed, pinned, and entered the isolated cwd, so every Prefect
    settings construction runs from the empty directory inside the
    temporary root with only the pinned environment visible. One
    synthetic flow, two unpaused deployments (target + other), three
    schedules, and six synthetic flow-run rows are created through
    direct ORM rows only; the bounded complete pre-state is captured
    read-only; then the pinned API handler
    ``prefect.server.api.deployments.update_deployment_schedule`` is
    called exactly ONCE — in-process, no HTTP/ASGI/TestClient/server —
    with the exact synthetic target deployment id, the exact named
    schedule id, one typed ``DeploymentScheduleUpdate(active=False)``
    action, and this exact temp-SQLite DB interface. The handler opens
    its own bounded transaction, applies its own model update, and
    performs its own future auto-scheduled-run cleanup; this probe
    never calls a deletion entry point or issues DELETE SQL. The
    post-state, the exact per-row delta, the surviving rows' snapshots,
    and the three schedule active flags are then observed read-only.
    Every settings value observed here is checked and recorded only as
    a boolean, per the shared safe-output mode.
    """

    import prefect.server.api.deployments as deployment_api
    from prefect.server.database import provide_database_interface
    from prefect.server.schemas.actions import DeploymentScheduleUpdate
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.schemas.states import StateType
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
    )
    from sqlalchemy import select

    shared = _shared_05e3_helper()

    # Safe-output mode: both settings values are resolved, checked here
    # against their exact expected forms, and reduced to booleans —
    # never recorded — so neither an environment value nor a filesystem
    # path can reach any output surface of this scenario.
    payload["api_url_unset"] = PREFECT_API_URL.value() is None
    payload["db_url_is_expected_temp_sqlite"] = (
        str(PREFECT_API_DATABASE_CONNECTION_URL.value())
        == "sqlite+aiosqlite:///" + str(db_path)
    )
    assert payload["api_url_unset"] is True
    assert payload["db_url_is_expected_temp_sqlite"] is True

    # Handler identity, fail-closed: the module-level name must be the
    # exact raw pinned coroutine function of the exact pinned API
    # module (the pinned FastAPI route decorator returns the original
    # function, so the module attribute is directly awaitable
    # in-process with explicit keyword arguments — no HTTP, ASGI,
    # TestClient, or server of any kind).
    handler = getattr(deployment_api, HANDLER_FUNCTION_NAME, None)
    assert handler is not None, "pinned API handler attribute missing"
    payload["handler_module"] = getattr(handler, "__module__", None)
    payload["handler_qualname"] = getattr(handler, "__qualname__", None)
    payload["handler_is_coroutine_function"] = (
        inspect.iscoroutinefunction(handler)
    )
    assert payload["handler_module"] == HANDLER_MODULE_NAME, payload[
        "handler_module"
    ]
    assert payload["handler_qualname"] == HANDLER_FUNCTION_NAME, payload[
        "handler_qualname"
    ]
    assert payload["handler_is_coroutine_function"] is True, payload

    # Constructor trap: Prefect's server events client may never even
    # be instantiated in this probe, before the single handler call.
    events_client_trap_modules, events_client_instantiations = (
        shared._install_events_client_trap()
    )
    payload["events_client_trap_modules"] = events_client_trap_modules

    deployment_model = _orm_model("Deployment")
    deployment_schedule_model = _orm_model("DeploymentSchedule")
    flow_model = _orm_model("Flow")
    flow_run_model = _orm_model("FlowRun")

    db = provide_database_interface()
    await db.create_db()
    engine = await db.engine()
    engine_disposed = False

    def _synthetic_run(
        *,
        run_id: uuid.UUID,
        deployment_id: uuid.UUID,
        schedule_id: uuid.UUID | None,
        state_name: str,
        run_time: datetime,
        auto_scheduled: bool,
    ) -> object:
        # One synthetic flow-run ORM row. The two eligible auto rows
        # and the other-deployment row carry the exact pinned scheduler
        # attribution (``created_by`` type SCHEDULE with the owning
        # schedule id, exactly as the pinned scheduler writes it); the
        # manual row is hand-created (no attribution, auto_scheduled
        # false). Every row carries run_count 0, the SCHEDULED state
        # type, and the same synthetic UTC value in both
        # ``expected_start_time`` and ``next_scheduled_start_time``
        # (the pinned predicate's timestamp column).
        return flow_run_model(
            id=run_id,
            flow_id=FLOW_ID,
            deployment_id=deployment_id,
            name=f"synthetic-api-boundary-run-{run_id.hex[:8]}",
            state_type=StateType.SCHEDULED,
            state_name=state_name,
            state_timestamp=FIXTURE_STATE_TIMESTAMP,
            run_count=0,
            expected_start_time=run_time,
            next_scheduled_start_time=run_time,
            auto_scheduled=auto_scheduled,
            created_by=(
                None
                if schedule_id is None
                else {"type": "SCHEDULE", "id": str(schedule_id)}
            ),
        )

    async def _read_flow_run_rows() -> list[dict]:
        # The bounded complete owner-scope observation: the store holds
        # only this fixture, so the full flow_run table IS the complete
        # state over the exact owner scope. Read through a fresh
        # session, projected to the fixed allow-listed fields only.
        async with db.session_context() as session:
            runs = (
                (await session.execute(select(flow_run_model)))
                .scalars()
                .all()
            )
        return _sorted_rows([_flow_run_observation(run) for run in runs])

    async def _read_schedule_flags() -> dict[str, bool]:
        # The three schedule active flags, keyed by the exact synthetic
        # schedule-id strings, through a fresh session.
        async with db.session_context() as session:
            rows = (
                (
                    await session.execute(
                        select(deployment_schedule_model).where(
                            deployment_schedule_model.deployment_id.in_(
                                [TARGET_DEPLOYMENT_ID, OTHER_DEPLOYMENT_ID]
                            )
                        )
                    )
                )
                .scalars()
                .all()
            )
        flags = {str(row.id): bool(row.active) for row in rows}
        assert len(flags) == 3, len(flags)
        return flags

    try:
        async with db.session_context(begin_transaction=True) as session:
            # Direct SQLAlchemy ORM rows only — the permitted creation
            # path (same rule as the frozen harness): no model layer,
            # no events client, no endpoint, no server lifecycle, no
            # task registration, no scheduler run.
            session.add(flow_model(id=FLOW_ID, name=FIXTURE_FLOW_NAME))
            session.add(
                deployment_model(
                    id=TARGET_DEPLOYMENT_ID,
                    flow_id=FLOW_ID,
                    name=TARGET_DEPLOYMENT_NAME,
                    paused=False,
                )
            )
            session.add(
                deployment_model(
                    id=OTHER_DEPLOYMENT_ID,
                    flow_id=FLOW_ID,
                    name=OTHER_DEPLOYMENT_NAME,
                    paused=False,
                )
            )
            for schedule_id, slug in (
                (NAMED_SCHEDULE_ID, TARGET_NAMED_SCHEDULE_SLUG),
                (SECOND_SCHEDULE_ID, TARGET_SECOND_SCHEDULE_SLUG),
            ):
                session.add(
                    deployment_schedule_model(
                        id=schedule_id,
                        deployment_id=TARGET_DEPLOYMENT_ID,
                        slug=slug,
                        active=True,
                        parameters={},
                        schedule=CronSchedule(
                            cron=FIXTURE_CRON,
                            timezone=FIXTURE_TIMEZONE,
                            day_or=FIXTURE_DAY_OR,
                        ),
                    )
                )
            session.add(
                deployment_schedule_model(
                    id=OTHER_DEPLOYMENT_SCHEDULE_ID,
                    deployment_id=OTHER_DEPLOYMENT_ID,
                    slug=OTHER_DEPLOYMENT_SCHEDULE_SLUG,
                    active=True,
                    parameters={},
                    schedule=CronSchedule(
                        cron=FIXTURE_CRON,
                        timezone=FIXTURE_TIMEZONE,
                        day_or=FIXTURE_DAY_OR,
                    ),
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_ELIGIBLE_NAMED_ID,
                    deployment_id=TARGET_DEPLOYMENT_ID,
                    schedule_id=NAMED_SCHEDULE_ID,
                    state_name=STATE_NAME_SCHEDULED,
                    run_time=FUTURE_RUN_TIME,
                    auto_scheduled=True,
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_ELIGIBLE_SECOND_ID,
                    deployment_id=TARGET_DEPLOYMENT_ID,
                    schedule_id=SECOND_SCHEDULE_ID,
                    state_name=STATE_NAME_SCHEDULED,
                    run_time=FUTURE_RUN_TIME,
                    auto_scheduled=True,
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_MANUAL_ID,
                    deployment_id=TARGET_DEPLOYMENT_ID,
                    schedule_id=None,
                    state_name=STATE_NAME_SCHEDULED,
                    run_time=FUTURE_RUN_TIME,
                    auto_scheduled=False,
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_PAST_ID,
                    deployment_id=TARGET_DEPLOYMENT_ID,
                    schedule_id=NAMED_SCHEDULE_ID,
                    state_name=STATE_NAME_SCHEDULED,
                    run_time=PAST_RUN_TIME,
                    auto_scheduled=True,
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_AWAITING_SLOT_ID,
                    deployment_id=TARGET_DEPLOYMENT_ID,
                    schedule_id=NAMED_SCHEDULE_ID,
                    state_name=STATE_NAME_AWAITING_CONCURRENCY_SLOT,
                    run_time=FUTURE_RUN_TIME,
                    auto_scheduled=True,
                )
            )
            session.add(
                _synthetic_run(
                    run_id=RUN_OTHER_DEPLOYMENT_ID,
                    deployment_id=OTHER_DEPLOYMENT_ID,
                    schedule_id=OTHER_DEPLOYMENT_SCHEDULE_ID,
                    state_name=STATE_NAME_SCHEDULED,
                    run_time=FUTURE_RUN_TIME,
                    auto_scheduled=True,
                )
            )
            await session.commit()
        payload["fixture_ids"] = {
            "flow_id": str(FLOW_ID),
            "target_deployment_id": str(TARGET_DEPLOYMENT_ID),
            "named_schedule_id": str(NAMED_SCHEDULE_ID),
            "second_schedule_id": str(SECOND_SCHEDULE_ID),
            "other_deployment_id": str(OTHER_DEPLOYMENT_ID),
            "other_deployment_schedule_id": str(OTHER_DEPLOYMENT_SCHEDULE_ID),
        }

        # -- the bounded complete pre-state over the exact owner scope,
        # plus the pre-call schedule flags and store counts --
        counts_fixture = shared.sqlite_read_only_counts(db_path)
        payload["counts_fixture"] = counts_fixture
        assert (
            counts_fixture == EXPECTED_COUNTS_API_BOUNDARY_FIXTURE
        ), counts_fixture
        pre_rows = await _read_flow_run_rows()
        assert len(pre_rows) == 6, len(pre_rows)
        payload["pre_state_rows"] = pre_rows
        pre_by_id = {row["flow_run_id"]: row for row in pre_rows}
        assert set(pre_by_id) == {
            str(run_id)
            for run_id in (
                RUN_ELIGIBLE_NAMED_ID,
                RUN_ELIGIBLE_SECOND_ID,
                RUN_MANUAL_ID,
                RUN_PAST_ID,
                RUN_AWAITING_SLOT_ID,
                RUN_OTHER_DEPLOYMENT_ID,
            )
        }, sorted(pre_by_id)
        flags_pre = await _read_schedule_flags()
        payload["schedule_active_flags_pre"] = flags_pre
        assert flags_pre[str(NAMED_SCHEDULE_ID)] is True, flags_pre
        assert flags_pre[str(SECOND_SCHEDULE_ID)] is True, flags_pre
        assert flags_pre[str(OTHER_DEPLOYMENT_SCHEDULE_ID)] is True, flags_pre

        # -- the single genuine handler invocation: the raw pinned API
        # handler function, called ONCE in-process with the exact
        # synthetic deployment and schedule IDs, one typed action, and
        # this exact pinned temp-SQLite DB interface. The handler opens
        # its own bounded transaction, applies its own model update,
        # and performs its own future auto-scheduled-run cleanup
        # (``_delete_scheduled_runs(auto_scheduled_only=True,
        # future_only=True)``); nothing in this probe calls a deletion
        # entry point or issues DELETE SQL. The submitted update-value
        # fields are the exact pinned dump of the typed action —
        # ``active`` plus the action's non-None empty ``parameters``
        # default — asserted against the frozen harness constant.
        action = DeploymentScheduleUpdate(active=False)
        action_fields = list(
            action.model_dump(exclude_none=True, exclude={"replaces"})
        )
        assert action_fields == list(
            shared.ROLLBACK_MODEL_UPDATE_FIELDS
        ), action_fields
        payload["action_fields"] = action_fields
        payload["action_active_value"] = action.active
        assert payload["action_active_value"] is False, payload
        handler_calls = 0
        # The single call site of the exact pinned handler function —
        # kept as a direct attribute call on the imported module so the
        # parent's static guard can pin it as the ONLY
        # ``update_deployment_schedule`` call anywhere in this probe
        # (this probe never imports the models layer; the handler alone
        # reaches it internally).
        handler_result = await deployment_api.update_deployment_schedule(
            deployment_id=TARGET_DEPLOYMENT_ID,
            schedule_id=NAMED_SCHEDULE_ID,
            schedule=action,
            db=db,
        )
        handler_calls += 1
        payload["handler_calls"] = handler_calls
        payload["handler_returned_none"] = handler_result is None
        assert handler_calls == 1, handler_calls
        assert payload["handler_returned_none"] is True, payload

        # -- the post-state: the exact per-row delta, the surviving
        # rows' byte-identical snapshots, the store counts, and the
        # committed active flag of the exact named schedule --
        counts_after = shared.sqlite_read_only_counts(db_path)
        payload["counts_after_handler"] = counts_after
        assert (
            counts_after == EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER
        ), counts_after
        post_rows = await _read_flow_run_rows()
        assert len(post_rows) == 4, len(post_rows)
        payload["post_state_rows"] = post_rows
        post_by_id = {row["flow_run_id"]: row for row in post_rows}
        deleted_ids = set(pre_by_id) - set(post_by_id)
        assert deleted_ids == {
            str(RUN_ELIGIBLE_NAMED_ID),
            str(RUN_ELIGIBLE_SECOND_ID),
        }, sorted(deleted_ids)
        payload["deleted_row_labels"] = [
            ROW_LABEL_ELIGIBLE_NAMED,
            ROW_LABEL_ELIGIBLE_SECOND,
        ]
        payload["preserved_row_labels"] = [
            ROW_LABEL_MANUAL,
            ROW_LABEL_PAST,
            ROW_LABEL_AWAITING_SLOT,
            ROW_LABEL_OTHER_DEPLOYMENT,
        ]
        # Every surviving row is byte-identical on the whole fixed
        # allow-listed field set: the manual future row, the past auto
        # row, the AwaitingConcurrencySlot control row, and the other
        # deployment's eligible row are all untouched by the handler's
        # cleanup.
        for row_id in sorted(set(post_by_id)):
            assert post_by_id[row_id] == pre_by_id[row_id], row_id
        payload["preserved_rows_identical"] = True
        flags_post = await _read_schedule_flags()
        payload["schedule_active_flags_after_handler"] = flags_post
        # The typed action committed on the EXACT named schedule only:
        # it now reads back inactive while the second schedule of the
        # same deployment and the other deployment's schedule keep
        # their active flags.
        assert flags_post[str(NAMED_SCHEDULE_ID)] is False, flags_post
        assert flags_post[str(SECOND_SCHEDULE_ID)] is True, flags_post
        assert (
            flags_post[str(OTHER_DEPLOYMENT_SCHEDULE_ID)] is True
        ), flags_post
        payload["named_schedule_active_committed_false"] = (
            flags_pre[str(NAMED_SCHEDULE_ID)] is True
            and flags_post[str(NAMED_SCHEDULE_ID)] is False
        )
        assert payload["named_schedule_active_committed_false"] is True

        await engine.dispose()
        engine_disposed = True

        # The constructor trap held for the whole handler window:
        # Prefect's server events client was never instantiated.
        payload["events_client_instantiations"] = len(
            events_client_instantiations
        )
        assert payload["events_client_instantiations"] == 0

        # No serving surface was even imported by this scenario
        # (fail-closed runtime companion of the parent's static guard).
        payload["forbidden_modules_present"] = sorted(
            name for name in shared.FORBIDDEN_MODULES if name in sys.modules
        )
        assert payload["forbidden_modules_present"] == []

        # No service-control module was even imported: unlike the
        # frozen 05E3/07A/07B children (which deliberately import the
        # pinned scheduler), this handler-only scenario must load no
        # ``prefect.server.services`` module of any kind. Boolean
        # only, fail-closed here and re-asserted by the parent: a
        # future pinned window whose handler import chain pulled in a
        # service module fails this scenario rather than bypassing
        # the check.
        payload["prefect_service_modules_absent"] = not any(
            name == "prefect.server.services"
            or name.startswith("prefect.server.services.")
            for name in sys.modules
        )
        assert payload["prefect_service_modules_absent"] is True
    finally:
        if not engine_disposed:
            await engine.dispose()
            engine_disposed = True
        payload["engine_disposed"] = engine_disposed


def _reap_after_kill(handle: subprocess.Popen) -> None:
    """Bounded kill-reap of one exact child handle; never unbounded."""

    try:
        handle.communicate(timeout=KILL_REAP_SECONDS)
    except subprocess.TimeoutExpired:
        pass  # the assertion below reports the unreaped handle
    assert handle.poll() is not None, (
        "child process was not reaped within "
        f"{KILL_REAP_SECONDS} s after kill (pid={handle.pid})"
    )


def _parse_result_line(stdout: str, mark: str) -> dict:
    for line in stdout.splitlines():
        if line.startswith(mark):
            return json.loads(line[len(mark):])
    raise AssertionError(f"missing {mark!r} result line in child output")


def _emit(mark: str, payload: dict, secret: str) -> None:
    text = json.dumps(payload, default=str, sort_keys=True)
    if secret and secret in text:
        print(mark + "SECRET-LEAK", flush=True)
        raise SystemExit(3)
    print(mark + text, flush=True)


def _run_07c_reader_phase(
    payload: dict, db_path: Path, reader_cwd: Path, secret: str
) -> None:
    """Start, read, and reap the single read-only reader child.

    The reader is spawned only after every DB/loop resource of the
    probe has closed; the probe (its exact parent) retains and reaps
    this one handle, and no other child process exists anywhere in the
    scenario. The reader opens the exact store through a read-only
    SQLite URI only and returns only the fixed allow-listed safe
    fields; the exact row observation taken before the read must equal
    the reader's rows on every shared field, the reader's schedule
    active flags must equal the probe's post-call observation, and the
    store counts must be identical before and after the read — proving
    no row was removed or changed by the read.
    """

    shared = _shared_05e3_helper()
    counts_before = shared.sqlite_read_only_counts(db_path)
    payload["counts_before_reader"] = counts_before
    rows_before = [
        {field: row[field] for field in API_BOUNDARY_READER_ROW_FIELDS}
        for row in payload["post_state_rows"]
    ]
    # The explicit allowlist boundary to the reader child: only the
    # structural names, with HOME/TMPDIR redirected to its own
    # temporary cwd — nothing else is inherited.
    environment = shared.minimal_child_environment(
        home=reader_cwd, tmpdir=reader_cwd
    )
    child = subprocess.Popen(
        [
            sys.executable,
            str(_SOURCE_PATH),
            "reader-07c",
            str(db_path),
            secret,
        ],
        cwd=str(reader_cwd),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Both streams are captured so the child can never block on a
        # full pipe; under the safe-output discipline they are never
        # surfaced — only parsed for the fixed result marks.
        stdout, _discarded_stderr = child.communicate(
            timeout=READER_DEADLINE_SECONDS
        )
    except subprocess.TimeoutExpired:
        child.kill()
        _reap_after_kill(child)
        raise
    payload["reader_returncode"] = child.returncode
    payload["reader_reaped"] = child.poll() is not None
    # Safe-output failure reporting: the exact return code and this
    # fixed text only — never the reader's raw stdout/stderr, a
    # traceback, an exception message, an environment value, a path,
    # or logs.
    assert child.returncode == 0, (
        "api-boundary reader child failed with returncode "
        f"{child.returncode}; the reader's own safe error record "
        "carries only its fixed stage label and exception class"
    )
    reader_meta = _parse_result_line(stdout, API_BOUNDARY_READER_META_MARK)
    reader_record = _parse_result_line(
        stdout, API_BOUNDARY_READER_RESULT_MARK
    )
    payload["reader_meta"] = reader_meta
    payload["reader_record"] = reader_record
    assert reader_meta["network_clean"] is True, reader_meta
    assert set(reader_record) == {
        "rows",
        "schedule_active_flags",
        "counts",
    }, reader_record
    assert set(reader_record["counts"]) == set(
        API_BOUNDARY_READER_COUNT_FIELDS
    ), reader_record
    for row in reader_record["rows"]:
        assert set(row) == set(API_BOUNDARY_READER_ROW_FIELDS), row
    assert reader_record["rows"] == rows_before, (
        reader_record["rows"],
        rows_before,
    )
    assert reader_record["schedule_active_flags"] == (
        payload["schedule_active_flags_after_handler"]
    ), reader_record["schedule_active_flags"]
    counts_after = shared.sqlite_read_only_counts(db_path)
    payload["counts_after_reader"] = counts_after
    assert counts_after == counts_before, (counts_before, counts_after)


def run_api_boundary_probe(state_root_argument: str, secret: str) -> int:
    """The one test-owned V3-07C api-boundary probe child (docstring)."""

    shared = _shared_05e3_helper()
    state_root = Path(state_root_argument).resolve()
    db_path = state_root / "prefect.db"
    guard = shared.FailClosedNetworkGuard()
    guard.install()
    payload = {
        "role": "api-boundary-probe",
        "platform": sys.platform,
        # Interpreter identity: the parent asserts this equals its own
        # ``sys.version``, so a loader-path mismatch that made this
        # child run a different CPython core than the parent (and then
        # die natively at the first Prefect import) cannot pass.
        "python": sys.version,
    }
    exit_code = 0
    # Fixed stage labels for the safe-output failure record: a failure
    # reports only its stage and the safe exception class — never a
    # traceback, exception message, environment value, path, business
    # payload, or child stream.
    stage = "boundary"
    try:
        shared._enter_probe_boundary(
            payload, state_root, db_path, safe_output=True
        )
        stage = "scenario"
        shared._run_probe_async_phase(payload, db_path, _api_boundary_async)
        stage = "reader"
        _run_07c_reader_phase(
            payload, db_path, state_root / "reader-cwd", secret
        )
        stage = "teardown-checks"
        stragglers = [
            thread.name
            for thread in threading.enumerate()
            if thread is not threading.main_thread() and not thread.daemon
        ]
        payload["non_daemon_stragglers"] = stragglers
        assert stragglers == [], stragglers
    except SystemExit:
        raise
    except BaseException as exception:
        payload["exit_code"] = 1
        payload["error"] = {
            "stage": stage,
            "exception_class": type(exception).__name__,
        }
        exit_code = 1
    payload["network_violations"] = list(guard.violations)
    _emit(API_BOUNDARY_PROBE_RESULT_MARK, payload, secret)
    return exit_code


def run_07c_reader(db_path_argument: str, secret: str) -> int:
    """The single bounded read-only V3-07C reader child (no Prefect)."""

    shared = _shared_05e3_helper()
    guard = shared.FailClosedNetworkGuard()
    guard.install()
    inherited_names = sorted(os.environ)
    shared.assert_no_credential_like_environment(dict(os.environ))
    for name in list(os.environ):
        if name not in shared.CHILD_ENV_ALLOWLIST_NAMES:
            del os.environ[name]
    redirected = {
        os.path.normcase(os.environ[name])
        for name in ("HOME", "TMPDIR")
        if name in os.environ
    }
    meta = {
        "role": "api-boundary-reader",
        "cwd_isolated": bool(redirected)
        and os.path.normcase(os.getcwd()) in redirected,
        "inherited_env_names": inherited_names,
        # Interpreter identity: the reader must run the same CPython
        # core as the probe that spawned it (a loader-path mismatch
        # would show up here as a different ``sys.version``).
        "python": sys.version,
    }
    record: dict | None = None
    exit_code = 0
    try:
        db_path = Path(db_path_argument).resolve()
        connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
        try:
            rows = connection.execute(
                "SELECT id, deployment_id, state_type, state_name,"
                " run_count, auto_scheduled, next_scheduled_start_time,"
                " created_by FROM flow_run"
            ).fetchall()
            schedule_flags = {
                str(schedule_id): bool(active)
                for schedule_id, active in connection.execute(
                    "SELECT id, active FROM deployment_schedule"
                ).fetchall()
            }
            counts = {
                table: int(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0]
                )
                for table in API_BOUNDARY_READER_COUNT_FIELDS
            }
        finally:
            connection.close()
        if len(rows) != 4:
            raise ValueError(
                f"expected exactly 4 surviving flow runs; found {len(rows)}"
            )
        if counts != {"flow_run": 4, "task_run": 0}:
            raise ValueError(f"unexpected store counts: {counts!r}")
        if len(schedule_flags) != 3:
            raise ValueError(
                f"expected exactly 3 schedules; found {len(schedule_flags)}"
            )
        parsed: list[dict] = []
        for (
            flow_run_id,
            deployment_id,
            state_type,
            state_name,
            run_count,
            auto_scheduled,
            next_scheduled_start,
            created_by_text,
        ) in rows:
            created_by_raw = (
                json.loads(created_by_text)
                if isinstance(created_by_text, str)
                else created_by_text
            )
            # Schedule attribution only: the fixed allow-listed origin
            # fields ``type`` and ``id`` — never the serializer's
            # ``display_value`` or any other field. A manual row's
            # null attribution is valid here.
            created_by_type = (
                None if created_by_raw is None else created_by_raw.get("type")
            )
            created_by_id = (
                None if created_by_raw is None else created_by_raw.get("id")
            )
            scheduled = datetime.fromisoformat(str(next_scheduled_start))
            if scheduled.utcoffset() is None:
                # The pinned store persists UTC timestamps; normalize
                # the stored UTC value without interpreting any other
                # zone.
                scheduled = scheduled.replace(tzinfo=UTC)
            else:
                scheduled = scheduled.astimezone(UTC)
            parsed.append(
                {
                    "flow_run_id": str(flow_run_id),
                    "deployment_id": str(deployment_id),
                    "schedule_id": (
                        None if created_by_id is None else str(created_by_id)
                    ),
                    "created_by_type": created_by_type,
                    "state_type": str(state_type),
                    "state_name": (
                        None if state_name is None else str(state_name)
                    ),
                    "run_count": int(run_count),
                    "auto_scheduled": bool(auto_scheduled),
                    "next_scheduled_start_time_utc": scheduled.isoformat(),
                }
            )
        record = {
            "rows": sorted(
                parsed,
                key=lambda row: (
                    row["next_scheduled_start_time_utc"],
                    row["flow_run_id"],
                ),
            ),
            "schedule_active_flags": dict(sorted(schedule_flags.items())),
            "counts": dict(sorted(counts.items())),
        }
    except SystemExit:
        raise
    except BaseException as exception:
        # Safe-output failure record: a fixed stage label and the safe
        # exception class only — never a traceback, exception message,
        # environment value, path, or business payload.
        meta["error"] = {
            "stage": "api-boundary-reader-read",
            "exception_class": type(exception).__name__,
        }
        exit_code = 1
    meta["network_clean"] = not guard.violations
    _emit(API_BOUNDARY_READER_META_MARK, meta, secret)
    if record is not None:
        _emit(API_BOUNDARY_READER_RESULT_MARK, record, secret)
    return exit_code


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[1] == "api-boundary":
        return run_api_boundary_probe(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "reader-07c":
        return run_07c_reader(argv[2], argv[3])
    print(
        "usage: v3_07c_sidecar_schedule_api_boundary_probe.py"
        " api-boundary|reader-07c <argument> <secret>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
