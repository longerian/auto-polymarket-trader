"""Isolated V3-05E3 child programs and their V3-07A/V3-07B variants.

Test-only harness of the active 2026-11-01 Linux-only amendment of
``docs/architecture/2026-10-28-v3-05e3-prefect-background-scheduler-adr.md``
(the ``rollback`` and ``reader-rollback`` modes additionally implement the
V3-07A slice of
``docs/architecture/2026-12-03-v3-07a-sidecar-schedule-rollback-fixture-adr.md``,
and the ``stop-resume`` and ``reader-stop-resume`` modes the V3-07B slice
of
``docs/architecture/2026-12-03-v3-07b-sidecar-schedule-stop-resume-fixture-adr.md``).
Executed exclusively by ``tests/test_v3_05e3_prefect_scheduler.py`` as
short-lived subprocesses; never imported by the parent test process
except from its exact source path for pure pin checks, and this
module's top level imports nothing beyond the standard library and
performs no side effect. The module never imports the ``trader``
package (whose initializer parses the repo-root ``.env.local``).

``probe <state_root> <secret>`` — the one isolated test-owned
scheduler-probe child. It installs its own fail-closed network guard
(no connect, bind, listen, or name-resolution attempt of any kind; the
OS-internal event-loop ``socketpair()`` needs no allowlisting because
the native Linux ``socket.socketpair()`` never passes through those
surfaces, and CPython's internal socketpair implementation is never
profiled, patched, or identity-matched), keeps only an explicit minimal
allowlisted environment (``PATH``/``LANG``/``LC_ALL`` plus the
interpreter's own dynamic-loader path ``LD_LIBRARY_PATH`` when present,
bytecode writing off, ``HOME``/``TMPDIR`` redirected to its temporary
root or cwd — every other inherited name, credentials included, is
refused and cleared before the first Prefect import, and no
environment value is ever rendered; the loader path is structural, not
state: dropping it makes this child load a different CPython shared
core than the parent that spawned it, which dies with a native
``SIGSEGV`` before any Python evidence can exist — the recorded
``sys.version`` equality between each child and its parent is the
guard), pins only the required settings
(temporary home and profiles path, explicit temporary SQLite store,
analytics and UI off, and the seven scheduler controls including
``PT0S``/``PT5M`` and the 3600 s loop interval), enters an empty
isolated cwd, and only then imports Prefect. It creates exactly one
synthetic
flow/deployment/schedule fixture through direct SQLAlchemy ORM rows
(no model layer, no events client, no API), records Prefect's passive
import-time ``_PERPETUAL_SERVICES`` metadata, runs Prefect's own
``schedule_deployments`` exactly once as the only Docket-registered
task of exactly one retained ``Worker(concurrency=1,
schedule_automatic_tasks=False)`` bounded by one retained
``run_at_most({key: 1})`` task on ``Docket(url="memory://")``, reads
back the single persisted future ``SCHEDULED`` flow run, closes every
worker/task/Docket/DB/loop resource, and only then starts, reads, and
reaps its single fresh read-only reader child before emitting one JSON
evidence line. The materialized row is operational Prefect state only:
no DomainJob, candidate, checkpoint, approval, trade, execution
result, or semantic outcome is created, implied, or claimed, and no
cadence, recovery, or readiness fact is asserted anywhere here.

``reader <db_path> <secret>`` — the single bounded read-only reader
child. Pure standard library: it never imports Prefect, opens the
store through a read-only SQLite URI only, performs zero socket
operations of any kind, and returns exactly the four approved fields.

``rollback <state_root> <secret>`` — the separate V3-07A rollback-probe
child. It applies the exact 05E3 boundary protocol above (the same
scrubbed allowlisted environment, pin set, fail-closed network guard,
isolated cwd, deferred Prefect imports, direct-ORM fixture creation,
events-client trap, and retained teardown proofs) under a
rollback-specific safe-output mode: the boundary recorder emits only
allowlisted environment NAMES and booleans (the exact pin contract
held, the API URL unset, the DB URL the expected temp SQLite URL, the
cwd isolated) plus the interpreter version — never an environment
value or filesystem path — and any failure records only a fixed stage
label and the safe exception class, never a traceback, exception
message, raw child stream, or logs. It then answers one bounded
question: after the pinned model-layer
``update_deployment_schedule`` flips ``active`` on two same-shape UTC
cron schedules of one unpaused synthetic deployment (target
deactivated, equivalent control activated) inside one explicit
bounded transaction, does a second bounded scheduler cycle stop
emitting target-attributed rows? The submitted update-value fields
are the exact pinned dump of the typed action — ``active`` plus the
action's non-None empty ``parameters`` default — and the stored
``parameters`` value must stay value-identical (empty) across the
transition, recorded as a boolean only. The raw pinned
``schedule_deployments`` runs exactly twice — each cycle the only
Docket-registered task of exactly one retained
``Worker(concurrency=1, schedule_automatic_tasks=False)`` bounded by
one retained ``run_at_most({key: 1})`` task on
``Docket(url="memory://")``. The first cycle must materialize exactly
one ``SCHEDULED`` flow run attributed to the target schedule; after
the model transition the second cycle must materialize exactly one
further ``SCHEDULED`` row attributed only to the now-active control
schedule while the target's already-existing row stays present and
unchanged: exactly two ``flow_run`` rows, one per exact schedule ID,
zero ``task_run`` rows, exactly two genuine scheduler function
entries. The pinned API handler and its future-run deletion are never
invoked; no run is ever deleted, no flow is started, no task is
dispatched or executed, no terminal success is fabricated, and the
rows are operational Prefect state only.

``reader-rollback <db_path> <secret>`` — the single bounded read-only
reader child of the rollback scenario: pure standard library,
read-only SQLite URI, zero socket operations, and exactly the fixed
allow-listed safe fields (row identifiers, schedule attribution,
state type, the UTC timestamp, and the two store counts). Its
metadata carries only the role name, the cwd-isolation boolean
(checked internally against this reader's own redirected
HOME/TMPDIR — the path itself is never emitted), the allowlisted
environment NAMES, a boolean clean-network flag, and the interpreter
version; a failure records only a fixed stage label and the safe
exception class.

``stop-resume <state_root> <secret>`` — the separate V3-07B
stop-and-resume probe child. It applies the exact 05E3 boundary
protocol (the same scrubbed allowlisted environment, pin set,
fail-closed network guard, isolated cwd, deferred Prefect imports,
direct-ORM fixture creation, events-client trap, and retained
teardown proofs) under the same rollback-style safe-output mode:
only allowlisted environment NAMES and booleans, the interpreter
version, fixed stage labels, and safe exception classes ever reach an
output surface. It then answers one bounded paired question against
one synthetic unpaused deployment carrying ONE fixed UTC cron
schedule and no other schedule of any kind: the pinned model-layer
``update_deployment_schedule`` first flips that exact schedule ID
from active to inactive with a typed
``DeploymentScheduleUpdate(active=False)`` inside one explicit
bounded transaction (read back ``False``); one bounded scheduler
cycle — the raw pinned ``schedule_deployments`` as the only
Docket-registered task of exactly one retained ``Worker(concurrency=1,
schedule_automatic_tasks=False)`` bounded by one retained
``run_at_most({key: 1})`` task — genuinely enters the function once
and materializes no flow-run row at all (no new row, no row
attributed to this schedule, zero task-run rows). A separate
explicit bounded transaction then reactivates the SAME schedule ID
with a typed ``DeploymentScheduleUpdate(active=True)`` (read back
``True``), and the identical bounded cycle under the same settings
and the same eligible schedule shape materializes exactly one fresh
future ``SCHEDULED`` flow run attributed to that same schedule ID
(``created_by`` type ``SCHEDULE``, ``auto_scheduled`` true). The
paired stage counts and snapshots exclude deduplication (nothing
existed to deduplicate against), exhausted scheduler quota, and an
absent eligible time window as explanations for the inactive-stage
zero. The submitted update-value fields are the exact pinned dump of
each typed action — ``active`` plus the action's non-None empty
``parameters`` default — and the stored ``parameters`` value must
stay value-identical (empty) across each transition, recorded as a
boolean only. The pinned API handler and its future-run deletion are
never invoked; no run is ever deleted, no flow is started, no task is
dispatched or executed, and the rows are operational Prefect state
only.

``reader-stop-resume <db_path> <secret>`` — the single bounded
read-only reader child of the stop-and-resume scenario: pure standard
library, read-only SQLite URI, zero socket operations, and exactly
the fixed allow-listed safe fields (the row identifiers, schedule
attribution, state type, the UTC timestamp, and the two store
counts) for its exactly one expected row; its metadata carries only
the role name, the cwd-isolation boolean, the allowlisted
environment NAMES, a boolean clean-network flag, and the interpreter
version; a failure records only a fixed stage label and the safe
exception class.
"""

import asyncio
import contextlib
import importlib
import inspect
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

PROBE_RESULT_MARK = "V3-05E3-PROBE "
READER_RESULT_MARK = "V3-05E3-READER "
READER_META_MARK = "V3-05E3-READER-META "
#: The V3-07A rollback-scenario result marks, with the same one-line
#: emitted-evidence discipline as the 05E3 marks above.
ROLLBACK_PROBE_RESULT_MARK = "V3-07A-ROLLBACK-PROBE "
ROLLBACK_READER_RESULT_MARK = "V3-07A-ROLLBACK-READER "
ROLLBACK_READER_META_MARK = "V3-07A-ROLLBACK-READER-META "
#: The V3-07B stop-and-resume scenario result marks, with the same
#: one-line emitted-evidence discipline as the marks above.
STOP_RESUME_PROBE_RESULT_MARK = "V3-07B-STOP-RESUME-PROBE "
STOP_RESUME_READER_RESULT_MARK = "V3-07B-STOP-RESUME-READER "
STOP_RESUME_READER_META_MARK = "V3-07B-STOP-RESUME-READER-META "

#: This module's own resolved source path, captured before any chdir:
#: both child modes re-execute it directly and never import a package.
_SOURCE_PATH = Path(__file__).resolve()

#: The frozen synthetic fixture identity (metadata rows only — no flow
#: body, entrypoint, parameters, storage, infrastructure, or port).
FIXTURE_FLOW_NAME = "synthetic-scheduler-probe-flow-05e3"
FIXTURE_DEPLOYMENT_NAME = "synthetic-scheduler-probe-deployment-05e3"
#: The pinned 3.8.8 ``DeploymentSchedule`` ORM model carries no
#: ``name`` constructor field: its columns are ``deployment_id``,
#: ``schedule``, ``active``, ``max_scheduled_runs``, ``parameters``,
#: and the optional ``slug`` (verified installed source). The slug
#: only labels the fixture row; scheduler attribution uses the
#: schedule ID, never the slug.
FIXTURE_SCHEDULE_SLUG = "fixture-schedule-05e3"
#: One pinned UTC cron firing once per minute — UTC-explicit, no host
#: timezone — the amendment's single active schedule.
FIXTURE_CRON = "* * * * *"
FIXTURE_TIMEZONE = "UTC"
FIXTURE_DAY_OR = True

#: The frozen synthetic rollback-fixture schedule slugs. The target
#: schedule is the initially active one whose attribution must stop
#: after the transition; the control schedule is the equivalent
#: initially inactive one the pinned model update activates. Both
#: carry the exact same UTC cron shape as ``FIXTURE_CRON`` above, and
#: scheduler attribution uses the exact schedule IDs, never the slugs.
ROLLBACK_TARGET_SCHEDULE_SLUG = "fixture-rollback-target-schedule-v3-07a"
ROLLBACK_CONTROL_SCHEDULE_SLUG = "fixture-rollback-control-schedule-v3-07a"

#: The frozen synthetic stop-and-resume fixture schedule slug. The
#: V3-07B scenario has exactly ONE schedule — no control schedule of
#: any kind — and scheduler attribution uses its exact schedule ID,
#: never the slug.
STOP_RESUME_SCHEDULE_SLUG = "fixture-stop-resume-schedule-v3-07b"

#: The exact sorted passive import-time ``_PERPETUAL_SERVICES`` name
#: set of pinned Prefect 3.8.8 (fourteen service functions populated
#: by nine imported service modules). Recorded as import-time metadata
#: only — never executed and never Docket-registered.
EXPECTED_PERPETUAL_SERVICES: tuple[str, ...] = (
    "ensure_cancelling_timeout_checks",
    "monitor_cancelled_flow_runs",
    "monitor_expired_leases",
    "monitor_expired_pauses",
    "monitor_late_runs",
    "monitor_subflow_runs",
    "monitor_worker_health",
    "reconcile_cleanup_delivery",
    "schedule_deployments",
    "schedule_event_vacuum_tasks",
    "schedule_orphan_vacuum_tasks",
    "schedule_recent_deployments",
    "schedule_vacuum_tasks",
    "send_telemetry_heartbeat",
)
EXPECTED_PERPETUAL_SERVICE_COUNT = 14

#: The default tasks ``Docket.__init__`` seeds into its registry at
#: pinned pydocket 0.27.1: recorded, then cleared, so only
#: ``schedule_deployments`` can ever be registered.
DOCKET_BUILTIN_TASKS: tuple[str, ...] = ("fail", "sleep", "trace")

#: The single-registered-function name of the probe.
SCHEDULER_TASK_NAME = "schedule_deployments"

#: The five tables the bounded store observations count.
OBSERVED_TABLES: tuple[str, ...] = (
    "flow",
    "deployment",
    "deployment_schedule",
    "flow_run",
    "task_run",
)

#: The exact store shape the probe asserts at each observation point.
EXPECTED_COUNTS_FIXTURE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_AFTER_SCHEDULER = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 1,
    "task_run": 0,
}

#: The exact store shape the V3-07A rollback scenario asserts at each
#: of its four observation points: the two-schedule fixture, after the
#: first bounded scheduler cycle, after the pinned model update (which
#: may not change any row count), and after the second bounded cycle.
EXPECTED_COUNTS_ROLLBACK_FIXTURE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 2,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_ROLLBACK_AFTER_FIRST_CYCLE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 2,
    "flow_run": 1,
    "task_run": 0,
}
EXPECTED_COUNTS_ROLLBACK_AFTER_MODEL_UPDATE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 2,
    "flow_run": 1,
    "task_run": 0,
}
EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 2,
    "flow_run": 2,
    "task_run": 0,
}

#: The exact store shape the V3-07B stop-and-resume scenario asserts at
#: each of its five observation points: the one-schedule fixture, after
#: the pinned deactivation (which may not change any row count), after
#: the inactive-stage bounded cycle (the zero — still no flow-run row
#: of any kind), after the separate pinned reactivation (again no row
#: count change), and after the resumed bounded cycle (exactly one
#: flow-run row, still exactly one schedule).
EXPECTED_COUNTS_STOP_RESUME_FIXTURE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_STOP_RESUME_AFTER_DEACTIVATION = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_STOP_RESUME_AFTER_INACTIVE_CYCLE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_STOP_RESUME_AFTER_REACTIVATION = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 0,
    "task_run": 0,
}
EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE = {
    "flow": 1,
    "deployment": 1,
    "deployment_schedule": 1,
    "flow_run": 1,
    "task_run": 0,
}

#: The fixed allow-listed fields of one rollback reader row:
#: identifiers, schedule attribution, state type, and the UTC
#: timestamp only — never paths, environment values, parameters,
#: task inputs or results, state payloads, or logs.
ROLLBACK_READER_ROW_FIELDS: tuple[str, ...] = (
    "flow_run_id",
    "deployment_id",
    "schedule_id",
    "state_type",
    "scheduled_time_utc",
)
#: The fixed allow-listed store counts the rollback reader may report.
ROLLBACK_READER_COUNT_FIELDS: tuple[str, ...] = ("flow_run", "task_run")

#: The actual update-value fields the pinned model-layer
#: ``update_deployment_schedule`` submits for a typed
#: ``DeploymentScheduleUpdate(active=...)`` at Prefect 3.8.8: the
#: action's ``model_dump(exclude_none=True, exclude={"replaces"})`` is
#: exactly ``{"active": ..., "parameters": {}}`` in field-definition
#: order (``schedule``/``max_scheduled_runs``/``slug`` are None-optional
#: and dropped, ``replaces`` is excluded outright), so the empty
#: ``parameters`` default rides along beside ``active``.
ROLLBACK_MODEL_UPDATE_FIELDS: tuple[str, ...] = ("active", "parameters")

#: The seven scheduler-control environment pins (loop interval plus
#: the six superseded-item-7 controls), applied in the scrubbed
#: environment BEFORE the first import of
#: ``prefect.server.services.scheduler``: the two timedeltas use the
#: exact verified ISO-8601 strings ``PT0S``/``PT5M`` (the pinned
#: Pydantic timedelta parser rejects ``0``/``300``, numeric strings,
#: and the human phrases ``0 seconds``/``5 minutes``), and the 3600 s
#: loop interval lies 60x beyond the observation deadline so no
#: automatic recurrence interval falls inside the probe.
SCHEDULER_CONTROL_ENV_PINS: dict[str, str] = {
    "PREFECT_SERVER_SERVICES_SCHEDULER_LOOP_SECONDS": "3600",
    "PREFECT_SERVER_SERVICES_SCHEDULER_MIN_RUNS": "1",
    "PREFECT_SERVER_SERVICES_SCHEDULER_MAX_RUNS": "1",
    "PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME": "PT0S",
    "PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME": "PT5M",
    "PREFECT_SERVER_SERVICES_SCHEDULER_DEPLOYMENT_BATCH_SIZE": "1",
    "PREFECT_SERVER_SERVICES_SCHEDULER_INSERT_BATCH_SIZE": "1",
}

#: The six resolved scheduler controls plus the loop interval, exactly
#: as ``get_current_settings().server.services.scheduler`` must resolve
#: them at both the start and the single scheduler invocation.
EXPECTED_SCHEDULER_SETTINGS: dict[str, int | float] = {
    "min_runs": 1,
    "max_runs": 1,
    "min_scheduled_time_seconds": 0.0,
    "max_scheduled_time_seconds": 300.0,
    "deployment_batch_size": 1,
    "insert_batch_size": 1,
    "loop_seconds": 3600,
}

#: The fixed monotonic observation deadline bounding the single
#: retained ``run_at_most`` worker task (the probe never waits for the
#: scheduled fire time itself).
OBSERVATION_DEADLINE_SECONDS = 60.0
#: The bounded post-close window in which any successor scheduler
#: execution would be observed (a runnable/queued successor cannot
#: survive: the strike, ``schedule_automatic_tasks=False``, and the
#: 3600 s loop interval each independently suppress it).
SUCCESSOR_WINDOW_SECONDS = 2.0
#: The bounded exit wait for the single read-only reader child.
READER_DEADLINE_SECONDS = 30.0
#: The bounded second-chance reap window after killing an exact child
#: handle on a timeout path — cleanup waits are never unbounded.
KILL_REAP_SECONDS = 10.0
#: The scheduler's internal ``now("UTC")`` lands inside the 60 s
#: observation deadline, and the once-per-minute UTC cron then fires
#: within a further 60 s: the materialized ``scheduled_time`` must lie
#: strictly after the pre-start snapshot and no later than this bound.
SCHEDULED_TIME_WINDOW_SECONDS = 120.0

#: Serving/broad-worker surfaces that must never even be imported by
#: the probe path (passive import-time evidence, fail-closed).
FORBIDDEN_MODULES: tuple[str, ...] = (
    "prefect.server.api.server",
    "prefect.server.api.background_workers",
)

#: Socket methods refused outright (``listen`` raises no audit event,
#: so the direct method refusal is the only closed guard for it).
_REFUSED_SOCKET_METHODS: tuple[str, ...] = (
    "connect",
    "connect_ex",
    "bind",
    "listen",
)

#: The explicit minimal environment allowlist shared by every process
#: boundary of the scenario (parent to probe child, probe child to
#: reader child, and the probe child's own environment before the
#: first Prefect import): the interpreter's structural names only.
#: Nothing ambient is inherited beyond these — every other inherited
#: name (API keys, cloud URLs, credentials, tokens, hosts, ports,
#: telemetry) is cleared before it can reach Prefect, and the
#: credential-like-entry assertion below proves it without ever
#: recording any environment VALUE.
#:
#: ``LD_LIBRARY_PATH`` is structural in exactly the ``PATH`` sense: it
#: is the dynamic loader's search path for the interpreter's own
#: ``libpython`` shared core, so it selects *which CPython core* the
#: child executes rather than carrying any Prefect state or
#: credential. It is passed through only when present, so a
#: self-contained interpreter (one whose core resolves without a
#: loader path) keeps the child environment unchanged. Dropping it is
#: not neutral on this repository's Linux CI runner: that runner's
#: tool-cache CPython 3.12.14 binary carries a ``RUNPATH`` naming its
#: build host's ``/opt/hostedtoolcache`` library directory (absent on
#: the runner), so ``actions/setup-python`` exports the tool cache's
#: real ``lib`` directory through this exact variable and the parent
#: process loads its true 3.12.14 core only through it. A child whose
#: scrubbed environment drops the variable falls back to the
#: distribution's 3.12.3 core in the loader cache and executes it
#: beside the tool cache's 3.12.14 stdlib and extension modules — a
#: natively inconsistent interpreter that died with ``SIGSEGV``
#: (returncode -11, empty stdout and stderr, sub-second) inside the
#: first deferred Prefect import — before any Python exception,
#: traceback, or result line could exist. The recorded
#: ``sys.version`` equality between each child and its parent is the
#: fail-closed guard for exactly that mismatch.
CHILD_ENV_ALLOWLIST_NAMES: tuple[str, ...] = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LD_LIBRARY_PATH",
    "PYTHONDONTWRITEBYTECODE",
    "HOME",
    "TMPDIR",
)
_PASSTHROUGH_ENV_NAMES: tuple[str, ...] = (
    "PATH",
    "LANG",
    "LC_ALL",
    "LD_LIBRARY_PATH",
)

#: Credential-like name/value tokens. Matching entries are reported by
#: NAME only — no environment value is ever rendered, recorded, or
#: printed anywhere in this harness.
_CREDENTIAL_LIKE_TOKENS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "passwd",
    "credential",
    "private_key",
    "wallet",
    "token",
)
#: ``PATH`` is allowlisted as structural; its value is an arbitrary
#: host path, so it is exempt from VALUE scanning (its NAME is still
#: scanned, like every name). ``LD_LIBRARY_PATH`` is exempt for the
#: same reason: it is a colon-separated list of arbitrary host library
#: directories, structurally incapable of carrying a credential and
#: identical to the path the spawning parent itself already runs under.
_VALUE_SCAN_EXEMPT_NAMES = frozenset({"PATH", "LD_LIBRARY_PATH"})

#: The bounded window for cancelling and reaping anything still left
#: on the retained event loop before it is closed.
_CANCEL_CLEANUP_SECONDS = 10.0


def minimal_child_environment(
    *,
    home: Path,
    tmpdir: Path,
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Pure: the explicit minimal child environment of one boundary.

    Carries only the allowlisted structural names — ``PATH``/``LANG``/
    ``LC_ALL`` and the interpreter's own dynamic-loader path
    ``LD_LIBRARY_PATH`` when present in ``source`` (the caller's
    environment), bytecode writing off, and ``HOME``/``TMPDIR``
    redirected to the child's own temporary root or cwd — and asserts
    first that the result carries no credential-like name or value
    (names only in any failure text; values are never rendered). The
    loader path is kept so the child resolves the same CPython shared
    core as the parent that spawns it; a child without it can load a
    different core than its stdlib and extensions and crash natively
    before emitting any evidence.
    """

    ambient = os.environ if source is None else source
    environment: dict[str, str] = {"PYTHONDONTWRITEBYTECODE": "1"}
    for name in _PASSTHROUGH_ENV_NAMES:
        value = ambient.get(name)
        if value is not None:
            environment[name] = value
    environment["HOME"] = str(home)
    environment["TMPDIR"] = str(tmpdir)
    assert_no_credential_like_environment(environment)
    return environment


def assert_no_credential_like_environment(
    environment: Mapping[str, str],
) -> None:
    """Fail closed on any credential-like name or value; never print.

    The failure names only the offending variable NAMES — environment
    values are never rendered, recorded, or printed.
    """

    offending: list[str] = []
    for name in sorted(environment):
        if any(
            token in name.lower() for token in _CREDENTIAL_LIKE_TOKENS
        ):
            offending.append(name)
            continue
        if name in _VALUE_SCAN_EXEMPT_NAMES:
            continue
        value = str(environment[name]).lower()
        if any(token in value for token in _CREDENTIAL_LIKE_TOKENS):
            offending.append(name)
    if offending:
        raise RuntimeError(
            "credential-like environment entries present (names only; "
            "values are never recorded): " + ", ".join(offending)
        )


def _sanitize_host(value: object) -> str:
    """Redact one destination host to a bounded, value-free string."""

    text = "None" if value is None else str(value)
    text = "".join(
        character if (character.isalnum() or character in ".:-_") else "?"
        for character in text
    )
    return text[:64]


def _sanitize_destination(value: object) -> str:
    """Redact one socket address to host/port only — never data."""

    if isinstance(value, tuple):
        host = value[0] if value else None
        port = value[1] if len(value) > 1 else None
        port_text = str(port) if isinstance(port, int) else "non-int"
        return f"host={_sanitize_host(host)} port={port_text}"
    return f"address={_sanitize_host(value)}"


def _audit_destination(event: str, args: tuple) -> str:
    """Event-name + sanitized-destination-only description of an audit.

    ``socket.sendto``/``socket.sendmsg`` and every other payload-bearing
    event carry data, so they are reported as ``redacted`` with the
    event name alone — no payload, argument, or object repr is ever
    rendered.
    """

    if event in ("socket.bind", "socket.connect") and len(args) > 1:
        return _sanitize_destination(args[1])
    if event in (
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
    ):
        return "host=" + _sanitize_host(args[0] if args else None)
    if event in ("socket.getservbyname", "socket.getservbyport"):
        return "service=" + _sanitize_host(args[0] if args else None)
    return "redacted"

#: Audit events refused outright: every connect/bind and every
#: name-resolution attempt fails closed. Socket creation itself is not
#: refused — the event loop's OS-internal ``socketpair()`` is allowed
#: by the amendment without any CPython callsite, identity, or
#: profiler assertion.
_REFUSED_AUDIT_EVENTS: frozenset[str] = frozenset(
    {
        "socket.bind",
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
        "socket.getservbyname",
        "socket.getservbyport",
        "socket.sendto",
        "socket.sendmsg",
    }
)


def probe_env_pins(state_root: Path, db_path: Path) -> dict[str, str]:
    """Pure: the exact required Prefect pin set of the probe child.

    Exactly twelve pinned names — the temporary home and profiles
    path, the explicit temporary SQLite store, analytics and UI off,
    and the seven scheduler controls — nothing more: every other
    ``PREFECT_*`` override (API/database/cloud URLs, hosts, ports,
    keys, telemetry) stays scrubbed, so nothing can route state
    outside the temporary root or contact any endpoint.
    """

    return {
        "PREFECT_HOME": str(state_root),
        "PREFECT_PROFILES_PATH": str(state_root / "profiles.toml"),
        "PREFECT_API_DATABASE_CONNECTION_URL": (
            "sqlite+aiosqlite:///" + str(db_path)
        ),
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "PREFECT_UI_ENABLED": "false",
        **SCHEDULER_CONTROL_ENV_PINS,
    }


class FailClosedNetworkGuard:
    """Child-owned guard: no connection, listener, or resolution.

    The guard refuses every Python-level connect/connect_ex/bind/
    listen and every refused audit event, so any application or
    Prefect external network connection and any network listener —
    loopback included — fails closed with its exact destination
    recorded. The OS-internal event-loop ``socketpair()`` stays
    allowed by construction: on Linux the native
    ``socket.socketpair()`` never calls the refused methods and raises
    none of the refused audit events, so no allowlist, patch of
    CPython internals, profiler, or identity matching exists here.
    """

    def __init__(self) -> None:
        self.violations: list[str] = []

    def install(self) -> None:
        sys.addaudithook(self._audit)
        for name in _REFUSED_SOCKET_METHODS:
            setattr(socket.socket, name, self._refusing_method(name))

    def _record_and_raise(self, description: str) -> None:
        self.violations.append(description)
        print(
            "V3-05E3-NETWORK-GUARD " + description,
            file=sys.stderr,
            flush=True,
        )
        raise RuntimeError(
            "network operation prohibited by V3-05E3 guard: "
            + description
        )

    def _refusing_method(self, name: str):
        def _refuse(sock, address=None, *args, **kwargs):
            destination = (
                _sanitize_destination(address)
                if name in ("connect", "connect_ex", "bind")
                else "redacted"
            )
            self._record_and_raise(
                f"socket.{name} destination={destination}"
            )

        return _refuse

    def _audit(self, event: str, args: tuple) -> None:
        if event in _REFUSED_AUDIT_EVENTS:
            self._record_and_raise(
                f"audit {event} "
                f"destination={_audit_destination(event, args)}"
            )


def sqlite_read_only_counts(db_path: Path) -> dict[str, int]:
    """Read-only SQLite row counts of the observed tables.

    Opens the exact store through a read-only SQLite URI only
    (``file:///...?mode=ro``: no journal write, no lock escalation, no
    way to mutate the store); the repository tree and any production
    ``data/`` tree are never considered, listed, or opened.
    """

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        return {
            table: int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            )
            for table in OBSERVED_TABLES
        }
    finally:
        connection.close()


def _normalize_utc_datetime(value: object) -> datetime:
    """Normalize one persisted timestamp to a plain aware UTC datetime.

    Mirrors the frozen V3-05E2 reader rule: a missing or timezone-naive
    value fails closed instead of being interpreted, and the pinned
    schema's pendulum datetime is normalized to a plain stdlib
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


def _scheduler_settings(settings: object) -> dict[str, int | float]:
    """Resolved six scheduler controls plus the loop interval."""

    scheduler = settings.server.services.scheduler
    return {
        "min_runs": int(scheduler.min_runs),
        "max_runs": int(scheduler.max_runs),
        "min_scheduled_time_seconds": float(
            scheduler.min_scheduled_time.total_seconds()
        ),
        "max_scheduled_time_seconds": float(
            scheduler.max_scheduled_time.total_seconds()
        ),
        "deployment_batch_size": int(scheduler.deployment_batch_size),
        "insert_batch_size": int(scheduler.insert_batch_size),
        "loop_seconds": int(scheduler.loop_seconds),
    }


def _perpetual_services_registry(perpetual_services_module: object):
    registry = getattr(perpetual_services_module, "_PERPETUAL_SERVICES", None)
    if registry is None:
        raise AttributeError(
            "the pinned Prefect 3.8.8 passive perpetual-services registry "
            "is absent from "
            f"{getattr(perpetual_services_module, '__name__', 'module')!r}: "
            + repr(
                sorted(
                    name
                    for name in vars(perpetual_services_module)
                    if name.isupper()
                )
            )
        )
    if not isinstance(registry, (list, tuple, set, frozenset)):
        raise TypeError(
            "unexpected perpetual-services registry type: "
            + type(registry).__name__
        )
    return registry


def _perpetual_service_names(registry) -> list[str]:
    names: list[str] = []
    for entry in registry:
        function = getattr(entry, "function", None)
        name = getattr(function, "__name__", None)
        if name is None:
            name = getattr(entry, "name", None)
        if name is None:
            name = getattr(entry, "__name__", None)
        if not isinstance(name, str) or not name:
            raise TypeError(f"unrecognized perpetual-service entry: {entry!r}")
        names.append(name)
    return names


def _prohibited(description: str):
    """Dependency-injected refusal for a prohibited entry point."""

    def _refuse(*args, **kwargs):
        raise RuntimeError(
            "prohibited V3-05E3 entry point invoked: " + description
        )

    return _refuse


async def _maybe_await(value: object) -> object:
    """Normalize sync/async library call shapes without masking either."""

    if inspect.isawaitable(value):
        return await value
    return value


async def _run_worker_once(worker: object, key: object, payload: dict) -> None:
    """Run the one queued scheduler key to its ``run_at_most`` strike.

    Accepts the pinned pydocket's async-context-manager form and, as a
    compatibility fallback, a coroutine form; the used form is
    recorded as evidence. The context exits only when the key has
    executed once and been struck, which is the source-supported
    at-most-one bound blocking successor recurrence.
    """

    context = worker.run_at_most({key: 1})
    if hasattr(context, "__aenter__"):
        payload["run_at_most_form"] = "async-context-manager"
        async with context:
            pass
        payload["run_at_most_exited"] = True
        return
    payload["run_at_most_form"] = "coroutine"
    await context
    payload["run_at_most_exited"] = True


def _queued_execution_key(queued: object) -> object:
    """Preserve the exact key of one queued execution.

    pydocket 0.27.1's ``Docket.add(...)`` returns a scheduler callable;
    awaiting its result enqueues the execution, whose exact key must be
    preserved verbatim (never stringified before use) for the
    ``run_at_most({key: 1})`` bound.
    """

    key = getattr(queued, "key", None)
    if key is not None:
        return key
    if isinstance(queued, str):
        return queued
    raise TypeError(
        "unrecognized queued-execution result: "
        + type(queued).__name__
    )


def _queued_execution_disposition(queued: object) -> str:
    """The queued execution's disposition, e.g. ``SCHEDULED``."""

    disposition = getattr(queued, "disposition", None)
    if disposition is None:
        disposition = getattr(queued, "execution_disposition", None)
    if disposition is None:
        raise TypeError(
            "queued execution carries no execution disposition: "
            + type(queued).__name__
        )
    return str(getattr(disposition, "name", disposition) or "")


class _SchedulerCycleHarness:
    """The shared multi-cycle observation seam of the raw scheduler.

    The exact 05E3 invocation-observation machinery, hoisted for reuse
    by the multi-cycle V3-07 scenarios (rollback and stop-and-resume):
    the RAW pinned function is the only thing registered, queued, and
    executed in any cycle — no wrapper of any kind. Its genuine
    invocations are counted and its resolved settings captured at entry
    by a code-object-scoped PEP 669 ``sys.monitoring`` observer,
    installed just for each worker window: LOCAL ``PY_START`` events on
    exactly this function's code object fire once per genuine
    invocation, and LOCAL ``PY_RESUME`` events distinguish the
    coroutine's await-resumes from distinct entries — the fifth focused
    run proved the point: ``sys.setprofile`` 'call' fires on every
    resume (42 events for one invocation), and 3.12+ frame objects are
    even reused across distinct invocations, so neither event counting
    nor frame identity is a valid discriminator. No socket, event-loop,
    or other CPython internals are inspected. All windows share one
    accumulator so the whole scenario's genuine entries are provable.
    """

    def __init__(self, scheduler_function: object) -> None:
        from sys import monitoring as sys_monitoring

        self._monitoring = sys_monitoring
        self.scheduler_code = scheduler_function.__code__
        self.profile_thread_id = threading.get_ident()
        self.scheduler_starts: list[dict] = []
        self.scheduler_resumes: list[dict] = []
        self._py_start = self._monitoring_event("PY_START")
        self._py_resume = self._monitoring_event("PY_RESUME")
        self._observer_tool_id = sys_monitoring.PROFILER_ID

    def _monitoring_event(self, name: str) -> int:
        value = getattr(self._monitoring, name, None)
        if value is None:
            value = getattr(self._monitoring.events, name)
        return int(value)

    def _on_scheduler_start(self, code, instruction_offset: int) -> None:
        if code is not self.scheduler_code:
            return
        from prefect.settings import get_current_settings

        self.scheduler_starts.append(
            {
                "settings": _scheduler_settings(get_current_settings()),
                "thread_id": threading.get_ident(),
                "instruction_offset": instruction_offset,
            }
        )

    def _on_scheduler_resume(self, code, instruction_offset: int) -> None:
        if code is not self.scheduler_code:
            return
        self.scheduler_resumes.append({"thread_id": threading.get_ident()})

    async def queue_one_cycle(
        self, docket: object, scheduler_function: object, window: dict
    ) -> object:
        # pydocket 0.27.1: each ``Docket.add`` call returns a fresh
        # enqueue callable; awaiting one ``enqueue()`` performs the one
        # explicit queue submission of that cycle, returning the queued
        # execution whose disposition must be SCHEDULED and whose exact
        # key is preserved verbatim (never stringified before use).
        enqueue = docket.add(scheduler_function)
        assert callable(enqueue), type(enqueue).__name__
        queued = await enqueue()
        window["queued_result_type"] = type(queued).__name__
        disposition = _queued_execution_disposition(queued)
        window["queued_disposition"] = disposition
        assert disposition.upper() == "SCHEDULED", disposition
        key = _queued_execution_key(queued)
        window["queued_key"] = str(key)
        return key

    async def run_bounded_cycle(
        self,
        docket: object,
        window: dict,
        queued_key: object,
        observer_label: str,
    ) -> None:
        # One bounded worker window, exactly the 05E3 seam: exactly one
        # retained Worker(concurrency=1, schedule_automatic_tasks=False)
        # bounded by one retained run_at_most({key: 1}) task, with the
        # narrowly scoped invocation observer active only for the
        # window.
        from docket import Worker

        worker = Worker(docket, concurrency=1, schedule_automatic_tasks=False)
        async with worker:
            window["worker_concurrency"] = getattr(worker, "concurrency", None)
            self._monitoring.use_tool_id(
                self._observer_tool_id, observer_label
            )
            self._monitoring.register_callback(
                self._observer_tool_id, self._py_start, self._on_scheduler_start
            )
            self._monitoring.register_callback(
                self._observer_tool_id, self._py_resume, self._on_scheduler_resume
            )
            self._monitoring.set_local_events(
                self._observer_tool_id,
                self.scheduler_code,
                self._py_start | self._py_resume,
            )
            try:
                worker_task = asyncio.create_task(
                    _run_worker_once(worker, queued_key, window)
                )
                done, pending = await asyncio.wait(
                    [worker_task], timeout=OBSERVATION_DEADLINE_SECONDS
                )
            finally:
                self._monitoring.set_local_events(
                    self._observer_tool_id, self.scheduler_code, 0
                )
                self._monitoring.register_callback(
                    self._observer_tool_id, self._py_start, None
                )
                self._monitoring.register_callback(
                    self._observer_tool_id, self._py_resume, None
                )
                self._monitoring.free_tool_id(self._observer_tool_id)
            if pending:
                worker_task.cancel()
                with contextlib.suppress(BaseException):
                    await asyncio.wait(
                        [worker_task], timeout=_CANCEL_CLEANUP_SECONDS
                    )
                window["worker_task_done"] = worker_task.done()
                raise TimeoutError(
                    "the single run_at_most worker task did not finish "
                    f"inside the {OBSERVATION_DEADLINE_SECONDS} s monotonic "
                    "deadline"
                )
            assert worker_task.done(), "worker task not done"
            window["worker_task_done"] = worker_task.done()
            worker_task.result()  # re-raises any worker-task failure
            window["worker_closed"] = True

    def record_cycle_evidence(
        self, window: dict, starts_before: int, resumes_before: int
    ) -> None:
        # Bounded proof that this cycle's run_at_most ran one task:
        # exactly one genuine entry (PY_START) of the raw function
        # inside the window, with the await-resumes (PY_RESUME)
        # recorded as the distinguishing evidence — never counted as
        # invocations.
        starts_in_window = self.scheduler_starts[starts_before:]
        window["scheduler_starts"] = len(starts_in_window)
        window["scheduler_resumes"] = (
            len(self.scheduler_resumes) - resumes_before
        )
        assert len(starts_in_window) >= 1, (
            "the queued task never genuinely entered the scheduler "
            "function inside the run_at_most window"
        )
        assert len(starts_in_window) == 1, starts_in_window
        window["scheduler_invocations"] = len(starts_in_window)
        window["run_at_most_ran_task"] = len(starts_in_window) == 1
        window["scheduler_invocation_settings"] = starts_in_window[0][
            "settings"
        ]
        assert (
            window["scheduler_invocation_settings"]
            == EXPECTED_SCHEDULER_SETTINGS
        ), window["scheduler_invocation_settings"]
        window["scheduler_invocation_entry_offset"] = starts_in_window[0][
            "instruction_offset"
        ]
        window["scheduler_invocation_thread_ids"] = [
            entry["thread_id"] for entry in starts_in_window
        ]
        assert window["scheduler_invocation_thread_ids"] == [
            self.profile_thread_id
        ], window["scheduler_invocation_thread_ids"]


def _install_events_client_trap() -> tuple[list[str], list[bool]]:
    """Trap ``PrefectServerEventsClient`` construction (fail closed).

    Resolves the pinned class from its defining module (passive
    imports only), then replaces every ``prefect``-module binding that
    references that exact class with a trap that records and refuses
    instantiation. Returns the patched module names and the
    instantiation record for the end-of-probe assertion that it was
    never instantiated.
    """

    client_class = None
    for module_name in (
        "prefect.server.events.clients",
        "prefect.server.events",
        "prefect.server.models.deployments",
    ):
        module = sys.modules.get(module_name)
        if module is None:
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
        attribute = getattr(module, "PrefectServerEventsClient", None)
        if (
            isinstance(attribute, type)
            and attribute.__name__ == "PrefectServerEventsClient"
        ):
            client_class = attribute
            break
    if client_class is None:
        for module_name, module in sorted(sys.modules.items()):
            if not module_name.startswith("prefect"):
                continue
            attribute = getattr(module, "PrefectServerEventsClient", None)
            if (
                isinstance(attribute, type)
                and attribute.__name__ == "PrefectServerEventsClient"
            ):
                client_class = attribute
                break
    assert client_class is not None, (
        "PrefectServerEventsClient was not found to trap; refusing to "
        "run the worker without the event-client boundary"
    )
    instantiations: list[bool] = []

    def _trap(*args, **kwargs):
        instantiations.append(True)
        raise RuntimeError(
            "PrefectServerEventsClient instantiation is prohibited in "
            "the V3-05E3 probe"
        )

    patched: list[str] = []
    for module_name, module in sorted(sys.modules.items()):
        if not module_name.startswith("prefect"):
            continue
        if vars(module).get("PrefectServerEventsClient", None) is client_class:
            setattr(module, "PrefectServerEventsClient", _trap)
            patched.append(module_name)
    assert patched, (
        "no module binding was trapped for PrefectServerEventsClient; "
        "refusing to run the worker without the event-client boundary"
    )
    return patched, instantiations


def _run_probe_async_phase(payload: dict, db_path: Path, phase=None) -> None:
    """Drive the async scenario on one retained, provably closed loop.

    A retained ``asyncio.Runner`` owns the loop for the whole phase;
    the ``finally`` cancels anything still pending on that exact loop
    within a bounded window, closes the runner (async-generator and
    executor shutdown included), and only then records — and asserts —
    ``loop.is_closed()``: the evidence never asserts closure without
    the proof. The default phase is the 05E3 scheduler probe; the
    V3-07A rollback and V3-07B stop-and-resume scenarios pass their
    own coroutine functions through the same retained-loop discipline.
    """

    if phase is None:
        phase = _probe_async
    runner = asyncio.Runner()
    loop = runner.get_loop()
    cancelled = 0
    try:
        runner.run(phase(payload, db_path))
    finally:
        try:
            pending = [
                task for task in asyncio.all_tasks(loop) if not task.done()
            ]
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(
                    asyncio.wait(pending, timeout=_CANCEL_CLEANUP_SECONDS)
                )
            cancelled = len(pending)
        except RuntimeError:
            # The loop is already running or closed (a failure path
            # reached close first); runner.close() below is still the
            # bounded owner of final shutdown.
            pass
        runner.close()
        payload["loop_cancel_cleanup"] = {
            "cancelled_tasks": cancelled,
            "deadline_seconds": _CANCEL_CLEANUP_SECONDS,
        }
        payload["loop_is_closed"] = loop.is_closed()
        assert payload["loop_is_closed"] is True, "event loop not closed"


async def _probe_async(payload: dict, db_path: Path) -> None:
    """The one bounded scheduler-probe scenario, inside one event loop.

    Every Prefect and docket import is deferred to this function: the
    caller has already scrubbed, pinned, and entered the isolated cwd,
    so every Prefect settings construction (including the import-time
    process-global one) runs from the empty directory inside the
    temporary root with only the pinned environment visible.
    """

    from docket import Docket, Worker
    from prefect.server.database import orm_models as prefect_orm_models
    from prefect.server.database import provide_database_interface
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.services import perpetual_services
    from prefect.server.services import scheduler as scheduler_module
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
        get_current_settings,
    )
    from sqlalchemy import select

    def _orm(name: str):
        # The pinned Prefect 3.8.8 server keeps its SQLAlchemy ORM
        # models at ``prefect.server.database.orm_models`` (there is no
        # ``prefect.server.orm`` package at 3.8.8 — verified against the
        # installed pin). ORM rows only: never the
        # ``prefect.server.models`` service layer, which emits server
        # events. Fail closed if the exact model name is absent.
        model = getattr(prefect_orm_models, name, None)
        if model is None:
            raise AttributeError(
                f"pinned Prefect 3.8.8 ORM model missing from "
                f"prefect.server.database.orm_models: {name}"
            )
        return model

    deployment_model = _orm("Deployment")
    deployment_schedule_model = _orm("DeploymentSchedule")
    flow_model = _orm("Flow")
    flow_run_model = _orm("FlowRun")

    payload["api_url_value"] = str(PREFECT_API_URL.value())
    payload["db_url"] = str(PREFECT_API_DATABASE_CONNECTION_URL.value())
    assert payload["api_url_value"] == "None", payload["api_url_value"]
    assert payload["db_url"].startswith("sqlite+aiosqlite:///"), payload["db_url"]
    assert payload["db_url"].endswith(str(db_path)), payload["db_url"]

    # Passive import-time Prefect service metadata: recorded and
    # asserted, never executed, never Docket-registered.
    registry = _perpetual_services_registry(perpetual_services)
    service_names = sorted(_perpetual_service_names(registry))
    payload["perpetual_service_count"] = len(service_names)
    payload["perpetual_services"] = service_names
    assert len(service_names) == EXPECTED_PERPETUAL_SERVICE_COUNT, service_names
    assert service_names == list(EXPECTED_PERPETUAL_SERVICES), service_names

    # Dependency injection: the broad registration entry point and the
    # broad collection registration may never run in this probe.
    perpetual_services.register_and_schedule_perpetual_services = _prohibited(
        "prefect.server.services.perpetual_services"
        ".register_and_schedule_perpetual_services"
    )
    payload["prohibited_entry_points_patched"] = True

    settings_at_start = _scheduler_settings(get_current_settings())
    payload["scheduler_settings_at_start"] = settings_at_start
    assert settings_at_start == EXPECTED_SCHEDULER_SETTINGS, settings_at_start

    # The RAW pinned function is the only thing registered, queued, and
    # executed — no wrapper of any kind. Its genuine invocations are
    # counted and its resolved settings captured at entry by a
    # code-object-scoped PEP 669 ``sys.monitoring`` observer (installed
    # below just for the worker window): LOCAL ``PY_START`` events on
    # exactly this function's code object fire once per genuine
    # invocation, and LOCAL ``PY_RESUME`` events distinguish the
    # coroutine's await-resumes from distinct entries — the fifth
    # focused run proved the point: ``sys.setprofile`` 'call' fires on
    # every resume (42 events for one invocation), and 3.12+ frame
    # objects are even reused across distinct invocations, so neither
    # event counting nor frame identity is a valid discriminator. No
    # socket, event-loop, or other CPython internals are inspected.
    schedule_deployments = scheduler_module.schedule_deployments
    scheduler_code = schedule_deployments.__code__
    profile_thread_id = threading.get_ident()

    from sys import monitoring as sys_monitoring

    def _monitoring_event(name: str) -> int:
        value = getattr(sys_monitoring, name, None)
        if value is None:
            value = getattr(sys_monitoring.events, name)
        return int(value)

    py_start = _monitoring_event("PY_START")
    py_resume = _monitoring_event("PY_RESUME")
    observer_tool_id = sys_monitoring.PROFILER_ID
    scheduler_starts: list[dict] = []
    scheduler_resumes: list[dict] = []

    def _on_scheduler_start(code, instruction_offset: int) -> None:
        if code is not scheduler_code:
            return
        scheduler_starts.append(
            {
                "settings": _scheduler_settings(get_current_settings()),
                "thread_id": threading.get_ident(),
                "instruction_offset": instruction_offset,
            }
        )

    def _on_scheduler_resume(code, instruction_offset: int) -> None:
        if code is not scheduler_code:
            return
        scheduler_resumes.append(
            {"thread_id": threading.get_ident()}
        )

    # Constructor trap: Prefect's server events client may never even
    # be instantiated in this probe, before the worker starts.
    events_client_trap_modules, events_client_instantiations = (
        _install_events_client_trap()
    )
    payload["events_client_trap_modules"] = events_client_trap_modules

    # The pinned 3.8.8 ``prefect.server.database`` package exports no
    # ``get_db``: it exports ``provide_database_interface``
    # (server/database/dependencies.py), which constructs the current
    # interface against the explicitly pinned SQLite URL. Retain and
    # use exactly that returned interface for ``create_db``, the
    # sessions, and ``await db.engine()``.
    db = provide_database_interface()
    await db.create_db()
    # The pinned PrefectDBInterface exposes the engine through an
    # async method (``async def engine(self)`` in the pinned 3.8.8
    # server/database/interface.py): retain the EXACT engine handle and
    # dispose exactly it — never a property call — so the pool is
    # closed before the read-only reader can start; the finally
    # disposes it on every path, exactly once on success.
    engine = await db.engine()
    engine_disposed = False
    try:
        flow_id = uuid.uuid4()
        deployment_id = uuid.uuid4()
        schedule_id = uuid.uuid4()
        async with db.session_context(begin_transaction=True) as session:
            # Direct SQLAlchemy ORM rows only — the permitted creation
            # path: no model layer, no events client, no endpoint, no
            # server lifecycle, no task registration.
            session.add(flow_model(id=flow_id, name=FIXTURE_FLOW_NAME))
            session.add(
                deployment_model(
                    id=deployment_id,
                    flow_id=flow_id,
                    name=FIXTURE_DEPLOYMENT_NAME,
                    paused=False,
                )
            )
            session.add(
                deployment_schedule_model(
                    id=schedule_id,
                    deployment_id=deployment_id,
                    slug=FIXTURE_SCHEDULE_SLUG,
                    active=True,
                    schedule=CronSchedule(
                        cron=FIXTURE_CRON,
                        timezone=FIXTURE_TIMEZONE,
                        day_or=FIXTURE_DAY_OR,
                    ),
                )
            )
            await session.commit()
        payload["fixture_ids"] = {
            "flow_id": str(flow_id),
            "deployment_id": str(deployment_id),
            "schedule_id": str(schedule_id),
        }
        counts_fixture = sqlite_read_only_counts(db_path)
        payload["counts_fixture"] = counts_fixture
        assert counts_fixture == EXPECTED_COUNTS_FIXTURE, counts_fixture

        async with Docket(url="memory://") as docket:
            docket.register_collection = _prohibited("Docket.register_collection")
            seeded = sorted(docket.tasks)
            payload["docket_builtin_tasks"] = seeded
            assert seeded == list(DOCKET_BUILTIN_TASKS), seeded
            docket.tasks.clear()
            await _maybe_await(docket.register(schedule_deployments))
            registry_after = sorted(docket.tasks)
            payload["docket_registry_after"] = registry_after
            assert registry_after == [SCHEDULER_TASK_NAME], registry_after
            assert docket.tasks[SCHEDULER_TASK_NAME] is schedule_deployments, (
                "the Docket registry must map the task name to the exact raw "
                "pinned scheduler function"
            )
            # pydocket 0.27.1: Docket.add returns the scheduler callable;
            # calling it once produces the enqueue coroutine, and awaiting
            # that coroutine performs the one explicit initial queue
            # submission, returning the queued execution whose disposition
            # must be SCHEDULED and whose exact key is preserved verbatim.
            enqueue = docket.add(schedule_deployments)
            assert callable(enqueue), type(enqueue).__name__
            queued = await enqueue()
            payload["queued_result_type"] = type(queued).__name__
            disposition = _queued_execution_disposition(queued)
            payload["queued_disposition"] = disposition
            assert disposition.upper() == "SCHEDULED", disposition
            queued_key = _queued_execution_key(queued)
            payload["queued_key"] = str(queued_key)

            worker = Worker(docket, concurrency=1, schedule_automatic_tasks=False)
            async with worker:
                payload["worker_concurrency"] = getattr(
                    worker, "concurrency", None
                )
                snapshot = datetime.now(UTC)
                payload["snapshot_utc"] = snapshot.isoformat()
                # The narrowly scoped invocation observer: LOCAL
                # monitoring events on ONLY the raw function's exact
                # code object, active ONLY for the worker window.
                sys_monitoring.use_tool_id(
                    observer_tool_id,
                    "v3-05e3-scheduler-invocation-observer",
                )
                sys_monitoring.register_callback(
                    observer_tool_id, py_start, _on_scheduler_start
                )
                sys_monitoring.register_callback(
                    observer_tool_id, py_resume, _on_scheduler_resume
                )
                sys_monitoring.set_local_events(
                    observer_tool_id, scheduler_code, py_start | py_resume
                )
                try:
                    worker_task = asyncio.create_task(
                        _run_worker_once(worker, queued_key, payload)
                    )
                    done, pending = await asyncio.wait(
                        [worker_task], timeout=OBSERVATION_DEADLINE_SECONDS
                    )
                finally:
                    sys_monitoring.set_local_events(
                        observer_tool_id, scheduler_code, 0
                    )
                    sys_monitoring.register_callback(
                        observer_tool_id, py_start, None
                    )
                    sys_monitoring.register_callback(
                        observer_tool_id, py_resume, None
                    )
                    sys_monitoring.free_tool_id(observer_tool_id)
                if pending:
                    worker_task.cancel()
                    with contextlib.suppress(BaseException):
                        await asyncio.wait(
                            [worker_task], timeout=_CANCEL_CLEANUP_SECONDS
                        )
                    payload["worker_task_done"] = worker_task.done()
                    raise TimeoutError(
                        "the single run_at_most worker task did not finish "
                        f"inside the {OBSERVATION_DEADLINE_SECONDS} s "
                        "monotonic deadline"
                    )
                assert worker_task.done(), "worker task not done"
                payload["worker_task_done"] = worker_task.done()
                worker_task.result()  # re-raises any worker-task failure
                # Bounded proof that run_at_most actually ran one task:
                # exactly one genuine entry (PY_START) of the raw
                # function, with the await-resumes (PY_RESUME) recorded
                # as the distinguishing evidence — never counted as
                # invocations.
                payload["scheduler_starts"] = len(scheduler_starts)
                payload["scheduler_resumes"] = len(scheduler_resumes)
                payload["scheduler_invocations"] = len(scheduler_starts)
                payload["run_at_most_ran_task"] = len(scheduler_starts) == 1
                assert len(scheduler_starts) >= 1, (
                    "the queued task never genuinely entered the scheduler "
                    "function inside the run_at_most window"
                )
                assert len(scheduler_starts) == 1, len(scheduler_starts)
                assert payload["run_at_most_ran_task"] is True
                payload["scheduler_invocation_settings"] = scheduler_starts[
                    0
                ]["settings"]
                assert (
                    payload["scheduler_invocation_settings"]
                    == EXPECTED_SCHEDULER_SETTINGS
                ), payload["scheduler_invocation_settings"]
                payload["scheduler_invocation_entry_offset"] = (
                    scheduler_starts[0]["instruction_offset"]
                )
                payload["profile_thread_id"] = profile_thread_id
                payload["scheduler_invocation_thread_ids"] = [
                    entry["thread_id"] for entry in scheduler_starts
                ]
                assert payload["scheduler_invocation_thread_ids"] == [
                    profile_thread_id
                ], payload["scheduler_invocation_thread_ids"]
            payload["worker_closed"] = True

            # Bounded post-close successor observation from the exact
            # retained handles alone (no process or port sweep): the
            # worker context is closed, the key was struck, automatic
            # Perpetual reseeding is disabled, and any recurrence interval
            # is pinned to 3600 s — a second invocation or run row inside
            # this window would falsify the successor claim.
            successor_deadline = time.monotonic() + SUCCESSOR_WINDOW_SECONDS
            while time.monotonic() < successor_deadline:
                await asyncio.sleep(0.25)
            counts_after_scheduler = sqlite_read_only_counts(db_path)
            payload["successor_check"] = {
                "window_seconds": SUCCESSOR_WINDOW_SECONDS,
                "scheduler_invocations": len(scheduler_starts),
                "flow_run_rows": counts_after_scheduler["flow_run"],
            }
            assert len(scheduler_starts) == 1, len(scheduler_starts)
            payload["counts_after_scheduler"] = counts_after_scheduler
            assert (
                counts_after_scheduler == EXPECTED_COUNTS_AFTER_SCHEDULER
            ), counts_after_scheduler
            payload["docket_registry_final"] = sorted(docket.tasks)
            assert payload["docket_registry_final"] == [SCHEDULER_TASK_NAME]
        payload["docket_closed"] = True

        async with db.session_context() as session:
            runs = (await session.execute(select(flow_run_model))).scalars().all()
        assert len(runs) == 1, f"expected exactly one flow run; found {len(runs)}"
        run = runs[0]
        scheduled = _normalize_utc_datetime(run.expected_start_time)
        created_by = _created_by_fields(run.created_by)
        state_type = _state_type_name(run.state_type)
        snapshot = datetime.fromisoformat(payload["snapshot_utc"])
        payload["scheduled_run"] = {
            "flow_run_id": str(run.id),
            "deployment_id": str(run.deployment_id),
            "schedule_id": str(schedule_id),
            "state_type": state_type,
            "scheduled_time_utc": scheduled.isoformat(),
            # The pinned 3.8.8 FlowRun column is
            # ``next_scheduled_start_time`` (verified installed source;
            # there is no ``next_scheduled_time``). Optional diagnostic
            # evidence only — not part of the acceptance contract.
            "next_scheduled_start_time_utc": (
                None
                if run.next_scheduled_start_time is None
                else _normalize_utc_datetime(
                    run.next_scheduled_start_time
                ).isoformat()
            ),
            "created_by_type": created_by["type"],
            "created_by_id": created_by["id"],
            "auto_scheduled": bool(run.auto_scheduled),
        }
        assert state_type == "SCHEDULED", state_type
        assert str(run.deployment_id) == str(deployment_id), run.deployment_id
        created_by_expected = {"type": "SCHEDULE", "id": str(schedule_id)}
        assert created_by == created_by_expected, created_by
        assert run.auto_scheduled is True, run.auto_scheduled
        assert snapshot < scheduled, (snapshot, scheduled)
        assert scheduled <= snapshot + timedelta(
            seconds=SCHEDULED_TIME_WINDOW_SECONDS
        ), (snapshot, scheduled)
        payload["scheduled_time_bounds_ok"] = True

        await engine.dispose()
        engine_disposed = True

        # The constructor trap held for the whole worker window: Prefect's
        # server events client was never instantiated.
        payload["events_client_instantiations"] = len(events_client_instantiations)
        assert payload["events_client_instantiations"] == 0

        payload["forbidden_modules_present"] = sorted(
            name for name in FORBIDDEN_MODULES if name in sys.modules
        )
        assert payload["forbidden_modules_present"] == []
    finally:
        if not engine_disposed:
            await engine.dispose()
            engine_disposed = True
        payload["engine_disposed"] = engine_disposed


def _orm_model(name: str):
    """One pinned Prefect 3.8.8 ORM model, resolved by exact name.

    The pinned server keeps its SQLAlchemy ORM models at
    ``prefect.server.database.orm_models`` (there is no
    ``prefect.server.orm`` package at 3.8.8 — verified installed
    source). The V3-07A rollback scenario uses ORM rows for its
    fixture and read-backs exactly like the 05E3 probe; its single
    model-layer call is the pinned ``update_deployment_schedule``.
    Fails closed if the exact model name is absent.
    """

    from prefect.server.database import orm_models as prefect_orm_models

    model = getattr(prefect_orm_models, name, None)
    if model is None:
        raise AttributeError(
            f"pinned Prefect 3.8.8 ORM model missing from "
            f"prefect.server.database.orm_models: {name}"
        )
    return model


async def _rollback_async(payload: dict, db_path: Path) -> None:
    """The one bounded V3-07A rollback scenario, inside one event loop.

    The exact 05E3 deferred-import discipline: the caller has already
    scrubbed, pinned, and entered the isolated cwd, so every Prefect
    settings construction runs from the empty directory inside the
    temporary root with only the pinned environment visible. One
    synthetic flow and one unpaused deployment carry two same-shape
    UTC cron schedules (target initially active, control initially
    inactive); the raw pinned ``schedule_deployments`` runs as the only
    Docket-registered task of one bounded worker window materializing
    exactly one target-attributed ``SCHEDULED`` row; the pinned
    model-layer ``update_deployment_schedule`` then deactivates the
    target and activates the control inside one explicit bounded
    transaction (a fields-only update scoped by the exact deployment
    and schedule IDs — the API handler and its future-run deletion are
    never invoked); a second identical bounded worker window then
    materializes exactly one control-attributed row while the target's
    existing row must stay present and unchanged. Every settings value
    this function observes (the API URL, the database URL) is checked
    here and recorded only as a boolean, per the rollback safe-output
    mode.
    """

    from docket import Docket
    from prefect.server.database import provide_database_interface
    from prefect.server.models import deployments as deployment_models
    from prefect.server.schemas.actions import DeploymentScheduleUpdate
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.services import perpetual_services
    from prefect.server.services import scheduler as scheduler_module
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
        get_current_settings,
    )
    from sqlalchemy import select

    deployment_model = _orm_model("Deployment")
    deployment_schedule_model = _orm_model("DeploymentSchedule")
    flow_model = _orm_model("Flow")
    flow_run_model = _orm_model("FlowRun")

    # Rollback safe-output mode: both settings values are resolved,
    # checked here against their exact expected forms, and reduced to
    # booleans — never recorded — so neither an environment value nor
    # a filesystem path can reach any output surface of this scenario.
    payload["api_url_unset"] = PREFECT_API_URL.value() is None
    payload["db_url_is_expected_temp_sqlite"] = (
        str(PREFECT_API_DATABASE_CONNECTION_URL.value())
        == "sqlite+aiosqlite:///" + str(db_path)
    )
    assert payload["api_url_unset"] is True
    assert payload["db_url_is_expected_temp_sqlite"] is True

    # Passive import-time Prefect service metadata: recorded and
    # asserted, never executed, never Docket-registered.
    registry = _perpetual_services_registry(perpetual_services)
    service_names = sorted(_perpetual_service_names(registry))
    payload["perpetual_service_count"] = len(service_names)
    payload["perpetual_services"] = service_names
    assert len(service_names) == EXPECTED_PERPETUAL_SERVICE_COUNT, service_names
    assert service_names == list(EXPECTED_PERPETUAL_SERVICES), service_names

    # Dependency injection: the broad registration entry point and the
    # broad collection registration may never run in this probe.
    perpetual_services.register_and_schedule_perpetual_services = _prohibited(
        "prefect.server.services.perpetual_services"
        ".register_and_schedule_perpetual_services"
    )
    payload["prohibited_entry_points_patched"] = True

    settings_at_start = _scheduler_settings(get_current_settings())
    payload["scheduler_settings_at_start"] = settings_at_start
    assert settings_at_start == EXPECTED_SCHEDULER_SETTINGS, settings_at_start

    # The RAW pinned function is the only thing registered, queued, and
    # executed in either cycle — no wrapper of any kind. The shared
    # multi-cycle observation harness applies the exact 05E3
    # code-object-scoped PEP 669 observer discipline per worker window;
    # the two windows share one accumulator so exactly two genuine
    # entries are proven across the whole scenario.
    schedule_deployments = scheduler_module.schedule_deployments
    cycles = _SchedulerCycleHarness(schedule_deployments)
    payload["profile_thread_id"] = cycles.profile_thread_id

    # Constructor trap: Prefect's server events client may never even
    # be instantiated in this probe, before the first worker starts.
    events_client_trap_modules, events_client_instantiations = (
        _install_events_client_trap()
    )
    payload["events_client_trap_modules"] = events_client_trap_modules

    db = provide_database_interface()
    await db.create_db()
    engine = await db.engine()
    engine_disposed = False
    try:
        flow_id = uuid.uuid4()
        deployment_id = uuid.uuid4()
        target_schedule_id = uuid.uuid4()
        control_schedule_id = uuid.uuid4()
        async with db.session_context(begin_transaction=True) as session:
            # Direct SQLAlchemy ORM rows only — the permitted creation
            # path: no model layer, no events client, no endpoint, no
            # server lifecycle, no task registration. One flow, one
            # unpaused deployment, and the two same-shape UTC cron
            # schedules: target active, control inactive.
            session.add(flow_model(id=flow_id, name=FIXTURE_FLOW_NAME))
            session.add(
                deployment_model(
                    id=deployment_id,
                    flow_id=flow_id,
                    name=FIXTURE_DEPLOYMENT_NAME,
                    paused=False,
                )
            )
            session.add(
                deployment_schedule_model(
                    id=target_schedule_id,
                    deployment_id=deployment_id,
                    slug=ROLLBACK_TARGET_SCHEDULE_SLUG,
                    active=True,
                    # The stored ``parameters`` value is pinned empty
                    # here — the exact value the pinned update later
                    # re-submits as the action's non-None empty default
                    # — so the value-identity boolean below reasons
                    # about a deterministic before-state.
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
                    id=control_schedule_id,
                    deployment_id=deployment_id,
                    slug=ROLLBACK_CONTROL_SCHEDULE_SLUG,
                    active=False,
                    parameters={},
                    schedule=CronSchedule(
                        cron=FIXTURE_CRON,
                        timezone=FIXTURE_TIMEZONE,
                        day_or=FIXTURE_DAY_OR,
                    ),
                )
            )
            await session.commit()
        payload["fixture_ids"] = {
            "flow_id": str(flow_id),
            "deployment_id": str(deployment_id),
            "target_schedule_id": str(target_schedule_id),
            "control_schedule_id": str(control_schedule_id),
        }
        counts_fixture = sqlite_read_only_counts(db_path)
        payload["counts_fixture"] = counts_fixture
        assert (
            counts_fixture == EXPECTED_COUNTS_ROLLBACK_FIXTURE
        ), counts_fixture

        async with Docket(url="memory://") as docket:
            docket.register_collection = _prohibited(
                "Docket.register_collection"
            )
            seeded = sorted(docket.tasks)
            payload["docket_builtin_tasks"] = seeded
            assert seeded == list(DOCKET_BUILTIN_TASKS), seeded
            docket.tasks.clear()
            await _maybe_await(docket.register(schedule_deployments))
            registry_after = sorted(docket.tasks)
            payload["docket_registry_after"] = registry_after
            assert registry_after == [SCHEDULER_TASK_NAME], registry_after
            assert docket.tasks[SCHEDULER_TASK_NAME] is schedule_deployments, (
                "the Docket registry must map the task name to the exact raw "
                "pinned scheduler function"
            )

            # -- first bounded cycle: one target-attributed row only --
            cycle_one = payload["cycle_one"] = {}
            queued_key_one = await cycles.queue_one_cycle(
                docket, schedule_deployments, cycle_one
            )
            snapshot_one = datetime.now(UTC)
            cycle_one["snapshot_utc"] = snapshot_one.isoformat()
            starts_before_one = len(cycles.scheduler_starts)
            resumes_before_one = len(cycles.scheduler_resumes)
            await cycles.run_bounded_cycle(
                docket,
                cycle_one,
                queued_key_one,
                "v3-07a-rollback-scheduler-invocation-observer",
            )
            cycles.record_cycle_evidence(
                cycle_one, starts_before_one, resumes_before_one
            )

            counts_after_first = sqlite_read_only_counts(db_path)
            payload["counts_after_first_cycle"] = counts_after_first
            assert (
                counts_after_first
                == EXPECTED_COUNTS_ROLLBACK_AFTER_FIRST_CYCLE
            ), counts_after_first
            async with db.session_context() as session:
                runs_one = (
                    (await session.execute(select(flow_run_model)))
                    .scalars()
                    .all()
                )
            assert len(runs_one) == 1, (
                "expected exactly one flow run after the first cycle; "
                f"found {len(runs_one)}"
            )
            target_run = runs_one[0]
            target_frozen = {
                "flow_run_id": str(target_run.id),
                "deployment_id": str(target_run.deployment_id),
                "state_type": _state_type_name(target_run.state_type),
                "scheduled_time_utc": _normalize_utc_datetime(
                    target_run.expected_start_time
                ).isoformat(),
                # Optional diagnostic evidence only — not part of the
                # acceptance contract (same rule as the 05E3 probe).
                "next_scheduled_start_time_utc": (
                    None
                    if target_run.next_scheduled_start_time is None
                    else _normalize_utc_datetime(
                        target_run.next_scheduled_start_time
                    ).isoformat()
                ),
                "created_by": _created_by_fields(target_run.created_by),
                "auto_scheduled": bool(target_run.auto_scheduled),
            }
            payload["first_cycle_run"] = target_frozen
            assert target_frozen["state_type"] == "SCHEDULED", target_frozen
            assert (
                target_frozen["deployment_id"] == str(deployment_id)
            ), target_frozen
            assert target_frozen["created_by"] == {
                "type": "SCHEDULE",
                "id": str(target_schedule_id),
            }, target_frozen
            assert target_frozen["auto_scheduled"] is True, target_frozen
            scheduled_one = datetime.fromisoformat(
                target_frozen["scheduled_time_utc"]
            )
            assert snapshot_one < scheduled_one, (snapshot_one, scheduled_one)
            assert scheduled_one <= snapshot_one + timedelta(
                seconds=SCHEDULED_TIME_WINDOW_SECONDS
            ), (snapshot_one, scheduled_one)
            cycle_one["scheduled_time_bounds_ok"] = True

            # -- the pinned model active transition, in one explicit
            # bounded transaction: the exact models-layer
            # ``update_deployment_schedule`` called twice with a typed
            # ``DeploymentScheduleUpdate`` scoped by the exact
            # deployment and schedule IDs. The submitted update-value
            # fields are the exact pinned dump of the action — at the
            # pinned SHA ``active`` plus the action's non-None empty
            # ``parameters`` default (the remaining fields are
            # None-optional and dropped, and ``replaces`` is excluded
            # outright). The pinned function updates fields only; the
            # API handler's additional future-run deletion is
            # explicitly NOT invoked here (outside this slice's
            # evidence).
            async with db.session_context() as session:
                rows_before_update = (
                    (
                        await session.execute(
                            select(deployment_schedule_model).where(
                                deployment_schedule_model.deployment_id
                                == deployment_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            assert len(rows_before_update) == 2, len(rows_before_update)
            parameters_before = {
                str(row.id): row.parameters for row in rows_before_update
            }
            async with db.session_context(begin_transaction=True) as session:
                target_update = DeploymentScheduleUpdate(active=False)
                control_update = DeploymentScheduleUpdate(active=True)
                update_fields = list(
                    target_update.model_dump(
                        exclude_none=True, exclude={"replaces"}
                    )
                )
                assert update_fields == list(
                    control_update.model_dump(
                        exclude_none=True, exclude={"replaces"}
                    )
                ), update_fields
                target_deactivated = (
                    await deployment_models.update_deployment_schedule(
                        session=session,
                        deployment_id=deployment_id,
                        schedule=target_update,
                        deployment_schedule_id=target_schedule_id,
                    )
                )
                control_activated = (
                    await deployment_models.update_deployment_schedule(
                        session=session,
                        deployment_id=deployment_id,
                        schedule=control_update,
                        deployment_schedule_id=control_schedule_id,
                    )
                )
                await session.commit()

            # Both active flags and both stored ``parameters`` values
            # read back exactly, immediately before the second cycle,
            # through a fresh session.
            async with db.session_context() as session:
                schedule_rows = (
                    (
                        await session.execute(
                            select(deployment_schedule_model).where(
                                deployment_schedule_model.deployment_id
                                == deployment_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            assert len(schedule_rows) == 2, len(schedule_rows)
            flags = {str(row.id): bool(row.active) for row in schedule_rows}
            parameters_after = {
                str(row.id): row.parameters for row in schedule_rows
            }
            # The action's empty ``parameters`` default rides along in
            # the submitted UPDATE values, so the stored value must
            # have stayed value-identical (empty) across the
            # transition. Recorded as a boolean only — the stored
            # mapping itself is never emitted.
            parameters_value_identical = all(
                parameters_after[str(schedule_key)]
                == parameters_before[str(schedule_key)]
                and not parameters_after[str(schedule_key)]
                for schedule_key in (target_schedule_id, control_schedule_id)
            )
            payload["model_update"] = {
                "target_deactivated": bool(target_deactivated),
                "control_activated": bool(control_activated),
                "fields": update_fields,
                "parameters_value_identical": parameters_value_identical,
            }
            assert target_deactivated is True, payload["model_update"]
            assert control_activated is True, payload["model_update"]
            assert parameters_value_identical is True, payload["model_update"]
            payload["active_flags_after_model_update"] = {
                "target": flags[str(target_schedule_id)],
                "control": flags[str(control_schedule_id)],
            }
            assert flags[str(target_schedule_id)] is False, flags
            assert flags[str(control_schedule_id)] is True, flags
            counts_after_update = sqlite_read_only_counts(db_path)
            payload["counts_after_model_update"] = counts_after_update
            assert (
                counts_after_update
                == EXPECTED_COUNTS_ROLLBACK_AFTER_MODEL_UPDATE
            ), counts_after_update

            # -- second bounded cycle: control-attributed row only --
            cycle_two = payload["cycle_two"] = {}
            queued_key_two = await cycles.queue_one_cycle(
                docket, schedule_deployments, cycle_two
            )
            assert str(queued_key_two) != str(queued_key_one), (
                payload["cycle_one"]["queued_key"],
                payload["cycle_two"]["queued_key"],
            )
            cycle_two["queued_key_distinct"] = True
            snapshot_two = datetime.now(UTC)
            cycle_two["snapshot_utc"] = snapshot_two.isoformat()
            starts_before_two = len(cycles.scheduler_starts)
            resumes_before_two = len(cycles.scheduler_resumes)
            await cycles.run_bounded_cycle(
                docket,
                cycle_two,
                queued_key_two,
                "v3-07a-rollback-scheduler-invocation-observer",
            )
            cycles.record_cycle_evidence(
                cycle_two, starts_before_two, resumes_before_two
            )

            payload["scheduler_starts"] = len(cycles.scheduler_starts)
            payload["scheduler_resumes"] = len(cycles.scheduler_resumes)
            payload["scheduler_invocations"] = len(cycles.scheduler_starts)
            assert len(cycles.scheduler_starts) == 2, len(
                cycles.scheduler_starts
            )

            # Bounded post-close successor observation from the exact
            # retained handles alone (no process or port sweep): the
            # second worker context is closed, both keys were struck,
            # automatic Perpetual reseeding is disabled, and any
            # recurrence interval is pinned to 3600 s — a third
            # invocation or run row inside this window would falsify
            # the successor claim.
            successor_deadline = time.monotonic() + SUCCESSOR_WINDOW_SECONDS
            while time.monotonic() < successor_deadline:
                await asyncio.sleep(0.25)
            counts_after_second = sqlite_read_only_counts(db_path)
            payload["successor_check"] = {
                "window_seconds": SUCCESSOR_WINDOW_SECONDS,
                "scheduler_invocations": len(cycles.scheduler_starts),
                "flow_run_rows": counts_after_second["flow_run"],
            }
            assert len(cycles.scheduler_starts) == 2, len(
                cycles.scheduler_starts
            )
            payload["counts_after_second_cycle"] = counts_after_second
            assert (
                counts_after_second
                == EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE
            ), counts_after_second
            payload["docket_registry_final"] = sorted(docket.tasks)
            assert payload["docket_registry_final"] == [SCHEDULER_TASK_NAME]
        payload["docket_closed"] = True

        async with db.session_context() as session:
            runs_two = (
                (await session.execute(select(flow_run_model)))
                .scalars()
                .all()
            )
        assert len(runs_two) == 2, (
            "expected exactly two flow runs after the second cycle; "
            f"found {len(runs_two)}"
        )
        rows_by_schedule: dict[str, dict] = {}
        for run in runs_two:
            created_by = _created_by_fields(run.created_by)
            state_type = _state_type_name(run.state_type)
            assert state_type == "SCHEDULED", state_type
            assert str(run.deployment_id) == str(deployment_id), (
                run.deployment_id
            )
            assert created_by["type"] == "SCHEDULE", created_by
            assert created_by["id"] is not None, created_by
            assert bool(run.auto_scheduled) is True, run.auto_scheduled
            rows_by_schedule[created_by["id"]] = {
                "flow_run_id": str(run.id),
                "deployment_id": str(run.deployment_id),
                "schedule_id": created_by["id"],
                "state_type": state_type,
                "scheduled_time_utc": _normalize_utc_datetime(
                    run.expected_start_time
                ).isoformat(),
                "next_scheduled_start_time_utc": (
                    None
                    if run.next_scheduled_start_time is None
                    else _normalize_utc_datetime(
                        run.next_scheduled_start_time
                    ).isoformat()
                ),
                "auto_scheduled": bool(run.auto_scheduled),
            }
        assert set(rows_by_schedule) == {
            str(target_schedule_id),
            str(control_schedule_id),
        }, sorted(rows_by_schedule)
        target_after = rows_by_schedule[str(target_schedule_id)]
        control_after = rows_by_schedule[str(control_schedule_id)]
        # The target's already-existing row is still present and
        # unchanged by the transition and the second cycle alike.
        assert (
            target_after["flow_run_id"] == target_frozen["flow_run_id"]
        ), target_after
        assert (
            target_after["state_type"] == target_frozen["state_type"]
        ), target_after
        assert (
            target_after["scheduled_time_utc"]
            == target_frozen["scheduled_time_utc"]
        ), target_after
        assert (
            target_after["next_scheduled_start_time_utc"]
            == target_frozen["next_scheduled_start_time_utc"]
        ), target_after
        assert (
            target_after["auto_scheduled"]
            == target_frozen["auto_scheduled"]
        ), target_after
        payload["target_row_unchanged"] = True
        # The fresh control row lies inside the second cycle's dynamic
        # window.
        scheduled_two = datetime.fromisoformat(
            control_after["scheduled_time_utc"]
        )
        assert snapshot_two < scheduled_two, (snapshot_two, scheduled_two)
        assert scheduled_two <= snapshot_two + timedelta(
            seconds=SCHEDULED_TIME_WINDOW_SECONDS
        ), (snapshot_two, scheduled_two)
        cycle_two["scheduled_time_bounds_ok"] = True
        payload["scheduled_runs"] = sorted(
            (target_after, control_after),
            key=lambda row: (
                row["scheduled_time_utc"],
                row["flow_run_id"],
            ),
        )

        await engine.dispose()
        engine_disposed = True

        # The constructor trap held for both worker windows: Prefect's
        # server events client was never instantiated.
        payload["events_client_instantiations"] = len(
            events_client_instantiations
        )
        assert payload["events_client_instantiations"] == 0

        payload["forbidden_modules_present"] = sorted(
            name for name in FORBIDDEN_MODULES if name in sys.modules
        )
        assert payload["forbidden_modules_present"] == []
    finally:
        if not engine_disposed:
            await engine.dispose()
            engine_disposed = True
        payload["engine_disposed"] = engine_disposed


async def _stop_resume_async(payload: dict, db_path: Path) -> None:
    """The one bounded V3-07B stop-and-resume scenario, inside one event loop.

    The exact 05E3 deferred-import discipline: the caller has already
    scrubbed, pinned, and entered the isolated cwd, so every Prefect
    settings construction runs from the empty directory inside the
    temporary root with only the pinned environment visible. One
    synthetic flow and one unpaused deployment carry ONE fixed UTC cron
    schedule — the only schedule that exists — created active. The
    pinned model-layer ``update_deployment_schedule`` then flips that
    exact schedule ID to inactive inside one explicit bounded
    transaction (a fields-only update scoped by the exact deployment
    and schedule IDs — the API handler and its future-run deletion are
    never invoked); one bounded worker cycle genuinely enters the raw
    pinned ``schedule_deployments`` once and materializes no flow-run
    row at all. A separate explicit bounded transaction reactivates the
    SAME schedule ID, and the identical bounded cycle — same resolved
    settings, same eligible schedule shape — materializes exactly one
    fresh future ``SCHEDULED`` row attributed to that same schedule ID.
    Every settings value this function observes is checked here and
    recorded only as a boolean, per the shared safe-output mode.
    """

    from docket import Docket
    from prefect.server.database import provide_database_interface
    from prefect.server.models import deployments as deployment_models
    from prefect.server.schemas.actions import DeploymentScheduleUpdate
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.services import perpetual_services
    from prefect.server.services import scheduler as scheduler_module
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
        get_current_settings,
    )
    from sqlalchemy import select

    deployment_model = _orm_model("Deployment")
    deployment_schedule_model = _orm_model("DeploymentSchedule")
    flow_model = _orm_model("Flow")
    flow_run_model = _orm_model("FlowRun")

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

    # Passive import-time Prefect service metadata: recorded and
    # asserted, never executed, never Docket-registered.
    registry = _perpetual_services_registry(perpetual_services)
    service_names = sorted(_perpetual_service_names(registry))
    payload["perpetual_service_count"] = len(service_names)
    payload["perpetual_services"] = service_names
    assert len(service_names) == EXPECTED_PERPETUAL_SERVICE_COUNT, service_names
    assert service_names == list(EXPECTED_PERPETUAL_SERVICES), service_names

    # Dependency injection: the broad registration entry point and the
    # broad collection registration may never run in this probe.
    perpetual_services.register_and_schedule_perpetual_services = _prohibited(
        "prefect.server.services.perpetual_services"
        ".register_and_schedule_perpetual_services"
    )
    payload["prohibited_entry_points_patched"] = True

    settings_at_start = _scheduler_settings(get_current_settings())
    payload["scheduler_settings_at_start"] = settings_at_start
    assert settings_at_start == EXPECTED_SCHEDULER_SETTINGS, settings_at_start

    # The RAW pinned function is the only thing registered, queued, and
    # executed in either cycle — no wrapper of any kind. The shared
    # multi-cycle observation harness applies the exact 05E3
    # code-object-scoped PEP 669 observer discipline per worker window;
    # the two windows share one accumulator so exactly two genuine
    # entries are proven across the whole scenario.
    schedule_deployments = scheduler_module.schedule_deployments
    cycles = _SchedulerCycleHarness(schedule_deployments)
    payload["profile_thread_id"] = cycles.profile_thread_id

    # Constructor trap: Prefect's server events client may never even
    # be instantiated in this probe, before the first worker starts.
    events_client_trap_modules, events_client_instantiations = (
        _install_events_client_trap()
    )
    payload["events_client_trap_modules"] = events_client_trap_modules

    db = provide_database_interface()
    await db.create_db()
    engine = await db.engine()
    engine_disposed = False
    try:
        flow_id = uuid.uuid4()
        deployment_id = uuid.uuid4()
        schedule_id = uuid.uuid4()
        async with db.session_context(begin_transaction=True) as session:
            # Direct SQLAlchemy ORM rows only — the permitted creation
            # path: no model layer, no events client, no endpoint, no
            # server lifecycle, no task registration. One flow, one
            # unpaused deployment, and exactly ONE active same-shape UTC
            # cron schedule — no control schedule of any kind. The
            # stored ``parameters`` value is pinned empty here — the
            # exact value each pinned update below re-submits as the
            # action's non-None empty default — so the value-identity
            # booleans reason about a deterministic before-state.
            session.add(flow_model(id=flow_id, name=FIXTURE_FLOW_NAME))
            session.add(
                deployment_model(
                    id=deployment_id,
                    flow_id=flow_id,
                    name=FIXTURE_DEPLOYMENT_NAME,
                    paused=False,
                )
            )
            session.add(
                deployment_schedule_model(
                    id=schedule_id,
                    deployment_id=deployment_id,
                    slug=STOP_RESUME_SCHEDULE_SLUG,
                    active=True,
                    parameters={},
                    schedule=CronSchedule(
                        cron=FIXTURE_CRON,
                        timezone=FIXTURE_TIMEZONE,
                        day_or=FIXTURE_DAY_OR,
                    ),
                )
            )
            await session.commit()
        payload["fixture_ids"] = {
            "flow_id": str(flow_id),
            "deployment_id": str(deployment_id),
            "schedule_id": str(schedule_id),
        }
        counts_fixture = sqlite_read_only_counts(db_path)
        payload["counts_fixture"] = counts_fixture
        assert counts_fixture == EXPECTED_COUNTS_STOP_RESUME_FIXTURE, (
            counts_fixture
        )

        async def _read_schedule_state() -> dict:
            # The one schedule row of this deployment, read back through
            # a fresh session: its active flag, its stored parameters
            # value (compared, never emitted), and its full stored shape
            # (cron, timezone, day_or, slug, max_scheduled_runs — kept
            # in-process so the shape-equality boolean is the only thing
            # recorded).
            async with db.session_context() as session:
                rows = (
                    (
                        await session.execute(
                            select(deployment_schedule_model).where(
                                deployment_schedule_model.deployment_id
                                == deployment_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert len(rows) == 1, len(rows)
                row = rows[0]
                stored = row.schedule
                return {
                    "active": bool(row.active),
                    "parameters": row.parameters,
                    "shape": {
                        "cron": getattr(stored, "cron", None),
                        "timezone": getattr(stored, "timezone", None),
                        "day_or": getattr(stored, "day_or", None),
                        "slug": row.slug,
                        "max_scheduled_runs": row.max_scheduled_runs,
                    },
                }

        async def _apply_active_flip(active: bool) -> dict:
            # One explicit bounded transaction flipping the ONE exact
            # schedule ID with the exact pinned models-layer
            # ``update_deployment_schedule`` and a typed
            # ``DeploymentScheduleUpdate``. The submitted update-value
            # fields are the exact pinned dump of the action — at the
            # pinned SHA ``active`` plus the action's non-None empty
            # ``parameters`` default (the remaining fields are
            # None-optional and dropped, and ``replaces`` is excluded
            # outright). The pinned function updates fields only; the
            # API handler's additional future-run deletion is
            # explicitly NOT invoked here (outside this slice's
            # evidence). The flag and the stored ``parameters`` value
            # are then read back exactly, through a fresh session,
            # before any further cycle.
            state_before = await _read_schedule_state()
            async with db.session_context(begin_transaction=True) as session:
                update = DeploymentScheduleUpdate(active=active)
                update_fields = list(
                    update.model_dump(
                        exclude_none=True, exclude={"replaces"}
                    )
                )
                assert update_fields == list(
                    ROLLBACK_MODEL_UPDATE_FIELDS
                ), update_fields
                updated = await deployment_models.update_deployment_schedule(
                    session=session,
                    deployment_id=deployment_id,
                    schedule=update,
                    deployment_schedule_id=schedule_id,
                )
                await session.commit()
            state_after = await _read_schedule_state()
            # The action's empty ``parameters`` default rides along in
            # the submitted UPDATE values, so the stored value must
            # have stayed value-identical (empty) across the
            # transition. Recorded as a boolean only — the stored
            # mapping itself is never emitted.
            parameters_value_identical = (
                state_after["parameters"] == state_before["parameters"]
                and not state_after["parameters"]
            )
            return {
                "fields": update_fields,
                "updated": bool(updated),
                "active_read_back": state_after["active"],
                "parameters_value_identical": parameters_value_identical,
                "shape_after": state_after["shape"],
            }

        # -- initial read-back: the one schedule starts active --
        state_initial = await _read_schedule_state()
        payload["active_flag_initial"] = state_initial["active"]
        assert state_initial["active"] is True, payload["active_flag_initial"]
        fixture_shape = state_initial["shape"]

        # -- stage one: the pinned deactivation, in one explicit
        # bounded transaction, read back False before any cycle runs --
        deactivation = await _apply_active_flip(active=False)
        payload["deactivation"] = {
            "fields": deactivation["fields"],
            "updated": deactivation["updated"],
            "parameters_value_identical": deactivation[
                "parameters_value_identical"
            ],
        }
        payload["active_flag_after_deactivation"] = deactivation[
            "active_read_back"
        ]
        assert deactivation["updated"] is True, payload["deactivation"]
        assert deactivation["active_read_back"] is False, payload
        assert (
            deactivation["parameters_value_identical"] is True
        ), payload["deactivation"]
        counts_after_deactivation = sqlite_read_only_counts(db_path)
        payload["counts_after_deactivation"] = counts_after_deactivation
        assert counts_after_deactivation == (
            EXPECTED_COUNTS_STOP_RESUME_AFTER_DEACTIVATION
        ), counts_after_deactivation

        async with Docket(url="memory://") as docket:
            docket.register_collection = _prohibited(
                "Docket.register_collection"
            )
            seeded = sorted(docket.tasks)
            payload["docket_builtin_tasks"] = seeded
            assert seeded == list(DOCKET_BUILTIN_TASKS), seeded
            docket.tasks.clear()
            await _maybe_await(docket.register(schedule_deployments))
            registry_after = sorted(docket.tasks)
            payload["docket_registry_after"] = registry_after
            assert registry_after == [SCHEDULER_TASK_NAME], registry_after
            assert docket.tasks[SCHEDULER_TASK_NAME] is schedule_deployments, (
                "the Docket registry must map the task name to the exact raw "
                "pinned scheduler function"
            )

            # -- inactive-stage bounded cycle: the scheduler genuinely
            # runs once and materializes nothing --
            cycle_inactive = payload["cycle_inactive"] = {}
            queued_key_one = await cycles.queue_one_cycle(
                docket, schedule_deployments, cycle_inactive
            )
            snapshot_one = datetime.now(UTC)
            cycle_inactive["snapshot_utc"] = snapshot_one.isoformat()
            starts_before_one = len(cycles.scheduler_starts)
            resumes_before_one = len(cycles.scheduler_resumes)
            await cycles.run_bounded_cycle(
                docket,
                cycle_inactive,
                queued_key_one,
                "v3-07b-stop-resume-scheduler-invocation-observer",
            )
            cycles.record_cycle_evidence(
                cycle_inactive, starts_before_one, resumes_before_one
            )

            counts_after_inactive = sqlite_read_only_counts(db_path)
            payload["counts_after_inactive_cycle"] = counts_after_inactive
            assert counts_after_inactive == (
                EXPECTED_COUNTS_STOP_RESUME_AFTER_INACTIVE_CYCLE
            ), counts_after_inactive
            async with db.session_context() as session:
                runs_inactive = (
                    (await session.execute(select(flow_run_model)))
                    .scalars()
                    .all()
                )
            attributed_inactive = [
                run
                for run in runs_inactive
                if _created_by_fields(run.created_by)["id"] == str(schedule_id)
            ]
            payload["flow_run_rows_after_inactive_cycle"] = len(runs_inactive)
            payload["schedule_attributed_rows_after_inactive_cycle"] = len(
                attributed_inactive
            )
            assert len(runs_inactive) == 0, len(runs_inactive)
            assert len(attributed_inactive) == 0, len(attributed_inactive)

            # -- stage two: the separate explicit bounded reactivation
            # of the SAME schedule ID, read back True --
            reactivation = await _apply_active_flip(active=True)
            payload["reactivation"] = {
                "fields": reactivation["fields"],
                "updated": reactivation["updated"],
                "parameters_value_identical": reactivation[
                    "parameters_value_identical"
                ],
            }
            payload["active_flag_after_reactivation"] = reactivation[
                "active_read_back"
            ]
            assert reactivation["updated"] is True, payload["reactivation"]
            assert reactivation["active_read_back"] is True, payload
            assert (
                reactivation["parameters_value_identical"] is True
            ), payload["reactivation"]
            # The eligible schedule shape is byte-for-byte the fixture's
            # shape after both flips: same cron, timezone, day_or, slug,
            # and max_scheduled_runs. Recorded as one boolean only.
            payload["schedule_shape_after_reactivation_matches_fixture"] = (
                reactivation["shape_after"] == fixture_shape
            )
            assert (
                payload["schedule_shape_after_reactivation_matches_fixture"]
                is True
            ), payload
            counts_after_reactivation = sqlite_read_only_counts(db_path)
            payload["counts_after_reactivation"] = counts_after_reactivation
            assert counts_after_reactivation == (
                EXPECTED_COUNTS_STOP_RESUME_AFTER_REACTIVATION
            ), counts_after_reactivation

            # -- resumed bounded cycle: exactly one fresh row, attributed
            # to the same schedule ID --
            cycle_resumed = payload["cycle_resumed"] = {}
            queued_key_two = await cycles.queue_one_cycle(
                docket, schedule_deployments, cycle_resumed
            )
            assert str(queued_key_two) != str(queued_key_one), (
                payload["cycle_inactive"]["queued_key"],
                payload["cycle_resumed"]["queued_key"],
            )
            cycle_resumed["queued_key_distinct"] = True
            snapshot_two = datetime.now(UTC)
            cycle_resumed["snapshot_utc"] = snapshot_two.isoformat()
            starts_before_two = len(cycles.scheduler_starts)
            resumes_before_two = len(cycles.scheduler_resumes)
            await cycles.run_bounded_cycle(
                docket,
                cycle_resumed,
                queued_key_two,
                "v3-07b-stop-resume-scheduler-invocation-observer",
            )
            cycles.record_cycle_evidence(
                cycle_resumed, starts_before_two, resumes_before_two
            )

            payload["scheduler_starts"] = len(cycles.scheduler_starts)
            payload["scheduler_resumes"] = len(cycles.scheduler_resumes)
            payload["scheduler_invocations"] = len(cycles.scheduler_starts)
            assert len(cycles.scheduler_starts) == 2, len(
                cycles.scheduler_starts
            )

            # Bounded post-close successor observation from the exact
            # retained handles alone (no process or port sweep): the
            # second worker context is closed, both keys were struck,
            # automatic Perpetual reseeding is disabled, and any
            # recurrence interval is pinned to 3600 s — a third
            # invocation or a further run row inside this window would
            # falsify the successor claim.
            successor_deadline = time.monotonic() + SUCCESSOR_WINDOW_SECONDS
            while time.monotonic() < successor_deadline:
                await asyncio.sleep(0.25)
            counts_after_resumed = sqlite_read_only_counts(db_path)
            payload["successor_check"] = {
                "window_seconds": SUCCESSOR_WINDOW_SECONDS,
                "scheduler_invocations": len(cycles.scheduler_starts),
                "flow_run_rows": counts_after_resumed["flow_run"],
            }
            assert len(cycles.scheduler_starts) == 2, len(
                cycles.scheduler_starts
            )
            payload["counts_after_resumed_cycle"] = counts_after_resumed
            assert counts_after_resumed == (
                EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE
            ), counts_after_resumed
            payload["docket_registry_final"] = sorted(docket.tasks)
            assert payload["docket_registry_final"] == [SCHEDULER_TASK_NAME]
        payload["docket_closed"] = True

        async with db.session_context() as session:
            runs_final = (
                (await session.execute(select(flow_run_model)))
                .scalars()
                .all()
            )
        assert len(runs_final) == 1, (
            "expected exactly one flow run after the resumed cycle; "
            f"found {len(runs_final)}"
        )
        run = runs_final[0]
        created_by = _created_by_fields(run.created_by)
        state_type = _state_type_name(run.state_type)
        resumed_frozen = {
            "flow_run_id": str(run.id),
            "deployment_id": str(run.deployment_id),
            "schedule_id": created_by["id"],
            "state_type": state_type,
            "scheduled_time_utc": _normalize_utc_datetime(
                run.expected_start_time
            ).isoformat(),
            # Optional diagnostic evidence only — not part of the
            # acceptance contract (same rule as the 05E3 probe).
            "next_scheduled_start_time_utc": (
                None
                if run.next_scheduled_start_time is None
                else _normalize_utc_datetime(
                    run.next_scheduled_start_time
                ).isoformat()
            ),
            "auto_scheduled": bool(run.auto_scheduled),
        }
        payload["resumed_run"] = resumed_frozen
        assert state_type == "SCHEDULED", state_type
        assert str(run.deployment_id) == str(deployment_id), run.deployment_id
        created_by_expected = {"type": "SCHEDULE", "id": str(schedule_id)}
        assert created_by == created_by_expected, created_by
        assert resumed_frozen["schedule_id"] == str(schedule_id), resumed_frozen
        assert run.auto_scheduled is True, run.auto_scheduled
        # The fresh row lies inside the resumed cycle's dynamic window:
        # the paired proof that an eligible time window existed under
        # the identical settings and schedule shape.
        scheduled_two = datetime.fromisoformat(
            resumed_frozen["scheduled_time_utc"]
        )
        assert snapshot_two < scheduled_two, (snapshot_two, scheduled_two)
        assert scheduled_two <= snapshot_two + timedelta(
            seconds=SCHEDULED_TIME_WINDOW_SECONDS
        ), (snapshot_two, scheduled_two)
        cycle_resumed["scheduled_time_bounds_ok"] = True
        payload["scheduled_runs"] = [
            {field: resumed_frozen[field] for field in ROLLBACK_READER_ROW_FIELDS}
        ]

        await engine.dispose()
        engine_disposed = True

        # The constructor trap held for both worker windows: Prefect's
        # server events client was never instantiated.
        payload["events_client_instantiations"] = len(
            events_client_instantiations
        )
        assert payload["events_client_instantiations"] == 0

        payload["forbidden_modules_present"] = sorted(
            name for name in FORBIDDEN_MODULES if name in sys.modules
        )
        assert payload["forbidden_modules_present"] == []
    finally:
        if not engine_disposed:
            await engine.dispose()
            engine_disposed = True
        payload["engine_disposed"] = engine_disposed


def _reap_after_kill(handle: subprocess.Popen) -> None:
    """Bounded kill-reap of one exact child handle; never unbounded.

    The second ``communicate`` carries a finite timeout; if the exact
    handle is still not reaped after it, the failure is reported
    (poll() is None) instead of waiting without bound.
    """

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


def _run_reader_phase(
    payload: dict, db_path: Path, reader_cwd: Path, secret: str
) -> None:
    """Start, read, and reap the single fresh read-only reader child.

    The reader is spawned only after every worker, task, Docket, DB,
    and loop resource of the probe has closed; the probe (its exact
    parent) retains and reaps this one handle, and no other child
    process exists anywhere in the scenario.
    """

    counts_before = sqlite_read_only_counts(db_path)
    payload["counts_before_reader"] = counts_before
    # The second explicit allowlist boundary: the reader child receives
    # only the structural names, with HOME/TMPDIR redirected to its own
    # temporary cwd — nothing else is inherited.
    environment = minimal_child_environment(home=reader_cwd, tmpdir=reader_cwd)
    child = subprocess.Popen(
        [
            sys.executable,
            str(_SOURCE_PATH),
            "reader",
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
        stdout, stderr = child.communicate(timeout=READER_DEADLINE_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        _reap_after_kill(child)
        raise
    payload["reader_returncode"] = child.returncode
    payload["reader_reaped"] = child.poll() is not None
    assert child.returncode == 0, "reader child failed: " + stdout + stderr
    reader_meta = _parse_result_line(stdout, READER_META_MARK)
    reader_record = _parse_result_line(stdout, READER_RESULT_MARK)
    payload["reader_meta"] = reader_meta
    payload["reader_record"] = reader_record
    assert reader_meta["network_violations"] == [], reader_meta
    assert set(reader_record) == {
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
    }, reader_record
    counts_after = sqlite_read_only_counts(db_path)
    payload["counts_after_reader"] = counts_after
    assert counts_after == counts_before, (counts_before, counts_after)


def _run_safe_output_reader_phase(
    payload: dict,
    db_path: Path,
    reader_cwd: Path,
    secret: str,
    *,
    mode: str,
    meta_mark: str,
    result_mark: str,
    failure_label: str,
) -> None:
    """Start, read, and reap the single read-only safe-output reader child.

    The reader is spawned only after every worker, task, Docket, DB,
    and loop resource of the probe has closed; the probe (its exact
    parent) retains and reaps this one handle, and no other
    child process exists anywhere in the scenario. The reader opens
    the exact store through a read-only SQLite URI only and returns
    only the fixed allow-listed safe fields; the exact row observation
    taken before the read must equal the reader's rows on every
    shared field, and the store counts must be identical before and
    after the read — proving no row was removed or changed by the
    read. The V3-07A rollback and V3-07B stop-and-resume scenarios
    share this phase verbatim, parameterized only by the child mode,
    the result marks, and the fixed failure label.
    """

    counts_before = sqlite_read_only_counts(db_path)
    payload["counts_before_reader"] = counts_before
    rows_before = [
        {field: row[field] for field in ROLLBACK_READER_ROW_FIELDS}
        for row in payload["scheduled_runs"]
    ]
    # The third explicit allowlist boundary of this scenario: the
    # reader child receives only the structural names, with
    # HOME/TMPDIR redirected to its own temporary cwd — nothing else
    # is inherited.
    environment = minimal_child_environment(home=reader_cwd, tmpdir=reader_cwd)
    child = subprocess.Popen(
        [
            sys.executable,
            str(_SOURCE_PATH),
            mode,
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
        # full pipe; under the safe-output discipline they are
        # never surfaced — only parsed for the fixed result marks.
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
        f"{failure_label} child failed with returncode "
        f"{child.returncode}; the reader's own safe error record "
        "carries only its fixed stage label and exception class"
    )
    reader_meta = _parse_result_line(stdout, meta_mark)
    reader_record = _parse_result_line(stdout, result_mark)
    payload["reader_meta"] = reader_meta
    payload["reader_record"] = reader_record
    assert reader_meta["network_clean"] is True, reader_meta
    assert set(reader_record) == {"rows", "counts"}, reader_record
    assert set(reader_record["counts"]) == set(ROLLBACK_READER_COUNT_FIELDS), (
        reader_record
    )
    for row in reader_record["rows"]:
        assert set(row) == set(ROLLBACK_READER_ROW_FIELDS), row
    assert reader_record["rows"] == rows_before, (
        reader_record["rows"],
        rows_before,
    )
    counts_after = sqlite_read_only_counts(db_path)
    payload["counts_after_reader"] = counts_after
    assert counts_after == counts_before, (counts_before, counts_after)


def _enter_probe_boundary(
    payload: dict,
    state_root: Path,
    db_path: Path,
    *,
    safe_output: bool = False,
) -> None:
    """Apply the exact 05E3 child boundary inside the calling process.

    The child's own environment boundary (the third of the scenario's
    explicit allowlist boundaries): assert the inherited environment
    carries no credential-like entry (names only in any failure;
    values are never recorded), clear everything outside the
    structural allowlist, scrub any ``PREFECT_*`` remnant, apply the
    exact pin set, and enter the empty isolated cwd — all before the
    first Prefect import. The 05E3 probe and the V3-07A rollback probe
    share this verbatim so both children expose the identical boundary
    behavior; the rollback probe additionally passes
    ``safe_output=True`` so its recorded boundary evidence is
    allowlisted NAMES and booleans only — the pin NAMES plus the
    boolean that the exact pin contract held, instead of the pin
    values — and no environment value or filesystem path is ever
    recorded.
    """

    inherited_names = sorted(os.environ)
    assert_no_credential_like_environment(dict(os.environ))
    cleared = sorted(
        name
        for name in os.environ
        if name not in CHILD_ENV_ALLOWLIST_NAMES
    )
    for name in cleared:
        del os.environ[name]
    scrubbed = sorted(
        name for name in os.environ if name.startswith("PREFECT_")
    )
    for name in scrubbed:
        del os.environ[name]
    payload["inherited_env_names"] = inherited_names
    payload["cleared_env_names"] = cleared
    payload["scrubbed_prefect_vars"] = scrubbed
    pins = probe_env_pins(state_root, db_path)
    os.environ.update(pins)
    if safe_output:
        # Rollback safe-output mode: the pin contract is verified here,
        # against the environment that actually resulted, and reduced
        # to the approved NAMES plus one boolean — the path-bearing pin
        # values stay inside this process and are never recorded.
        payload["env_pin_names"] = sorted(pins)
        payload["env_pins_held"] = all(
            os.environ.get(name) == value for name, value in pins.items()
        )
    else:
        payload["env_pins"] = dict(sorted(pins.items()))
    isolated_cwd = state_root / "run-cwd"
    os.chdir(isolated_cwd)
    payload["cwd_isolated"] = (
        os.path.normcase(os.getcwd())
        == os.path.normcase(str(isolated_cwd))
    )
    assert payload["cwd_isolated"] is True


def run_probe(state_root_argument: str, secret: str) -> int:
    """The one test-owned scheduler-probe child (see module docstring)."""

    state_root = Path(state_root_argument).resolve()
    db_path = state_root / "prefect.db"
    guard = FailClosedNetworkGuard()
    guard.install()
    payload = {
        "role": "probe",
        "platform": sys.platform,
        # Interpreter identity: the parent asserts this equals its own
        # ``sys.version``, so a loader-path mismatch that made this
        # child run a different CPython core than the parent (and then
        # die natively at the first Prefect import) cannot pass.
        "python": sys.version,
    }
    exit_code = 0
    try:
        _enter_probe_boundary(payload, state_root, db_path)
        _run_probe_async_phase(payload, db_path)
        _run_reader_phase(
            payload, db_path, state_root / "reader-cwd", secret
        )
        stragglers = [
            thread.name
            for thread in threading.enumerate()
            if thread is not threading.main_thread() and not thread.daemon
        ]
        payload["non_daemon_stragglers"] = stragglers
        assert stragglers == [], stragglers
    except SystemExit:
        raise
    except BaseException:
        payload["exit_code"] = 1
        payload["error"] = traceback.format_exc()
        exit_code = 1
    payload["network_violations"] = list(guard.violations)
    _emit(PROBE_RESULT_MARK, payload, secret)
    return exit_code


def run_rollback_probe(state_root_argument: str, secret: str) -> int:
    """The one test-owned V3-07A rollback-probe child (module docstring)."""

    state_root = Path(state_root_argument).resolve()
    db_path = state_root / "prefect.db"
    guard = FailClosedNetworkGuard()
    guard.install()
    payload = {
        "role": "rollback-probe",
        "platform": sys.platform,
        # Interpreter identity: the same fail-closed guard as the 05E3
        # probe — the parent asserts equality with its own
        # ``sys.version``.
        "python": sys.version,
    }
    exit_code = 0
    # Fixed stage labels for the safe-output failure record: a failure
    # reports only its stage and the safe exception class — never a
    # traceback, exception message, environment value, path, business
    # payload, or child stream.
    stage = "boundary"
    try:
        _enter_probe_boundary(payload, state_root, db_path, safe_output=True)
        stage = "scenario"
        _run_probe_async_phase(payload, db_path, _rollback_async)
        stage = "reader"
        _run_safe_output_reader_phase(
            payload,
            db_path,
            state_root / "reader-cwd",
            secret,
            mode="reader-rollback",
            meta_mark=ROLLBACK_READER_META_MARK,
            result_mark=ROLLBACK_READER_RESULT_MARK,
            failure_label="rollback reader",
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
    _emit(ROLLBACK_PROBE_RESULT_MARK, payload, secret)
    return exit_code


def run_stop_resume_probe(state_root_argument: str, secret: str) -> int:
    """The one test-owned V3-07B stop-and-resume probe child (docstring)."""

    state_root = Path(state_root_argument).resolve()
    db_path = state_root / "prefect.db"
    guard = FailClosedNetworkGuard()
    guard.install()
    payload = {
        "role": "stop-resume-probe",
        "platform": sys.platform,
        # Interpreter identity: the same fail-closed guard as the 05E3
        # probe — the parent asserts equality with its own
        # ``sys.version``.
        "python": sys.version,
    }
    exit_code = 0
    # Fixed stage labels for the safe-output failure record: a failure
    # reports only its stage and the safe exception class — never a
    # traceback, exception message, environment value, path, business
    # payload, or child stream.
    stage = "boundary"
    try:
        _enter_probe_boundary(payload, state_root, db_path, safe_output=True)
        stage = "scenario"
        _run_probe_async_phase(payload, db_path, _stop_resume_async)
        stage = "reader"
        _run_safe_output_reader_phase(
            payload,
            db_path,
            state_root / "reader-cwd",
            secret,
            mode="reader-stop-resume",
            meta_mark=STOP_RESUME_READER_META_MARK,
            result_mark=STOP_RESUME_READER_RESULT_MARK,
            failure_label="stop-resume reader",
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
    _emit(STOP_RESUME_PROBE_RESULT_MARK, payload, secret)
    return exit_code


def run_reader(db_path_argument: str, secret: str) -> int:
    """The single bounded read-only reader child (stdlib only)."""

    guard = FailClosedNetworkGuard()
    guard.install()
    inherited_names = sorted(os.environ)
    assert_no_credential_like_environment(dict(os.environ))
    for name in list(os.environ):
        if name not in CHILD_ENV_ALLOWLIST_NAMES:
            del os.environ[name]
    meta = {
        "role": "reader",
        "cwd": os.getcwd(),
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
                "SELECT id, deployment_id, state_type, expected_start_time"
                " FROM flow_run"
            ).fetchall()
        finally:
            connection.close()
        if len(rows) != 1:
            raise ValueError(
                f"expected exactly one flow run; found {len(rows)}"
            )
        flow_run_id, deployment_id, state_type, expected_start = rows[0]
        scheduled = datetime.fromisoformat(str(expected_start))
        if scheduled.utcoffset() is None:
            # The pinned store persists UTC timestamps; normalize the
            # stored UTC value without interpreting any other zone.
            scheduled = scheduled.replace(tzinfo=UTC)
        else:
            scheduled = scheduled.astimezone(UTC)
        record = {
            "flow_run_id": str(flow_run_id),
            "deployment_id": str(deployment_id),
            "state_type": str(state_type),
            "scheduled_time_utc": scheduled.isoformat(),
        }
    except SystemExit:
        raise
    except BaseException:
        meta["error"] = traceback.format_exc()
        exit_code = 1
    meta["network_violations"] = list(guard.violations)
    _emit(READER_META_MARK, meta, secret)
    if record is not None:
        _emit(READER_RESULT_MARK, record, secret)
    return exit_code


def _run_safe_output_schedule_reader(
    db_path_argument: str,
    secret: str,
    *,
    role: str,
    meta_mark: str,
    result_mark: str,
    expected_flow_run_rows: int,
    stage_label: str,
) -> int:
    """The shared bounded read-only schedule-reader child (stdlib only).

    Safe-output metadata only: the role name, the cwd-isolation
    boolean (checked internally against this reader's own redirected
    HOME/TMPDIR — the path itself is never emitted), the allowlisted
    environment NAMES, a boolean clean-network flag, and the
    interpreter version. A failure records only a fixed stage label
    and the safe exception class. The V3-07A rollback and V3-07B
    stop-and-resume readers share this core verbatim, parameterized
    only by the role, the result marks, the expected row count, and
    the fixed stage label.
    """

    guard = FailClosedNetworkGuard()
    guard.install()
    inherited_names = sorted(os.environ)
    assert_no_credential_like_environment(dict(os.environ))
    for name in list(os.environ):
        if name not in CHILD_ENV_ALLOWLIST_NAMES:
            del os.environ[name]
    redirected = {
        os.path.normcase(os.environ[name])
        for name in ("HOME", "TMPDIR")
        if name in os.environ
    }
    meta = {
        "role": role,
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
                "SELECT id, deployment_id, state_type, expected_start_time,"
                " created_by FROM flow_run"
            ).fetchall()
            counts = {
                table: int(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table}"
                    ).fetchone()[0]
                )
                for table in ROLLBACK_READER_COUNT_FIELDS
            }
        finally:
            connection.close()
        if len(rows) != expected_flow_run_rows:
            raise ValueError(
                f"expected exactly {expected_flow_run_rows} flow runs;"
                f" found {len(rows)}"
            )
        if counts != {"flow_run": expected_flow_run_rows, "task_run": 0}:
            raise ValueError(f"unexpected store counts: {counts!r}")
        parsed: list[dict] = []
        for (
            flow_run_id,
            deployment_id,
            state_type,
            expected_start,
            created_by_text,
        ) in rows:
            created_by_raw = (
                json.loads(created_by_text)
                if isinstance(created_by_text, str)
                else created_by_text
            )
            # Schedule attribution only: the fixed allow-listed origin
            # fields ``type`` and ``id`` — never the serializer's
            # ``display_value`` or any other field.
            created_by = (
                None
                if created_by_raw is None
                else {
                    "type": created_by_raw.get("type"),
                    "id": created_by_raw.get("id"),
                }
            )
            if created_by is None or created_by["type"] != "SCHEDULE":
                raise ValueError(
                    "flow run carries no SCHEDULE origin attribution"
                )
            scheduled = datetime.fromisoformat(str(expected_start))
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
                    "schedule_id": str(created_by["id"]),
                    "state_type": str(state_type),
                    "scheduled_time_utc": scheduled.isoformat(),
                }
            )
        record = {
            "rows": sorted(
                parsed,
                key=lambda row: (
                    row["scheduled_time_utc"],
                    row["flow_run_id"],
                ),
            ),
            "counts": dict(sorted(counts.items())),
        }
    except SystemExit:
        raise
    except BaseException as exception:
        # Safe-output failure record: a fixed stage label and the safe
        # exception class only — never a traceback, exception message,
        # environment value, path, or business payload.
        meta["error"] = {
            "stage": stage_label,
            "exception_class": type(exception).__name__,
        }
        exit_code = 1
    meta["network_clean"] = not guard.violations
    _emit(meta_mark, meta, secret)
    if record is not None:
        _emit(result_mark, record, secret)
    return exit_code


def run_rollback_reader(db_path_argument: str, secret: str) -> int:
    """The single bounded read-only rollback reader child (stdlib only)."""

    return _run_safe_output_schedule_reader(
        db_path_argument,
        secret,
        role="rollback-reader",
        meta_mark=ROLLBACK_READER_META_MARK,
        result_mark=ROLLBACK_READER_RESULT_MARK,
        expected_flow_run_rows=2,
        stage_label="rollback-reader-read",
    )


def run_stop_resume_reader(db_path_argument: str, secret: str) -> int:
    """The single bounded read-only stop-and-resume reader child (stdlib).

    The exact reader discipline of the rollback reader for the
    V3-07B scenario's exactly one expected schedule-attributed row.
    """

    return _run_safe_output_schedule_reader(
        db_path_argument,
        secret,
        role="stop-resume-reader",
        meta_mark=STOP_RESUME_READER_META_MARK,
        result_mark=STOP_RESUME_READER_RESULT_MARK,
        expected_flow_run_rows=1,
        stage_label="stop-resume-reader-read",
    )


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[1] == "probe":
        return run_probe(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "reader":
        return run_reader(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "rollback":
        return run_rollback_probe(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "reader-rollback":
        return run_rollback_reader(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "stop-resume":
        return run_stop_resume_probe(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "reader-stop-resume":
        return run_stop_resume_reader(argv[2], argv[3])
    print(
        "usage: v3_05e3_prefect_scheduler_probe.py"
        " probe|reader|rollback|reader-rollback"
        "|stop-resume|reader-stop-resume"
        " <argument> <secret>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
