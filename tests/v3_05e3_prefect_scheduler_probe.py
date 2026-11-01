"""Isolated V3-05E3 child programs: scheduler probe and read-only reader.

Test-only harness of the active 2026-11-01 Linux-only amendment of
``docs/architecture/2026-10-28-v3-05e3-prefect-background-scheduler-adr.md``.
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


def _run_probe_async_phase(payload: dict, db_path: Path) -> None:
    """Drive the async scenario on one retained, provably closed loop.

    A retained ``asyncio.Runner`` owns the loop for the whole phase;
    the ``finally`` cancels anything still pending on that exact loop
    within a bounded window, closes the runner (async-generator and
    executor shutdown included), and only then records — and asserts —
    ``loop.is_closed()``: the evidence never asserts closure without
    the proof.
    """

    runner = asyncio.Runner()
    loop = runner.get_loop()
    cancelled = 0
    try:
        runner.run(_probe_async(payload, db_path))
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
        # The child's own environment boundary (the third of the
        # scenario's explicit allowlist boundaries): assert the
        # inherited environment carries no credential-like entry
        # (names only in any failure; values are never recorded),
        # clear everything outside the structural allowlist, scrub any
        # ``PREFECT_*`` remnant, and only then apply the pins — all
        # before the first Prefect import.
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
        payload["env_pins"] = dict(sorted(pins.items()))
        isolated_cwd = state_root / "run-cwd"
        os.chdir(isolated_cwd)
        payload["cwd_isolated"] = (
            os.path.normcase(os.getcwd())
            == os.path.normcase(str(isolated_cwd))
        )
        assert payload["cwd_isolated"] is True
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


def main(argv: list[str]) -> int:
    if len(argv) >= 4 and argv[1] == "probe":
        return run_probe(argv[2], argv[3])
    if len(argv) >= 4 and argv[1] == "reader":
        return run_reader(argv[2], argv[3])
    print(
        "usage: v3_05e3_prefect_scheduler_probe.py"
        " probe|reader <argument> <secret>",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
