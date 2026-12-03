"""V3-05E3 fixture-only Prefect background-scheduler characterization.

Implements the active 2026-11-01 Linux-only amendment of
``docs/architecture/2026-10-28-v3-05e3-prefect-background-scheduler-adr.md``:
one bounded characterization proving only that a single pinned UTC cron
schedule yields exactly one persisted future ``SCHEDULED`` flow run
materialized by Prefect's own
``prefect.server.services.scheduler.schedule_deployments`` function,
executed autonomously exactly once as the only Docket-registered task
of exactly one in-process, test-owned
``Worker(concurrency=1, schedule_automatic_tasks=False)`` bounded by one
retained ``run_at_most({key: 1})`` task on ``Docket(url="memory://")``,
with no Prefect API server or endpoint, no event client, no broad
``background_worker`` or other service, no flow/task execution, and no
Agent or Gateway port.

The scenario runs the probe in its own isolated child process (the
test-only harness ``tests/v3_05e3_prefect_scheduler_probe.py``) with a
fresh OS temporary root outside the checkout, an empty isolated cwd
inside it, an explicit minimal allowlisted environment at every process
boundary (``PATH``/``LANG``/``LC_ALL`` plus the interpreter's own
dynamic-loader path ``LD_LIBRARY_PATH`` when present, bytecode writing
off, ``HOME``/``TMPDIR`` redirected to each temp root/cwd — every other
inherited name, credentials included, refused and cleared before the
first Prefect import, with no environment value ever rendered, and the
loader path passed through so each child loads the same CPython shared
core as its parent, asserted as ``sys.version`` equality at both child
boundaries because a child that silently loaded a different core dies
with ``SIGSEGV`` before any Python evidence can exist), only
the required settings pinned (temp home/profiles, explicit temp SQLite
store, analytics/UI off, the seven scheduler controls including
``PT0S``/``PT5M`` and the 3600 s loop interval), a read-only fresh
reader child, a fail-closed guard against every external network
connection and every network listener (the OS-internal event-loop
``socketpair()`` is allowed with no CPython callsite, identity, or
profiler assertion; the scheduler's invocation is counted by a
code-object-scoped PEP 669 monitoring observer — local ``PY_START``
events on exactly the raw function's code object, with its await
resumes recorded via ``PY_RESUME`` and never counted as invocations —
that inspects nothing else), and exact
retained teardown handles — a retained event loop proven closed —
removed within finite monotonic bounds. No production ``data/``, DB,
credential, cron, trading, Agent, or Gateway surface is ever touched.

The module is Linux-only: on every other platform it skips at module
level — before any Prefect import, environment mutation, file
creation, subprocess, or other Prefect side effect — using only
``sys.platform`` and standard-library/pytest imports. The
Prefect-dependent scenario additionally skips from installed
distribution metadata alone (no Prefect import) when the optional
``v3-prefect-poc`` extra or its pinned window
(``prefect==3.8.8`` with ``fastapi>=0.139,<0.155``,
``sqlalchemy==2.0.44``, and ``pydocket==0.27.1``) is absent; the
static boundary tests run everywhere the module itself runs.

Claim discipline: this characterization claims only the single
scheduler materialization fact above. No schedule cadence, loop timing,
recovery, readiness, production, or semantic ``GREEN`` claim is made or
implied; the materialized row is operational Prefect state only and
never a DomainJob, candidate, checkpoint, approval, trade, execution
result, or semantic outcome. Windows skips are not Linux runtime
evidence.

The module additionally carries the separate V3-07A fixture-only
rollback scenario of
``docs/architecture/2026-12-03-v3-07a-sidecar-schedule-rollback-fixture-adr.md``
(``test_pinned_model_schedule_active_transition_rolls_back_attribution``):
a second isolated child scenario of the same harness with the exact
same isolation, network-denial, credential-scrub, resource-ownership,
cleanup, and source-import guards plus a rollback-specific
safe-output mode (only allowlisted environment NAMES, booleans — the
pin contract held, API URL unset, DB URL the expected temp SQLite
URL, cwd isolated — the interpreter version, fixed stage labels, and
safe exception classes reach any output surface; never an environment
value, filesystem path, traceback, raw child stream, business
payload, or logs), one synthetic flow/deployment with two same-shape
UTC cron schedules (target initially active, equivalent control
initially inactive), two bounded
``Worker(concurrency=1, schedule_automatic_tasks=False)`` /
``run_at_most({key: 1})`` scheduler cycles around one explicit
bounded transaction that calls the pinned models-layer
``update_deployment_schedule`` with a typed
``DeploymentScheduleUpdate`` to deactivate the target and activate the
control (the submitted update-value fields being ``active`` plus the
action's non-None empty ``parameters`` default, with the stored
``parameters`` value proven identical-empty before and after —
recorded as a boolean only), and a fresh read-only reader child
returning only fixed allow-listed safe fields and safe-output
metadata. Its claim discipline is the same: only the
pinned model active-transition observation above — never a cadence,
recovery, readiness, production, or semantic claim — and the API
handler's future-run cleanup is explicitly outside its evidence. The
existing 05E3 scenario above is preserved unchanged.

The module additionally carries the separate V3-07B fixture-only
stop-and-resume scenario of
``docs/architecture/2026-12-03-v3-07b-sidecar-schedule-stop-resume-fixture-adr.md``
(``test_pinned_model_schedule_stop_and_resume_same_schedule_id``):
a third isolated child scenario of the same harness with the exact
same isolation, network-denial, credential-scrub, resource-ownership,
cleanup, source-import, no-delete, and no-API guards plus the same
safe-output mode, against one synthetic flow/deployment carrying ONE
fixed UTC cron schedule and no other schedule of any kind. The pinned
models-layer ``update_deployment_schedule`` first flips that exact
schedule ID from active to inactive with a typed
``DeploymentScheduleUpdate(active=False)`` inside one explicit
bounded transaction (read back ``False``); one bounded
``Worker(concurrency=1, schedule_automatic_tasks=False)`` /
``run_at_most({key: 1})`` scheduler cycle that genuinely enters the
raw function once then materializes no flow-run row at all (no new
row, no row attributed to this schedule, zero task-run rows). A
separate explicit bounded transaction reactivates the SAME schedule
ID with a typed ``DeploymentScheduleUpdate(active=True)`` (read back
``True``), and the identical bounded cycle under the same settings
and the same eligible schedule shape materializes exactly one fresh
future ``SCHEDULED`` row attributed to that same schedule ID
(``created_by`` type ``SCHEDULE``, ``auto_scheduled`` true), observed
independently by this parent and by a fresh read-only reader child
returning only the fixed allow-listed safe fields. The paired stage
counts and snapshots exclude deduplication, exhausted scheduler
quota, and an absent eligible time window as explanations for the
inactive-stage zero. Its claim discipline is the same: only that
no-new-schedule-originated-row-while-inactive and
one-new-row-after-reactivation observation in these two comparable
bounded cycles — never cancellation of existing scheduled or running
tasks, replay, backfill, production recovery, sidecar migration or
rollout, or any cadence, readiness, or semantic claim. The existing
05E3 and V3-07A scenarios above are preserved unchanged.

The module additionally carries the separate V3-07C fixture-only
api-boundary scenario of
``docs/architecture/2026-12-03-v3-07c-sidecar-schedule-api-boundary-fixture-adr.md``
(``test_pinned_api_handler_schedule_update_deletes_only_eligible_future_auto_runs``):
a fourth scenario that runs a NEW independent test-owned probe
(``tests/v3_07c_sidecar_schedule_api_boundary_probe.py`` — the frozen
05E3/07A/07B helper is untouched and its capabilities never broadened;
the new child loads it from its exact source path only to reuse its
intact process protections verbatim) under the same safe-output mode
and the same parent guards. The new child builds the smallest
complete synthetic fixture — one flow, one target deployment carrying
the named schedule plus one second schedule, one other deployment
with its own schedule, and six explicit synthetic flow-run rows with
explicit far-future/far-past UTC timestamps — then calls the genuine
in-process API handler
``prefect.server.api.deployments.update_deployment_schedule`` exactly
ONCE with one typed ``DeploymentScheduleUpdate(active=False)`` action
on a fresh temporary SQLite Prefect DB interface (no HTTP, ASGI,
TestClient, or server; no scheduler, Docket, or Worker of any kind;
no clock faking or sleeps). The handler's OWN cleanup call performs
the deletion; the probe and test never call a deletion entry point or
issue DELETE SQL, and the measured predicate is
deployment-scoped — the named schedule's own future auto-scheduled
run AND the second schedule's equivalent run are both deleted, while
the same deployment's manual future row, past auto row, and
AwaitingConcurrencySlot control row survive byte-identically and the
other deployment's eligible row is protected. The typed action's
``active`` commits on the exact named schedule only. A mismatched
deployment/schedule negative boundary is deliberately omitted (it
would need a second handler invocation); three independent observers
(probe child, fresh stdlib read-only reader child, and this parent)
agree on the endpoint state. Its claim discipline is the same: only
that handler-only cleanup observation in this bounded fixture — never
cancellation of already-running work, recovery, D2 dispatch, C6A,
production switching, migration, or any cadence, readiness, or
semantic claim. The existing 05E3, V3-07A, and V3-07B scenarios and
their assertions are preserved unchanged.
"""

import sys

import pytest

if sys.platform != "linux":
    pytest.skip(
        "V3-05E3 Prefect background-scheduler characterization is "
        "Linux-only (2026-11-01 amendment of "
        "docs/architecture/2026-10-28-v3-05e3-prefect-background-"
        "scheduler-adr.md); this platform skips before any Prefect "
        "import or side effect",
        allow_module_level=True,
    )

import ast
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import pickle
import socket
import sqlite3
import subprocess
import tempfile
import time
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarOccurrence,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    project_daily_review_sidecar_continuation,
    sidecar_boundary_for_sequence,
)
from trader.jobs.sidecar_semantic_outcome import (
    DailyReviewSidecarSemanticOutcome,
    SidecarSemanticEvidenceRefs,
    SidecarSemanticOutcome,
    sidecar_semantic_outcome_payload_json,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_DATA_ROOT = PROJECT_ROOT / "data"
PROBE_HELPER_PATH = PROJECT_ROOT / "tests" / "v3_05e3_prefect_scheduler_probe.py"
PROBE_RESULT_MARK = "V3-05E3-PROBE "
#: The result mark of the separate V3-07A rollback-probe child.
ROLLBACK_PROBE_RESULT_MARK = "V3-07A-ROLLBACK-PROBE "
#: The result mark of the separate V3-07B stop-and-resume probe child.
STOP_RESUME_PROBE_RESULT_MARK = "V3-07B-STOP-RESUME-PROBE "
#: The exact source path of the separate V3-07C independent probe (a
#: NEW test-owned child program; the frozen 05E3/07A/07B helper above
#: is never edited and its capabilities are never broadened).
API_BOUNDARY_PROBE_PATH = (
    PROJECT_ROOT / "tests" / "v3_07c_sidecar_schedule_api_boundary_probe.py"
)
#: The result mark of the separate V3-07C api-boundary probe child.
API_BOUNDARY_PROBE_RESULT_MARK = "V3-07C-API-BOUNDARY-PROBE "

#: The caller's cwd at module import: every child owns its own cwd, so
#: no boundary here can leave the process running from the temp root.
_MODULE_IMPORT_CWD = Path.cwd()

#: Sentinel held only inside the fixture objects; no child surface may
#: ever render it (both children refuse to emit a payload containing
#: it, and the parent asserts its absence from every output surface).
FIXTURE_SECRET = "v3-05e3-fixture-secret-1b7d44-not-for-any-surface"

#: The explicit test profile written inside the temporary root: one
#: local profile with no API/database/cloud URL, host, port, or key,
#: pinned as active so profile discovery cannot leave the root.
_TEST_PROFILE_NAME = "v3-05e3-local-probe"
_TEST_PROFILE_FILE_BODY = (
    f'active = "{_TEST_PROFILE_NAME}"\n'
    "\n"
    f"[profiles.{_TEST_PROFILE_NAME}]\n"
    'PREFECT_SERVER_EPHEMERAL_ENABLED = "true"\n'
)
_TEST_PROFILE_FILE_NAME = "profiles.toml"
_ISOLATED_RUN_CWD_DIR_NAME = "run-cwd"
_READER_CWD_DIR_NAME = "reader-cwd"
_DB_FILE_NAME = "prefect.db"

#: The dependency window the scenario may run against — a verbatim
#: mirror of the pinned ``v3-prefect-poc`` extra in ``pyproject.toml``
#: (kept in lockstep by a static test below). ``pydocket`` is part of
#: the window at an exact pin: Prefect 3.8.8 declares
#: ``pydocket>=0.23.1`` with no upper bound, Docket is the autonomous
#: execution substrate of this probe, and the ADR's pre-probe
#: resolution evidence recorded exactly 0.27.1 (whose ``memory://``
#: URL resolves to the in-process BurnerRedis).
POC_REQUIRED_PREFECT_VERSION = "3.8.8"
POC_FASTAPI_MIN_VERSION = "0.139"
POC_FASTAPI_MAX_EXCLUSIVE_VERSION = "0.155"
POC_REQUIRED_SQLALCHEMY_VERSION = "2.0.44"
POC_REQUIRED_PYDOCKET_VERSION = "0.27.1"

_POC_REQUIRED_PREFECT_KEY = (3, 8, 8)
_POC_FASTAPI_MIN_KEY = (0, 139)
_POC_FASTAPI_MAX_EXCLUSIVE_KEY = (0, 155)
_POC_REQUIRED_SQLALCHEMY_KEY = (2, 0, 44)
_POC_REQUIRED_PYDOCKET_KEY = (0, 27, 1)

#: Bounded monotonic deadlines (seconds): the probe child (import,
#: migrations, the 60 s worker deadline, the successor window, and the
#: reader child) and the temporary-root removal retry window.
_PROBE_CHILD_DEADLINE_SECONDS = 300.0
#: The bounded monotonic deadline of the V3-07A rollback probe child:
#: the same import/migration/reader budget as the 05E3 probe plus the
#: second bounded 60 s worker window, the second enqueue, and the
#: model-update transaction between the two cycles.
_ROLLBACK_CHILD_DEADLINE_SECONDS = 420.0
#: The temporary-root directory name of the V3-07A rollback scenario.
_ROLLBACK_STATE_ROOT_DIR_NAME = "v3-07a-rollback-probe-root"
#: The bounded monotonic deadline of the V3-07B stop-and-resume probe
#: child: the same import/migration/reader budget as the 05E3 probe
#: plus the second bounded 60 s worker window, the second enqueue,
#: and the two separate model-update transactions between the cycles.
_STOP_RESUME_CHILD_DEADLINE_SECONDS = 420.0
#: The temporary-root directory name of the V3-07B stop-and-resume
#: scenario.
_STOP_RESUME_STATE_ROOT_DIR_NAME = "v3-07b-stop-resume-probe-root"
#: The bounded monotonic deadline of the V3-07C api-boundary probe
#: child: the same import/migration/reader budget as the 05E3 probe
#: plus the single handler call (this scenario runs no worker window
#: at all — no scheduler, Docket, or Worker of any kind).
_API_BOUNDARY_CHILD_DEADLINE_SECONDS = 300.0
#: The temporary-root directory name of the V3-07C scenario.
_API_BOUNDARY_STATE_ROOT_DIR_NAME = "v3-07c-api-boundary-probe-root"
_CLEANUP_RETRY_SECONDS = 10.0
#: The bounded second-chance reap window after killing the exact probe
#: handle on the timeout path — cleanup waits are never unbounded.
_KILL_REAP_SECONDS = 10.0

#: The bounded monotonic observation window the amendment freezes for
#: the single materialized ``scheduled_time``.
_SCHEDULED_TIME_WINDOW_SECONDS = 120.0

#: Directory names pruned from the repository-tree sentinel traversal
#: BEFORE descent: test-process bookkeeping plus ``data`` — the
#: repository business-state subtree nothing here may ever traverse,
#: list, stat, or open anything inside of.
_TREE_SENTINEL_PRUNED_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".venv-prefect-poc",
    "auto_polymarket_trader.egg-info",
    "data",
}


def _numeric_version_key(version: str) -> tuple[int, ...] | None:
    """Pure dotted-numeric key for one installed distribution version.

    Any part that is not plain digits — a pre-release, dev, local, or
    epoch marker — is outside this key's alphabet and yields ``None``;
    the window decision treats that as NOT compatible, because a
    version that cannot be proven inside the pinned window never
    unlocks the scenario.
    """

    parts = version.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _installed_distribution_version(distribution: str) -> str | None:
    """Read one installed distribution's version without importing it."""

    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _dependencies_in_window(
    prefect_version: str | None,
    fastapi_version: str | None,
    sqlalchemy_version: str | None,
    pydocket_version: str | None,
) -> bool:
    """Pure decision: may the scenario run against this environment?

    True only for exactly the pinned Prefect, a FastAPI inside the
    extra's transitive ``>=0.139,<0.155`` bound, exactly the pinned
    SQLAlchemy, and exactly the pinned pydocket; any missing
    distribution or unprovable version is never inside the window.
    """

    if (
        prefect_version is None
        or fastapi_version is None
        or sqlalchemy_version is None
        or pydocket_version is None
    ):
        return False
    prefect_key = _numeric_version_key(prefect_version)
    if prefect_key != _POC_REQUIRED_PREFECT_KEY:
        return False
    fastapi_key = _numeric_version_key(fastapi_version)
    if fastapi_key is None:
        return False
    if not (
        _POC_FASTAPI_MIN_KEY <= fastapi_key < _POC_FASTAPI_MAX_EXCLUSIVE_KEY
    ):
        return False
    sqlalchemy_key = _numeric_version_key(sqlalchemy_version)
    if sqlalchemy_key != _POC_REQUIRED_SQLALCHEMY_KEY:
        return False
    pydocket_key = _numeric_version_key(pydocket_version)
    return pydocket_key == _POC_REQUIRED_PYDOCKET_KEY


_POC_WINDOW = _dependencies_in_window(
    prefect_version=_installed_distribution_version("prefect"),
    fastapi_version=_installed_distribution_version("fastapi"),
    sqlalchemy_version=_installed_distribution_version("sqlalchemy"),
    pydocket_version=_installed_distribution_version("pydocket"),
)

requires_prefect_poc = pytest.mark.skipif(
    not _POC_WINDOW,
    reason=(
        "optional extra v3-prefect-poc (prefect==3.8.8 with "
        "fastapi>=0.139,<0.155, sqlalchemy==2.0.44, and "
        "pydocket==0.27.1) is not available in this environment; "
        "the focused POC CI job installs it in a per-run venv"
    ),
)


# -- fixture business values (pure, in-memory, immutable) ---------------------

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
FURTHER = NOW + timedelta(minutes=10)
LEASE_UNTIL = NOW + timedelta(hours=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64

#: The fixture checkpoint prefix: three records of the fixed chain.
FIXTURE_CHECKPOINT_COUNT = 3

#: The frozen semantic-outcome sentinel of the domain-separation row:
#: an ``UNKNOWN`` claim (never a ``GREEN`` claim) with its opaque
#: evidence references, snapshotted digest- and byte-identically
#: around the whole scenario.
SEMANTIC_SENTINEL = DailyReviewSidecarSemanticOutcome(
    outcome=SidecarSemanticOutcome.UNKNOWN,
    evidence_refs=SidecarSemanticEvidenceRefs(
        expected_coverage_ref="coverage://expected/v3-05e3",
        observed_coverage_ref="coverage://observed/v3-05e3",
        independent_verification_ref="verification://independent/v3-05e3",
    ),
)


def _fixture_parent_job() -> DomainJob:
    return DomainJob(
        identity=JobIdentity(
            job_id="job-v3-05e3-1",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-v3-05e3-1",
            idempotency_key="idem-v3-05e3-1",
        ),
        status=JobStatus.RUNNING,
        scheduled_at=NOW,
        deadline_at=NOW + timedelta(hours=4),
        attempt_count=1,
        max_attempts=3,
        input_ref="runs/run-v3-05e3-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
        lease_owner="worker-v3-05e3",
        claim_token="token-v3-05e3",
        lease_until=LEASE_UNTIL,
        started_at=NOW,
    )


def _fixture_checkpoint_chain(count: int = FIXTURE_CHECKPOINT_COUNT) -> tuple:
    records: list[SidecarCheckpointRecord] = []
    for sequence in range(1, count + 1):
        phase, kind = sidecar_boundary_for_sequence(sequence)
        predecessor = records[-1] if records else None
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=f"checkpoint-v3-05e3-{sequence}",
                schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
                occurrence_id="occ-v3-05e3-1",
                parent_job_id="job-v3-05e3-1",
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"idem-v3-05e3-{sequence}",
                operation_key=f"op-{phase.value}-v3-05e3",
                semantic_fingerprint=SHA_C,
                authorized_attempt_count=1,
                occurred_at=LATER + timedelta(minutes=sequence),
                recorded_at=FURTHER,
                predecessor_checkpoint_id=(
                    None if predecessor is None else predecessor.checkpoint_id
                ),
                predecessor_fingerprint=(
                    None if predecessor is None else predecessor.semantic_fingerprint
                ),
                evidence=(
                    SidecarEvidenceRef(
                        ref=f"evidence://v3-05e3/{sequence}", sha256=SHA_B
                    ),
                ),
            )
        )
    return tuple(records)


def _fixture_occurrence() -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id="occ-v3-05e3-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=_fixture_parent_job(),
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=_fixture_checkpoint_chain(),
    )


def _digest(value: object) -> str:
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


def _business_snapshot(
    parent: DomainJob, checkpoints: tuple
) -> tuple[str, str]:
    """Byte-level snapshot of the fixture DomainJob and prefix."""

    return (_digest(parent), _digest(checkpoints))


def _semantic_sentinel_snapshot() -> tuple[str, bytes]:
    """Digest- and byte-level snapshot of the semantic-outcome sentinel."""

    return (
        _digest(SEMANTIC_SENTINEL),
        sidecar_semantic_outcome_payload_json(SEMANTIC_SENTINEL).encode(
            "utf-8"
        ),
    )


# -- hermeticity guards --------------------------------------------------------

_REFUSED_SOCKET_METHODS = ("connect", "connect_ex", "bind", "listen")
_REFUSED_NETWORK_AUDIT_EVENTS = frozenset(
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

_NETWORK_AUDIT: dict = {"armed": False, "violations": []}


def _safe_host(value: object) -> str:
    """Redact one destination host to a bounded, value-free string."""

    text = "None" if value is None else str(value)
    text = "".join(
        character if (character.isalnum() or character in ".:-_") else "?"
        for character in text
    )
    return text[:64]


def _safe_audit_destination(event: str, args: tuple) -> str:
    """Event name + sanitized destination only — never payload data.

    ``socket.sendto``/``socket.sendmsg`` and any other payload-bearing
    event are reported as ``redacted``; no argument, payload, or object
    repr is ever rendered.
    """

    if event in ("socket.bind", "socket.connect") and len(args) > 1:
        address = args[1]
        if isinstance(address, tuple):
            host = address[0] if address else None
            port = address[1] if len(address) > 1 else None
            port_text = str(port) if isinstance(port, int) else "non-int"
            return f"host={_safe_host(host)} port={port_text}"
        return f"address={_safe_host(address)}"
    if event in (
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.gethostbyaddr",
        "socket.getnameinfo",
    ):
        return "host=" + _safe_host(args[0] if args else None)
    if event in ("socket.getservbyname", "socket.getservbyport"):
        return "service=" + _safe_host(args[0] if args else None)
    return "redacted"


def _network_audit_hook(event, args):
    if _NETWORK_AUDIT["armed"] and event in _REFUSED_NETWORK_AUDIT_EVENTS:
        description = (
            f"{event} destination={_safe_audit_destination(event, args)}"
        )
        _NETWORK_AUDIT["violations"].append(description)
        raise RuntimeError("network event prohibited: " + description)


@pytest.fixture(scope="session")
def network_auditor():
    """Install (once) the armed-flag network audit hook."""

    sys.addaudithook(_network_audit_hook)
    yield


@pytest.fixture()
def external_network_guard(network_auditor):
    """Fail closed against any connection or listener attempt.

    Refuses every Python-level connect/connect_ex/bind/listen for the
    scenario window (``listen`` raises no audit event, so the direct
    refusal is the only closed guard for it) and fails closed on every
    refused socket audit event while armed. The OS-internal event-loop
    ``socketpair()`` is allowed by construction: the native Linux
    ``socket.socketpair()`` never passes through these surfaces, and no
    CPython internals are profiled, patched, or identity-matched.
    """

    saved_methods = {
        name: getattr(socket.socket, name) for name in _REFUSED_SOCKET_METHODS
    }
    attempts: list[str] = []

    def _refuse(name: str):
        def _blocked(sock, address=None, *args, **kwargs):
            # Destination only, sanitized — never data or object reprs.
            if name in ("connect", "connect_ex", "bind"):
                host = address[0] if isinstance(address, tuple) and address else address
                port = (
                    address[1]
                    if isinstance(address, tuple) and len(address) > 1
                    else None
                )
                destination = (
                    f"host={_safe_host(host)} "
                    f"port={port if isinstance(port, int) else 'non-int'}"
                )
            else:
                destination = "redacted"
            description = f"socket.{name} destination={destination}"
            attempts.append(description)
            raise RuntimeError(
                "network operation prohibited by V3-05E3 guard: "
                + description
            )

        return _blocked

    for name in _REFUSED_SOCKET_METHODS:
        setattr(socket.socket, name, _refuse(name))
    violations_before = len(_NETWORK_AUDIT["violations"])
    _NETWORK_AUDIT["armed"] = True
    try:
        yield attempts
    finally:
        _NETWORK_AUDIT["armed"] = False
        for name, method in saved_methods.items():
            setattr(socket.socket, name, method)
    assert attempts == [], attempts
    assert _NETWORK_AUDIT["violations"][violations_before:] == []


_DATA_OPEN_AUDIT: dict = {"armed": False, "violations": [], "prefixes": ()}


def _data_open_audit_hook(event, args):
    if event == "open" and _DATA_OPEN_AUDIT["armed"]:
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            if normalized.startswith(_DATA_OPEN_AUDIT["prefixes"]):
                _DATA_OPEN_AUDIT["violations"].append(os.fsdecode(target))


@pytest.fixture(scope="session")
def data_open_auditor():
    """Install (once) the repo ``data/`` open audit hook."""

    data_root = os.path.normcase(str(REPO_DATA_ROOT))
    _DATA_OPEN_AUDIT["prefixes"] = (data_root + os.sep, data_root)
    sys.addaudithook(_data_open_audit_hook)
    yield


@pytest.fixture()
def data_open_guard(data_open_auditor):
    """Fail if anything opens a repo ``data/`` path during the scenario."""

    _DATA_OPEN_AUDIT["armed"] = True
    before = list(_DATA_OPEN_AUDIT["violations"])
    try:
        yield
    finally:
        _DATA_OPEN_AUDIT["armed"] = False
        new = _DATA_OPEN_AUDIT["violations"][len(before):]
    assert new == [], f"repo data/ paths opened during the scenario: {new}"


def _repo_tree_snapshot() -> dict:
    """Snapshot the repository tree, pruning ``data/`` before descent."""

    snapshot: dict[str, object] = {}
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = sorted(
            name for name in dirs if name not in _TREE_SENTINEL_PRUNED_DIRS
        )
        for name in sorted(files):
            path = Path(root) / name
            relative = str(path.relative_to(PROJECT_ROOT))
            try:
                stat = path.stat()
                snapshot[relative] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                snapshot[relative] = None
    return snapshot


@pytest.fixture()
def repo_tree_sentinel():
    """Fail if the scenario leaves or changes any repo-local file."""

    before = _repo_tree_snapshot()
    yield
    after = _repo_tree_snapshot()
    assert after == before, (
        "repository tree changed during the scenario: "
        f"created={sorted(set(after) - set(before))} "
        f"deleted={sorted(set(before) - set(after))} "
        "changed="
        f"{sorted(k for k in set(before) & set(after) if before[k] != after[k])}"
    )


# -- store/cleanup helpers -----------------------------------------------------


def _read_only_store_counts(db_path: Path) -> dict[str, int]:
    """Read-only SQLite counts of the five observed tables."""

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        return {
            table: int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
            )
            for table in (
                "flow",
                "deployment",
                "deployment_schedule",
                "flow_run",
                "task_run",
            )
        }
    finally:
        connection.close()


def _read_only_flow_run(db_path: Path) -> dict:
    """Independent read-only verification of the single flow-run row.

    Returns the four approved fields plus the schedule-origin fields
    the amendment requires (``created_by`` and ``auto_scheduled``),
    read directly from the persisted row.
    """

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT id, deployment_id, state_type, expected_start_time,"
            " auto_scheduled, created_by FROM flow_run"
        ).fetchall()
    finally:
        connection.close()
    assert len(rows) == 1, f"expected exactly one flow_run row: {rows!r}"
    (
        flow_run_id,
        deployment_id,
        state_type,
        expected_start,
        auto_scheduled,
        created_by_text,
    ) = rows[0]
    created_by_raw = (
        json.loads(created_by_text)
        if isinstance(created_by_text, str)
        else created_by_text
    )
    # The pinned Prefect 3.8.8 serializer adds a harmless
    # ``display_value`` (the synthetic schedule slug) beside the origin
    # fields. Normalize the observation to exactly the two approved
    # origin fields — ``type`` and ``id`` — so the strict parent
    # equality still validates exactly what the acceptance contract
    # requires and nothing is broadened.
    created_by = (
        None
        if created_by_raw is None
        else {
            "type": created_by_raw.get("type"),
            "id": created_by_raw.get("id"),
        }
    )
    scheduled = datetime.fromisoformat(str(expected_start))
    if scheduled.utcoffset() is None:
        scheduled = scheduled.replace(tzinfo=UTC)
    else:
        scheduled = scheduled.astimezone(UTC)
    return {
        "flow_run_id": str(flow_run_id),
        "deployment_id": str(deployment_id),
        "state_type": str(state_type),
        "scheduled_time_utc": scheduled.isoformat(),
        "auto_scheduled": bool(auto_scheduled),
        "created_by": created_by,
    }


def _read_only_flow_runs_two(db_path: Path) -> list[dict]:
    """Independent read-only verification of the two rollback rows.

    The V3-07A parent-side twin of ``_read_only_flow_run``: reads both
    persisted flow-run rows directly with the same fixed field set
    (identifiers, schedule attribution via the normalized
    ``created_by`` origin fields, state type, the UTC timestamp, and
    ``auto_scheduled``), normalized under the same rules, in a
    deterministic order.
    """

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT id, deployment_id, state_type, expected_start_time,"
            " auto_scheduled, created_by FROM flow_run"
        ).fetchall()
    finally:
        connection.close()
    assert len(rows) == 2, f"expected exactly two flow_run rows: {rows!r}"
    records: list[dict] = []
    for (
        flow_run_id,
        deployment_id,
        state_type,
        expected_start,
        auto_scheduled,
        created_by_text,
    ) in rows:
        created_by_raw = (
            json.loads(created_by_text)
            if isinstance(created_by_text, str)
            else created_by_text
        )
        created_by = (
            None
            if created_by_raw is None
            else {
                "type": created_by_raw.get("type"),
                "id": created_by_raw.get("id"),
            }
        )
        scheduled = datetime.fromisoformat(str(expected_start))
        if scheduled.utcoffset() is None:
            scheduled = scheduled.replace(tzinfo=UTC)
        else:
            scheduled = scheduled.astimezone(UTC)
        records.append(
            {
                "flow_run_id": str(flow_run_id),
                "deployment_id": str(deployment_id),
                "state_type": str(state_type),
                "scheduled_time_utc": scheduled.isoformat(),
                "auto_scheduled": bool(auto_scheduled),
                "created_by": created_by,
            }
        )
    return sorted(
        records,
        key=lambda record: (
            record["scheduled_time_utc"],
            record["flow_run_id"],
        ),
    )


def _reap_after_kill(process: subprocess.Popen) -> None:
    """Bounded kill-reap of the exact probe handle; never unbounded.

    The second ``communicate`` carries a finite timeout; if the exact
    handle is still not reaped after it, the failure is reported
    (poll() is None) instead of waiting without bound.
    """

    try:
        process.communicate(timeout=_KILL_REAP_SECONDS)
    except subprocess.TimeoutExpired:
        pass  # the assertion below reports the unreaped handle
    assert process.poll() is not None, (
        "probe child was not reaped within "
        f"{_KILL_REAP_SECONDS} s after kill (pid={process.pid})"
    )


def _remove_state_root_bounded(state_root: Path) -> None:
    """Remove the temporary root within a finite monotonic bound."""

    deadline = time.monotonic() + _CLEANUP_RETRY_SECONDS
    while True:
        try:
            for entry in sorted(state_root.rglob("*"), reverse=True):
                if entry.is_dir() and not entry.is_symlink():
                    entry.rmdir()
                else:
                    entry.unlink()
            state_root.rmdir()
            assert not state_root.exists()
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


#: Bounded per-stream diagnostic tail (characters) reported on a probe
#: child failure: finite evidence without unbounded output dumps.
_PROBE_DIAGNOSTIC_TAIL_CHARACTERS = 4000


def _bounded_child_stream(name: str, stream: str) -> str:
    """Bounded, safe description of one probe child stream.

    The child's own environment is the explicit allowlist only (no
    inherited credentials can reach its output), so the raw tail is
    safe to report; the character bound keeps every failure message
    finite even if a child emitted an unbounded stream before dying.
    """

    if not stream:
        return f"{name}: <empty>"
    tail = stream[-_PROBE_DIAGNOSTIC_TAIL_CHARACTERS:]
    return f"{name}: <{len(stream)} chars total, tail>\n{tail}"


def _probe_child_failure_report(
    returncode: int, stdout: str, stderr: str
) -> str:
    """Exact child return code plus bounded, safe stream tails.

    A negative returncode is reported as its exact termination signal
    (kill or native crash: no Python traceback can exist for it), so a
    missing marker is never the only evidence a failure leaves behind.
    """

    if returncode < 0:
        code_note = (
            f"returncode={returncode} "
            f"(terminated by signal {-returncode}: killed or native "
            "crash, so no Python traceback can exist for it)"
        )
    else:
        code_note = (
            f"returncode={returncode} (clean exit with no result line)"
        )
    return (
        "V3-05E3 probe child failure: "
        + code_note
        + "\n"
        + _bounded_child_stream("stdout", stdout)
        + "\n"
        + _bounded_child_stream("stderr", stderr)
    )


def _rollback_child_failure_report(returncode: int) -> str:
    """Safe V3-07A failure report: return code and fixed text only.

    The rollback scenario's failure reporting never includes the
    child's raw stdout/stderr, a traceback, an exception message, an
    environment value, a filesystem path, a business payload, or logs
    — only the exact return code (with its signal note, for a killed
    or natively crashed child that can emit no result line) and this
    fixed text. Any in-child failure detail is carried by the child's
    own safe error record: its fixed stage label and exception class.
    """

    if returncode < 0:
        code_note = (
            f"returncode={returncode} "
            f"(terminated by signal {-returncode}: killed or native "
            "crash, so no Python traceback can exist for it)"
        )
    else:
        code_note = f"returncode={returncode} (exit with no result line)"
    return (
        "V3-07A rollback probe child failure: "
        + code_note
        + "; the child's safe error record carries only its fixed "
        "stage label and exception class"
    )


def _stop_resume_child_failure_report(returncode: int) -> str:
    """Safe V3-07B failure report: return code and fixed text only.

    The stop-and-resume scenario's failure reporting carries the exact
    safe-output discipline of the rollback report: never the child's
    raw stdout/stderr, a traceback, an exception message, an
    environment value, a filesystem path, a business payload, or logs
    — only the exact return code (with its signal note, for a killed
    or natively crashed child that can emit no result line) and this
    fixed text. Any in-child failure detail is carried by the child's
    own safe error record: its fixed stage label and exception class.
    """

    if returncode < 0:
        code_note = (
            f"returncode={returncode} "
            f"(terminated by signal {-returncode}: killed or native "
            "crash, so no Python traceback can exist for it)"
        )
    else:
        code_note = f"returncode={returncode} (exit with no result line)"
    return (
        "V3-07B stop-and-resume probe child failure: "
        + code_note
        + "; the child's safe error record carries only its fixed "
        "stage label and exception class"
    )


def _parse_probe_payload(
    stdout: str, failure_context: str
) -> dict:
    for line in stdout.splitlines():
        if line.startswith(PROBE_RESULT_MARK):
            return json.loads(line[len(PROBE_RESULT_MARK):])
    raise AssertionError(
        "missing V3-05E3-PROBE result line in child output; "
        + failure_context
    )


def _parse_rollback_payload(
    stdout: str, failure_context: str
) -> dict:
    for line in stdout.splitlines():
        if line.startswith(ROLLBACK_PROBE_RESULT_MARK):
            return json.loads(line[len(ROLLBACK_PROBE_RESULT_MARK):])
    raise AssertionError(
        "missing V3-07A-ROLLBACK-PROBE result line in child output; "
        + failure_context
    )


def _parse_stop_resume_payload(
    stdout: str, failure_context: str
) -> dict:
    for line in stdout.splitlines():
        if line.startswith(STOP_RESUME_PROBE_RESULT_MARK):
            return json.loads(line[len(STOP_RESUME_PROBE_RESULT_MARK):])
    raise AssertionError(
        "missing V3-07B-STOP-RESUME-PROBE result line in child output; "
        + failure_context
    )


def _api_boundary_child_failure_report(returncode: int) -> str:
    """Safe V3-07C failure report: return code and fixed text only.

    The api-boundary scenario's failure reporting carries the exact
    safe-output discipline of the rollback and stop-and-resume
    reports: never the child's raw stdout/stderr, a traceback, an
    exception message, an environment value, a filesystem path, a
    business payload, or logs — only the exact return code (with its
    signal note, for a killed or natively crashed child that can emit
    no result line) and this fixed text. Any in-child failure detail
    is carried by the child's own safe error record: its fixed stage
    label and exception class.
    """

    if returncode < 0:
        code_note = (
            f"returncode={returncode} "
            f"(terminated by signal {-returncode}: killed or native "
            "crash, so no Python traceback can exist for it)"
        )
    else:
        code_note = f"returncode={returncode} (exit with no result line)"
    return (
        "V3-07C api-boundary probe child failure: "
        + code_note
        + "; the child's safe error record carries only its fixed "
        "stage label and exception class"
    )


def _parse_api_boundary_payload(
    stdout: str, failure_context: str
) -> dict:
    for line in stdout.splitlines():
        if line.startswith(API_BOUNDARY_PROBE_RESULT_MARK):
            return json.loads(line[len(API_BOUNDARY_PROBE_RESULT_MARK):])
    raise AssertionError(
        "missing V3-07C-API-BOUNDARY-PROBE result line in child output; "
        + failure_context
    )


def _load_api_boundary_probe():
    """Load the separate V3-07C independent probe from its exact file.

    The probe module's top level imports only the standard library and
    performs no side effect (proven by a static test below), so loading
    it here imports no Prefect and no ``trader`` package — the parent
    uses it only for the frozen-constant drift checks and fixture
    values.
    """

    spec = importlib.util.spec_from_file_location(
        "v3_07c_sidecar_schedule_api_boundary_probe",
        API_BOUNDARY_PROBE_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read_only_07c_flow_runs(db_path: Path) -> list[dict]:
    """Independent parent-side read of the surviving 07C flow-run rows.

    Reads the persisted rows directly through a read-only SQLite URI
    with exactly the probe's fixed allow-listed field set and the same
    normalization rules (synthetic identifiers, schedule attribution
    origin fields, state type and name, run count, auto-scheduling,
    and the UTC scheduled timestamp), in the same deterministic order.
    """

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT id, deployment_id, state_type, state_name,"
            " run_count, auto_scheduled, next_scheduled_start_time,"
            " created_by FROM flow_run"
        ).fetchall()
    finally:
        connection.close()
    assert len(rows) == 4, f"expected exactly four flow_run rows: {rows!r}"
    records: list[dict] = []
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
        created_by_type = (
            None if created_by_raw is None else created_by_raw.get("type")
        )
        created_by_id = (
            None if created_by_raw is None else created_by_raw.get("id")
        )
        scheduled = datetime.fromisoformat(str(next_scheduled_start))
        if scheduled.utcoffset() is None:
            scheduled = scheduled.replace(tzinfo=UTC)
        else:
            scheduled = scheduled.astimezone(UTC)
        records.append(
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
    return sorted(
        records,
        key=lambda record: (
            record["next_scheduled_start_time_utc"],
            record["flow_run_id"],
        ),
    )


def _read_only_07c_schedule_flags(db_path: Path) -> dict[str, bool]:
    """Independent parent-side read of the three 07C schedule flags."""

    connection = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT id, active FROM deployment_schedule"
        ).fetchall()
    finally:
        connection.close()
    flags = {str(schedule_id): bool(active) for schedule_id, active in rows}
    assert len(flags) == 3, f"expected exactly three schedules: {flags!r}"
    return flags


def _load_probe_helper():
    """Load the test-only harness from its exact source file.

    The harness module's top level imports only the standard library
    and performs no side effect (proven by a static test below), so
    loading it here imports no Prefect and no ``trader`` package.
    """

    spec = importlib.util.spec_from_file_location(
        "v3_05e3_prefect_scheduler_probe", PROBE_HELPER_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# -- static boundary tests (run without the extra) -----------------------------


def test_platform_gate_precedes_every_non_gate_import() -> None:
    # Proves this module's own frozen ordering: the module-level
    # non-Linux skip appears before any import beyond ``sys`` and
    # ``pytest`` (the only two the skip decision may use), so no
    # non-Linux platform can reach a Prefect import, environment
    # mutation, file creation, subprocess, or other side effect of
    # this module.
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(Path(__file__).name))
    assert ast.get_docstring(tree), "module boundary docstring missing"
    gate_index = None
    for index, node in enumerate(tree.body):
        if isinstance(node, ast.If):
            unparsed = ast.unparse(node)
            if (
                "allow_module_level" in unparsed
                and "sys.platform" in unparsed
                and "linux" in unparsed
            ):
                gate_index = index
                break
    assert gate_index is not None, "module-level Linux gate missing"
    for node in tree.body[:gate_index]:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert name.split(".")[0] in {"sys", "pytest"}, name


def test_platform_gate_matches_this_platform_only_on_linux() -> None:
    # The gate and the runtime agree: this module is executing only on
    # Linux (on every other platform collection skipped the module).
    assert sys.platform == "linux"


def test_probe_helper_imports_stdlib_only_at_module_level() -> None:
    # The harness may import Prefect and docket ONLY inside functions
    # — after its scrub/pin/isolated-cwd protocol — so loading it in
    # this process (the pin checks below) imports no Prefect, and the
    # stdlib-only reader mode can never trigger a Prefect import.
    source = PROBE_HELPER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=PROBE_HELPER_PATH.name)

    def _imports_prefect_or_docket(node: ast.AST) -> bool:
        if isinstance(node, ast.Import):
            return any(
                alias.name.split(".")[0] in {"prefect", "docket"}
                for alias in node.names
            )
        if isinstance(node, ast.ImportFrom):
            return (node.module or "").split(".")[0] in {
                "prefect",
                "docket",
                "sqlalchemy",
            }
        return False

    for node in tree.body:
        if _imports_prefect_or_docket(node):
            raise AssertionError(
                f"module-level Prefect/docket import in harness: "
                f"{ast.unparse(node)}"
            )
    for node in ast.walk(tree):
        if not _imports_prefect_or_docket(node):
            continue
        assert any(
            isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef))
            for parent in ast.walk(tree)
            if node in ast.walk(parent) and parent is not node
        ), f"Prefect/docket import outside a function body: {ast.unparse(node)}"


def test_probe_helper_never_imports_the_trader_package() -> None:
    # The credential boundary of the prior slices: children never
    # import the trader package, whose initializer parses the
    # repo-root ``.env.local`` at import time.
    source = PROBE_HELPER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=PROBE_HELPER_PATH.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not (
                name == "trader" or name.startswith("trader.")
            ), name


def test_probe_helper_pins_exactly_the_required_settings(tmp_path) -> None:
    # The pin set is exactly twelve names and values — temp
    # home/profiles, explicit temp SQLite store, analytics/UI off, and
    # the seven scheduler controls with the verified ISO-8601 strings
    # and the 3600 s loop interval — with nothing else pinned.
    helper = _load_probe_helper()
    state_root = (tmp_path / "state-root").resolve()
    db_path = state_root / "prefect.db"
    pins = helper.probe_env_pins(state_root, db_path)
    assert pins == {
        "PREFECT_HOME": str(state_root),
        "PREFECT_PROFILES_PATH": str(state_root / "profiles.toml"),
        "PREFECT_API_DATABASE_CONNECTION_URL": (
            "sqlite+aiosqlite:///" + str(db_path)
        ),
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "PREFECT_UI_ENABLED": "false",
        "PREFECT_SERVER_SERVICES_SCHEDULER_LOOP_SECONDS": "3600",
        "PREFECT_SERVER_SERVICES_SCHEDULER_MIN_RUNS": "1",
        "PREFECT_SERVER_SERVICES_SCHEDULER_MAX_RUNS": "1",
        "PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME": "PT0S",
        "PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME": "PT5M",
        "PREFECT_SERVER_SERVICES_SCHEDULER_DEPLOYMENT_BATCH_SIZE": "1",
        "PREFECT_SERVER_SERVICES_SCHEDULER_INSERT_BATCH_SIZE": "1",
    }


def test_minimal_child_environment_is_an_allowlist_without_credentials(
    tmp_path,
) -> None:
    # The explicit boundary env: exactly the structural allowlist with
    # HOME/TMPDIR redirected into the child's own temp root/cwd — no
    # other inherited name survives — and the builder refuses any
    # credential-like NAME or VALUE, reporting names only (never a
    # value) in its failure. The dynamic-loader path is one of the
    # structural names: it selects which CPython shared core the child
    # loads, so it passes through verbatim (its value is a host library
    # path list, value-scan-exempt exactly like ``PATH``), and it is
    # carried only when the caller's environment has it.
    helper = _load_probe_helper()
    home = tmp_path / "child-home"
    tmpdir = tmp_path / "child-tmp"
    hostile_source = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LD_LIBRARY_PATH": "/opt/toolchain/Python/3.12.14/x64/lib",
        "PREFECT_API_URL": "https://hostile.example/api",
        "PREFECT_API_KEY": "hostile-key-value",
        "AWS_SECRET_ACCESS_KEY": "hostile-secret-value",
        "GITHUB_TOKEN": "hostile-token-value",
        "AMBIENT_API_TOKEN": "value",
        "UNRELATED_NAME": "unrelated-value",
    }
    environment = helper.minimal_child_environment(
        home=home, tmpdir=tmpdir, source=hostile_source
    )
    assert environment == {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LD_LIBRARY_PATH": "/opt/toolchain/Python/3.12.14/x64/lib",
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": str(home),
        "TMPDIR": str(tmpdir),
    }
    # A caller without a loader path (a self-contained interpreter that
    # resolves its own core) passes none: nothing is invented here.
    without_loader_path = {
        name: value
        for name, value in hostile_source.items()
        if name != "LD_LIBRARY_PATH"
    }
    assert "LD_LIBRARY_PATH" not in helper.minimal_child_environment(
        home=home, tmpdir=tmpdir, source=without_loader_path
    )
    # Credential-like names refuse regardless of value; credential-like
    # values refuse regardless of name (the detector matches whole
    # tokens like ``token``, so the test value is a credential-like
    # token string); the failure reports the NAME and never renders the
    # VALUE.
    for name, value in (
        ("PREFECT_API_KEY", "x"),
        ("SOMETHING_SECRET", "x"),
        ("INNOCENT_NAME", "a-value-with-a-secret-inside"),
        ("ANOTHER_NAME", "opaque-token-value"),
    ):
        with pytest.raises(RuntimeError, match="names only") as failure:
            helper.assert_no_credential_like_environment({name: value})
        assert name in str(failure.value), name
        assert value not in str(failure.value), value


def test_probe_helper_freezes_the_expected_evidence_constants() -> None:
    # Drift guard over the frozen harness constants: the fourteen-name
    # passive service registry, the three Docket built-ins, the
    # once-per-minute UTC cron, and the resolved scheduler controls.
    helper = _load_probe_helper()
    assert len(helper.EXPECTED_PERPETUAL_SERVICES) == 14
    assert helper.EXPECTED_PERPETUAL_SERVICES == tuple(
        sorted(helper.EXPECTED_PERPETUAL_SERVICES)
    )
    assert helper.EXPECTED_PERPETUAL_SERVICE_COUNT == 14
    assert "schedule_deployments" in helper.EXPECTED_PERPETUAL_SERVICES
    assert helper.DOCKET_BUILTIN_TASKS == ("fail", "sleep", "trace")
    assert helper.SCHEDULER_TASK_NAME == "schedule_deployments"
    assert helper.FIXTURE_CRON == "* * * * *"
    assert helper.FIXTURE_TIMEZONE == "UTC"
    assert helper.EXPECTED_SCHEDULER_SETTINGS == {
        "min_runs": 1,
        "max_runs": 1,
        "min_scheduled_time_seconds": 0.0,
        "max_scheduled_time_seconds": 300.0,
        "deployment_batch_size": 1,
        "insert_batch_size": 1,
        "loop_seconds": 3600,
    }
    assert helper.OBSERVATION_DEADLINE_SECONDS == 60.0
    assert helper.EXPECTED_COUNTS_FIXTURE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 1,
        "flow_run": 0,
        "task_run": 0,
    }
    assert helper.EXPECTED_COUNTS_AFTER_SCHEDULER == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 1,
        "flow_run": 1,
        "task_run": 0,
    }


def test_dependency_gate_mirrors_the_pinned_extra_and_ci() -> None:
    # Drift guard in both directions: this module's window constants
    # spell the exact ``pyproject.toml`` specifiers of the pinned
    # extra, and the focused Linux CI command includes this test file
    # in the isolated per-run POC venv.
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)
    extra = pyproject["project"]["optional-dependencies"]["v3-prefect-poc"]
    assert extra == [
        f"prefect=={POC_REQUIRED_PREFECT_VERSION}",
        (
            f"fastapi>={POC_FASTAPI_MIN_VERSION},"
            f"<{POC_FASTAPI_MAX_EXCLUSIVE_VERSION}"
        ),
        f"sqlalchemy=={POC_REQUIRED_SQLALCHEMY_VERSION}",
        f"pydocket=={POC_REQUIRED_PYDOCKET_VERSION}",
    ]
    assert _numeric_version_key(POC_REQUIRED_PYDOCKET_VERSION) == (
        _POC_REQUIRED_PYDOCKET_KEY
    )
    workflow = (
        PROJECT_ROOT / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    focused = workflow.split("focused-tests:", 1)[1].split("full-suite:", 1)[0]
    assert "tests/test_v3_05e3_prefect_scheduler.py" in focused, focused


def test_dependency_window_accepts_only_the_pinned_quartet() -> None:
    # In-window: the exact pinned quartet and the FastAPI bounds;
    # out-of-window: any neighbor of the pydocket pin, any marker the
    # key cannot prove, a missing distribution, the stale ambient
    # FastAPI versions, and any other Prefect/SQLAlchemy version.
    for versions in (
        ("3.8.8", "0.139.0", "2.0.44", "0.27.1"),
        ("3.8.8", "0.139", "2.0.44", "0.27.1"),
        ("3.8.8", "0.154.99", "2.0.44", "0.27.1"),
    ):
        assert _dependencies_in_window(*versions) is True, versions
    for versions in (
        ("3.8.8", "0.139.0", "2.0.44", "0.27.0"),
        ("3.8.8", "0.139.0", "2.0.44", "0.27.2"),
        ("3.8.8", "0.139.0", "2.0.44", "0.26.9"),
        ("3.8.8", "0.139.0", "2.0.44", "0.27.1rc1"),
        ("3.8.8", "0.139.0", "2.0.44", "0.27.1+local"),
        ("3.8.8", "0.139.0", "2.0.44", None),
        ("3.8.8", "0.139.0", "2.1.6", "0.27.1"),
        ("3.8.8", "0.139.0", "2.0.43", "0.27.1"),
        ("3.8.8", "0.155", "2.0.44", "0.27.1"),
        ("3.8.8", "0.162.0", "2.0.44", "0.27.1"),
        ("3.8.8", "0.138.9", "2.0.44", "0.27.1"),
        ("3.8.7", "0.139.0", "2.0.44", "0.27.1"),
        ("3.8.8rc1", "0.139.0", "2.0.44", "0.27.1"),
        ("3.8.8", None, "2.0.44", "0.27.1"),
        ("3.8.8", "0.139.0", None, "0.27.1"),
        (None, "0.139.0", "2.0.44", "0.27.1"),
        (None, None, None, None),
    ):
        assert _dependencies_in_window(*versions) is False, versions


def test_probe_helper_never_imports_the_prefect_api_package() -> None:
    # Static companion of the runtime ``FORBIDDEN_MODULES`` check
    # (which observes only two exact names in ``sys.modules``): no
    # child mode of this harness — the 05E3 modes or the V3-07A
    # rollback modes — may import ANY module of the
    # ``prefect.server.api`` package anywhere in its source. The
    # V3-07A model-layer update path must never reach an API handler,
    # whose transaction additionally deletes future auto-scheduled
    # runs.
    source = PROBE_HELPER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=PROBE_HELPER_PATH.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert not (
                name == "prefect.server.api"
                or name.startswith("prefect.server.api.")
            ), name


def test_probe_helper_never_deletes_flow_runs_or_schedules() -> None:
    # Structural guard for the V3-07A "never delete a run" rule: no
    # call anywhere in the harness may invoke a deletion entry point
    # (the pinned model layer's ``_delete_scheduled_runs`` and its
    # wrappers, ``session.delete``, or an ``sa.delete`` statement
    # builder), and no SQL the harness executes may carry a DELETE
    # statement — the read-only readers issue SELECTs only, through
    # ``mode=ro`` URIs.
    source = PROBE_HELPER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=PROBE_HELPER_PATH.name)
    refused_calls = {
        "delete",
        "_delete_scheduled_runs",
        "delete_deployment_schedule",
        "delete_schedules_for_deployment",
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            callee = node.func.attr
        elif isinstance(node.func, ast.Name):
            callee = node.func.id
        else:
            continue
        assert callee not in refused_calls, ast.unparse(node)
        if callee == "execute":
            for argument in node.args:
                if isinstance(argument, ast.Constant) and isinstance(
                    argument.value, str
                ):
                    assert "delete" not in argument.value.lower(), (
                        argument.value
                    )


def test_probe_helper_freezes_the_expected_rollback_constants() -> None:
    # Drift guard over the frozen V3-07A rollback constants: the two
    # schedule slugs, the four store-shape observation points, the
    # fixed allow-listed reader fields/counts, and the pinned
    # model-update field list (the exact update-value fields the typed
    # action submits at the pinned SHA).
    helper = _load_probe_helper()
    assert helper.ROLLBACK_TARGET_SCHEDULE_SLUG == (
        "fixture-rollback-target-schedule-v3-07a"
    )
    assert helper.ROLLBACK_CONTROL_SCHEDULE_SLUG == (
        "fixture-rollback-control-schedule-v3-07a"
    )
    assert helper.ROLLBACK_MODEL_UPDATE_FIELDS == ("active", "parameters")
    assert helper.EXPECTED_COUNTS_ROLLBACK_FIXTURE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 2,
        "flow_run": 0,
        "task_run": 0,
    }
    assert helper.EXPECTED_COUNTS_ROLLBACK_AFTER_FIRST_CYCLE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 2,
        "flow_run": 1,
        "task_run": 0,
    }
    assert helper.EXPECTED_COUNTS_ROLLBACK_AFTER_MODEL_UPDATE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 2,
        "flow_run": 1,
        "task_run": 0,
    }
    assert helper.EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 2,
        "flow_run": 2,
        "task_run": 0,
    }
    assert helper.ROLLBACK_READER_ROW_FIELDS == (
        "flow_run_id",
        "deployment_id",
        "schedule_id",
        "state_type",
        "scheduled_time_utc",
    )
    assert helper.ROLLBACK_READER_COUNT_FIELDS == ("flow_run", "task_run")


def test_probe_helper_freezes_the_expected_stop_resume_constants() -> None:
    # Drift guard over the frozen V3-07B stop-and-resume constants: the
    # single schedule slug (this scenario has NO control schedule —
    # exactly one deployment_schedule row exists at every observation
    # point), the five store-shape observation points (zero flow-run
    # rows through the whole inactive stage — fixture, after the
    # deactivation, after the inactive cycle, after the reactivation —
    # and exactly one after the resumed cycle, with zero task-run rows
    # throughout), the three result marks, and the reuse of the pinned
    # model-update field list and the reader field/count allow-lists
    # already frozen for the V3-07A modes.
    helper = _load_probe_helper()
    assert helper.STOP_RESUME_SCHEDULE_SLUG == (
        "fixture-stop-resume-schedule-v3-07b"
    )
    assert helper.STOP_RESUME_PROBE_RESULT_MARK == "V3-07B-STOP-RESUME-PROBE "
    assert helper.STOP_RESUME_READER_RESULT_MARK == (
        "V3-07B-STOP-RESUME-READER "
    )
    assert helper.STOP_RESUME_READER_META_MARK == (
        "V3-07B-STOP-RESUME-READER-META "
    )
    for point in (
        helper.EXPECTED_COUNTS_STOP_RESUME_FIXTURE,
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_DEACTIVATION,
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_INACTIVE_CYCLE,
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_REACTIVATION,
    ):
        assert point == {
            "flow": 1,
            "deployment": 1,
            "deployment_schedule": 1,
            "flow_run": 0,
            "task_run": 0,
        }, point
    assert helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE == {
        "flow": 1,
        "deployment": 1,
        "deployment_schedule": 1,
        "flow_run": 1,
        "task_run": 0,
    }
    # The typed-action dump evidence and the reader allow-lists are the
    # exact pinned facts already frozen for the V3-07A modes; the
    # stop-and-resume scenario asserts against the same constants.
    assert helper.ROLLBACK_MODEL_UPDATE_FIELDS == ("active", "parameters")
    assert helper.ROLLBACK_READER_ROW_FIELDS == (
        "flow_run_id",
        "deployment_id",
        "schedule_id",
        "state_type",
        "scheduled_time_utc",
    )
    assert helper.ROLLBACK_READER_COUNT_FIELDS == ("flow_run", "task_run")


def test_api_boundary_probe_imports_stdlib_only_and_only_handler_module() -> None:
    # The independent V3-07C probe may import Prefect (including its
    # ONE intended API module) ONLY inside function bodies — never at
    # module level, so the parent can load it for pure checks without
    # a Prefect import and the child applies its boundary before the
    # first Prefect import. The module-level imports must be standard
    # library only, the ONLY ``prefect.server.api`` module imported
    # anywhere in the source is exactly the intended handler module
    # ``prefect.server.api.deployments`` (never ``prefect.server.api``
    # itself, any other API module, or the serving surfaces), and the
    # ``trader`` package is never imported at all.
    source = API_BOUNDARY_PROBE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=API_BOUNDARY_PROBE_PATH.name)

    def _import_names(node: ast.AST) -> list[str]:
        if isinstance(node, ast.Import):
            return [alias.name for alias in node.names]
        if isinstance(node, ast.ImportFrom):
            return [node.module or ""]
        return []

    api_imports: set[str] = set()
    non_deferred_imports: list[str] = []

    def _visit(node: ast.AST, inside_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            names = _import_names(child)
            for name in names:
                if name == "prefect.server.api" or name.startswith(
                    "prefect.server.api."
                ):
                    api_imports.add(name)
                assert not (
                    name == "trader" or name.startswith("trader.")
                ), name
            if names and not inside_function:
                non_deferred_imports.extend(names)
            _visit(
                child,
                inside_function
                or isinstance(
                    child, (ast.FunctionDef, ast.AsyncFunctionDef)
                ),
            )

    _visit(tree, inside_function=False)
    assert api_imports == {"prefect.server.api.deployments"}, sorted(
        api_imports
    )
    for name in non_deferred_imports:
        assert name.split(".")[0] in sys.stdlib_module_names, name


def test_api_boundary_probe_calls_handler_once_and_never_deletes() -> None:
    # Structural guard for the V3-07C single-invocation and
    # handler-only-deletion rule: exactly ONE call site of the pinned
    # API handler function name anywhere in the probe (and the probe
    # never imports the models layer, so the handler alone can reach
    # the update), and no call anywhere may invoke a deletion entry
    # point (the pinned model layer's ``_delete_scheduled_runs`` and
    # its wrappers, ``session.delete``, or any ``delete*`` schedule
    # function), and no SQL the probe executes may carry a DELETE
    # statement — the read-only readers issue SELECTs only, through
    # ``mode=ro`` URIs. The handler's own cleanup call performs the
    # deletion; the probe and this test never do.
    source = API_BOUNDARY_PROBE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=API_BOUNDARY_PROBE_PATH.name)
    refused_calls = {
        "delete",
        "_delete_scheduled_runs",
        "delete_deployment_schedule",
        "delete_schedules_for_deployment",
    }
    handler_call_sites = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            callee = node.func.attr
        elif isinstance(node.func, ast.Name):
            callee = node.func.id
        else:
            continue
        assert callee not in refused_calls, ast.unparse(node)
        if callee == "update_deployment_schedule":
            handler_call_sites += 1
        if callee == "execute":
            for argument in node.args:
                if isinstance(argument, ast.Constant) and isinstance(
                    argument.value, str
                ):
                    assert "delete" not in argument.value.lower(), (
                        argument.value
                    )
    assert handler_call_sites == 1, handler_call_sites


def test_api_boundary_probe_freezes_the_expected_api_boundary_constants() -> None:
    # Drift guard over the frozen V3-07C constants: the three result
    # marks, the exact handler module/function names, the synthetic
    # fixture identity (names, slugs, and the frozen UTC cron shape),
    # all twelve explicit synthetic UUIDs, the explicit far-future and
    # far-past UTC boundary timestamps, the pinned state-name
    # spellings, the two store-shape observation points, and the
    # reader field/count allow-lists.
    probe = _load_api_boundary_probe()
    assert probe.API_BOUNDARY_PROBE_RESULT_MARK == (
        "V3-07C-API-BOUNDARY-PROBE "
    )
    assert probe.API_BOUNDARY_READER_RESULT_MARK == (
        "V3-07C-API-BOUNDARY-READER "
    )
    assert probe.API_BOUNDARY_READER_META_MARK == (
        "V3-07C-API-BOUNDARY-READER-META "
    )
    assert probe.HANDLER_MODULE_NAME == "prefect.server.api.deployments"
    assert probe.HANDLER_FUNCTION_NAME == "update_deployment_schedule"
    assert probe.FIXTURE_FLOW_NAME == "synthetic-api-boundary-probe-flow-07c"
    assert probe.TARGET_DEPLOYMENT_NAME == (
        "synthetic-api-boundary-target-deployment-07c"
    )
    assert probe.OTHER_DEPLOYMENT_NAME == (
        "synthetic-api-boundary-other-deployment-07c"
    )
    assert probe.TARGET_NAMED_SCHEDULE_SLUG == (
        "fixture-api-boundary-named-schedule-07c"
    )
    assert probe.TARGET_SECOND_SCHEDULE_SLUG == (
        "fixture-api-boundary-second-schedule-07c"
    )
    assert probe.OTHER_DEPLOYMENT_SCHEDULE_SLUG == (
        "fixture-api-boundary-other-deployment-schedule-07c"
    )
    assert probe.FIXTURE_CRON == "* * * * *"
    assert probe.FIXTURE_TIMEZONE == "UTC"
    assert probe.FIXTURE_DAY_OR is True
    for constant, expected in (
        ("FLOW_ID", "00000000-0000-4000-8000-0000000007c0"),
        ("TARGET_DEPLOYMENT_ID", "00000000-0000-4000-8000-0000000007c1"),
        ("NAMED_SCHEDULE_ID", "00000000-0000-4000-8000-0000000007c2"),
        ("SECOND_SCHEDULE_ID", "00000000-0000-4000-8000-0000000007c3"),
        ("OTHER_DEPLOYMENT_ID", "00000000-0000-4000-8000-0000000007c4"),
        (
            "OTHER_DEPLOYMENT_SCHEDULE_ID",
            "00000000-0000-4000-8000-0000000007c5",
        ),
        ("RUN_ELIGIBLE_NAMED_ID", "00000000-0000-4000-8000-0000000007d1"),
        ("RUN_ELIGIBLE_SECOND_ID", "00000000-0000-4000-8000-0000000007d2"),
        ("RUN_MANUAL_ID", "00000000-0000-4000-8000-0000000007d3"),
        ("RUN_PAST_ID", "00000000-0000-4000-8000-0000000007d4"),
        ("RUN_AWAITING_SLOT_ID", "00000000-0000-4000-8000-0000000007d5"),
        ("RUN_OTHER_DEPLOYMENT_ID", "00000000-0000-4000-8000-0000000007d6"),
    ):
        assert str(getattr(probe, constant)) == expected, constant
    assert probe.FUTURE_RUN_TIME == datetime(2100, 1, 1, tzinfo=UTC)
    assert probe.PAST_RUN_TIME == datetime(2000, 1, 1, tzinfo=UTC)
    assert probe.STATE_NAME_SCHEDULED == "Scheduled"
    assert probe.STATE_NAME_AWAITING_CONCURRENCY_SLOT == (
        "AwaitingConcurrencySlot"
    )
    assert probe.EXPECTED_COUNTS_API_BOUNDARY_FIXTURE == {
        "flow": 1,
        "deployment": 2,
        "deployment_schedule": 3,
        "flow_run": 6,
        "task_run": 0,
    }
    assert probe.EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER == {
        "flow": 1,
        "deployment": 2,
        "deployment_schedule": 3,
        "flow_run": 4,
        "task_run": 0,
    }
    assert probe.API_BOUNDARY_READER_ROW_FIELDS == (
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
    assert probe.API_BOUNDARY_READER_COUNT_FIELDS == ("flow_run", "task_run")


# -- the bounded Linux scenario ------------------------------------------------


@requires_prefect_poc
def test_one_docket_worker_scheduler_materializes_one_scheduled_run(
    tmp_path,
    external_network_guard,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen amendment scenario, as one isolated two-child proof:
    # the test-owned probe child (fresh temp root, empty cwd, scrubbed
    # env, pinned settings, direct-ORM fixture, exactly one
    # Docket-registered scheduler task run by exactly one retained
    # Worker/concurrency=1/run_at_most({key: 1})) materializes exactly
    # one future SCHEDULED flow run attributable to the synthetic
    # schedule, then a fresh read-only reader child re-reads the same
    # four approved fields without mutating the store. The parent
    # verifies everything independently — store counts, row origin,
    # resource closure before root removal, no secret, and the
    # untouched domain fixture — and claims nothing beyond the single
    # materialization fact.
    occurrence = _fixture_occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    business_before = _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    )
    domain_before = (_digest(occurrence), _digest(projection))
    semantic_before = _semantic_sentinel_snapshot()

    helper = _load_probe_helper()
    state_root = (tmp_path / "v3-05e3-probe-root").resolve()
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only: inside the OS temp directory, outside the checkout —
    # disjoint from the repo data/ tree and the domain DB without
    # enumerating, statting, or opening anything inside them.
    assert state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), state_root
    assert not state_root.is_relative_to(PROJECT_ROOT.resolve()), state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    reader_cwd = state_root / _READER_CWD_DIR_NAME
    reader_cwd.mkdir()
    db_path = state_root / _DB_FILE_NAME
    expected_env_pins = helper.probe_env_pins(state_root, db_path)

    # The first explicit allowlist boundary: the probe child receives
    # only the structural names, with HOME/TMPDIR redirected to its
    # own temporary root — nothing else is inherited, and the builder
    # itself refuses any credential-like entry without ever recording
    # a value.
    child_environment = helper.minimal_child_environment(
        home=state_root, tmpdir=state_root
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(PROBE_HELPER_PATH),
            "probe",
            str(state_root),
            FIXTURE_SECRET,
        ],
        cwd=str(state_root),
        env=child_environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            stdout, stderr = process.communicate(
                timeout=_PROBE_CHILD_DEADLINE_SECONDS
            )
        except subprocess.TimeoutExpired:
            process.kill()
            _reap_after_kill(process)
            pytest.fail(
                "probe child exceeded the bounded "
                f"{_PROBE_CHILD_DEADLINE_SECONDS} s monotonic deadline "
                f"(reaped={process.poll() is not None})"
            )
        assert process.poll() is not None, "probe child not reaped"
        # Return code first, with the exact signal plus bounded stream
        # tails: a hard-killed or natively crashed child emits no result
        # line and no traceback, so the failure report must carry the
        # return code and both streams itself (never only the marker's
        # absence). The child's environment is the explicit allowlist
        # only, so its output cannot contain inherited credentials.
        assert process.returncode == 0, _probe_child_failure_report(
            process.returncode, stdout, stderr
        )
        payload = _parse_probe_payload(
            stdout,
            _probe_child_failure_report(process.returncode, stdout, stderr),
        )
        assert "error" not in payload, payload["error"]

        # Independent parent-side store verification, before any
        # cleanup: the exact five-table shape and the single row's
        # four approved fields plus its schedule origin.
        counts = _read_only_store_counts(db_path)
        assert counts == {
            "flow": 1,
            "deployment": 1,
            "deployment_schedule": 1,
            "flow_run": 1,
            "task_run": 0,
        }, counts
        store_run = _read_only_flow_run(db_path)
    finally:
        # Every worker/task/Docket/DB/loop resource is closed (asserted
        # in the payload below), the reader child is reaped, and this
        # exact probe handle is reaped — only then is the root removed,
        # within a finite monotonic bound, and nothing may survive it.
        _remove_state_root_bounded(state_root)

    # -- child-environment and protocol evidence
    assert payload["platform"] == "linux", payload["platform"]
    assert payload["cwd_isolated"] is True, payload
    # Interpreter identity at the probe boundary: the child runs the
    # parent's own ``sys.executable``, so its CPython core — reported
    # by ``sys.version`` — must be the parent's. A dropped
    # dynamic-loader path (``LD_LIBRARY_PATH``) makes a toolchain-venv
    # child load a different core than its stdlib and extensions, and
    # that child dies with ``SIGSEGV`` before emitting any evidence;
    # this equality is the fail-closed guard for that whole class.
    assert payload["python"] == sys.version, (
        payload["python"],
        sys.version,
    )
    allowlist = set(helper.CHILD_ENV_ALLOWLIST_NAMES)
    assert set(payload["inherited_env_names"]) <= allowlist, payload
    assert payload["cleared_env_names"] == [], payload
    assert payload["scrubbed_prefect_vars"] == [], payload
    assert payload["env_pins"] == dict(
        sorted(expected_env_pins.items())
    ), payload["env_pins"]
    assert payload["api_url_value"] == "None", payload
    assert payload["db_url"] == (
        "sqlite+aiosqlite:///" + str(db_path)
    ), payload["db_url"]

    # -- passive import-time Prefect service metadata (never executed)
    assert payload["perpetual_service_count"] == 14, payload
    assert payload["perpetual_services"] == list(
        helper.EXPECTED_PERPETUAL_SERVICES
    ), payload["perpetual_services"]
    assert payload["prohibited_entry_points_patched"] is True, payload
    assert payload["forbidden_modules_present"] == [], payload
    assert payload["events_client_trap_modules"], payload
    assert payload["events_client_instantiations"] == 0, payload

    # -- Docket registry/queue/worker boundary
    assert payload["docket_builtin_tasks"] == ["fail", "sleep", "trace"], payload
    assert payload["docket_registry_after"] == ["schedule_deployments"], payload
    assert payload["docket_registry_final"] == ["schedule_deployments"], payload
    assert payload["queued_key"], payload
    assert payload["queued_result_type"], payload
    assert (
        payload["queued_disposition"].upper() == "SCHEDULED"
    ), payload["queued_disposition"]
    assert payload["worker_concurrency"] == 1, payload
    assert payload["run_at_most_form"] in {
        "async-context-manager",
        "coroutine",
    }, payload
    assert payload["run_at_most_exited"] is True, payload
    assert payload["worker_task_done"] is True, payload

    # -- bounded proof that run_at_most actually ran one task: exactly
    # one GENUINE entry of the raw function (PY_START), with the
    # coroutine's await-resumes (PY_RESUME) recorded as the
    # distinguishing evidence and never counted as invocations.
    assert payload["scheduler_starts"] == 1, payload
    assert payload["scheduler_invocations"] == 1, payload
    assert payload["scheduler_resumes"] >= 0, payload
    assert payload["run_at_most_ran_task"] is True, payload

    # -- the six scheduler controls plus the loop interval, asserted
    # at start and captured at the single RAW-function invocation by
    # the code-object-scoped PEP 669 monitoring observer
    assert payload["scheduler_invocation_entry_offset"] >= 0, payload
    expected_settings = dict(helper.EXPECTED_SCHEDULER_SETTINGS)
    assert payload["scheduler_settings_at_start"] == expected_settings, payload
    assert (
        payload["scheduler_invocation_settings"] == expected_settings
    ), payload
    assert payload["scheduler_invocation_thread_ids"] == [
        payload["profile_thread_id"]
    ], payload

    # -- exactly one scheduler invocation with no surviving successor
    assert payload["successor_check"] == {
        "window_seconds": helper.SUCCESSOR_WINDOW_SECONDS,
        "scheduler_invocations": 1,
        "flow_run_rows": 1,
    }, payload["successor_check"]

    # -- store-shape evidence across the whole scenario
    assert payload["counts_fixture"] == dict(
        helper.EXPECTED_COUNTS_FIXTURE
    ), payload
    assert payload["counts_after_scheduler"] == dict(
        helper.EXPECTED_COUNTS_AFTER_SCHEDULER
    ), payload
    assert payload["counts_before_reader"] == dict(
        helper.EXPECTED_COUNTS_AFTER_SCHEDULER
    ), payload
    assert payload["counts_after_reader"] == dict(
        helper.EXPECTED_COUNTS_AFTER_SCHEDULER
    ), payload

    # -- the single materialized SCHEDULED run and its dynamic window
    scheduled_run = payload["scheduled_run"]
    assert scheduled_run["state_type"] == "SCHEDULED", scheduled_run
    assert scheduled_run["deployment_id"] == payload["fixture_ids"][
        "deployment_id"
    ], scheduled_run
    assert scheduled_run["schedule_id"] == payload["fixture_ids"][
        "schedule_id"
    ], scheduled_run
    assert scheduled_run["created_by_type"] == "SCHEDULE", scheduled_run
    assert scheduled_run["created_by_id"] == payload["fixture_ids"][
        "schedule_id"
    ], scheduled_run
    assert scheduled_run["auto_scheduled"] is True, scheduled_run
    assert payload["scheduled_time_bounds_ok"] is True, payload
    snapshot = datetime.fromisoformat(payload["snapshot_utc"])
    scheduled = datetime.fromisoformat(scheduled_run["scheduled_time_utc"])
    assert snapshot.tzinfo is not None and scheduled.tzinfo is not None
    assert snapshot < scheduled, (snapshot, scheduled)
    assert scheduled <= snapshot + timedelta(
        seconds=_SCHEDULED_TIME_WINDOW_SECONDS
    ), (snapshot, scheduled)

    # The independent parent-side read agrees with the probe on the
    # four approved fields and the schedule origin.
    assert store_run["flow_run_id"] == scheduled_run["flow_run_id"]
    assert store_run["deployment_id"] == scheduled_run["deployment_id"]
    assert store_run["state_type"] == "SCHEDULED"
    assert store_run["auto_scheduled"] is True, store_run
    assert store_run["created_by"] == {
        "type": "SCHEDULE",
        "id": payload["fixture_ids"]["schedule_id"],
    }, store_run["created_by"]
    parent_scheduled = datetime.fromisoformat(store_run["scheduled_time_utc"])
    assert parent_scheduled == scheduled, (parent_scheduled, scheduled)

    # -- the fresh read-only reader child: exactly the four approved
    # fields, identical values, a clean network record, and a store
    # left unchanged.
    assert payload["reader_returncode"] == 0, payload
    assert payload["reader_reaped"] is True, payload
    reader_record = payload["reader_record"]
    assert set(reader_record) == {
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
    }, reader_record
    assert reader_record == {
        "flow_run_id": scheduled_run["flow_run_id"],
        "deployment_id": scheduled_run["deployment_id"],
        "state_type": "SCHEDULED",
        "scheduled_time_utc": scheduled_run["scheduled_time_utc"],
    }, reader_record
    reader_meta = payload["reader_meta"]
    assert reader_meta["network_violations"] == [], reader_meta
    assert set(reader_meta["inherited_env_names"]) <= allowlist, reader_meta
    assert Path(reader_meta["cwd"]).resolve() == reader_cwd.resolve()
    # The same interpreter-identity guard at the second child boundary:
    # the read-only reader runs the same CPython core as this parent.
    assert reader_meta["python"] == sys.version, (
        reader_meta["python"],
        sys.version,
    )

    # -- resource closure before the (already performed) root removal:
    # the retained runner's loop is PROVEN closed (``loop.is_closed``),
    # with its bounded cancellation cleanup recorded, before evidence.
    assert payload["worker_closed"] is True, payload
    assert payload["docket_closed"] is True, payload
    assert payload["engine_disposed"] is True, payload
    assert payload["loop_cancel_cleanup"]["deadline_seconds"] > 0, payload
    assert payload["loop_is_closed"] is True, payload
    assert payload["non_daemon_stragglers"] == [], payload
    assert payload["network_violations"] == [], payload
    assert not state_root.exists(), "temporary root still present"

    # -- no secret or semantic claim on any scenario surface
    scenario_surfaces = stdout + stderr + json.dumps(payload)
    for banned in ("GREEN", FIXTURE_SECRET):
        assert banned not in scenario_surfaces, banned

    # -- domain separation: the fixture DomainJob, checkpoint prefix,
    # occurrence/projection digests, and the semantic-outcome sentinel
    # stay byte/value-identical around the whole scenario.
    assert _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    ) == business_before
    assert domain_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    assert _semantic_sentinel_snapshot() == semantic_before
    # The caller's cwd never moved into (or stayed inside) the root.
    assert Path.cwd() == _MODULE_IMPORT_CWD


# -- the separate bounded Linux rollback scenario (V3-07A) ---------------------


@requires_prefect_poc
def test_pinned_model_schedule_active_transition_rolls_back_attribution(
    tmp_path,
    external_network_guard,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen V3-07A fixture-only rollback scenario, as one isolated
    # two-child proof with the exact 05E3 guards under the rollback
    # safe-output mode: the test-owned rollback-probe child (fresh temp
    # root, empty cwd, scrubbed env, pinned settings, direct-ORM
    # fixture of one flow, one unpaused deployment, and two same-shape
    # UTC cron schedules — target initially active, equivalent control
    # initially inactive) materializes exactly one future SCHEDULED
    # flow run attributable to the target schedule in one bounded
    # Worker(concurrency=1, schedule_automatic_tasks=False) /
    # run_at_most({key: 1}) cycle, then calls the pinned models-layer
    # ``update_deployment_schedule`` with a typed
    # ``DeploymentScheduleUpdate`` inside one explicit bounded
    # transaction to deactivate the target and activate the control —
    # the submitted update-value fields being ``active`` plus the
    # action's non-None empty ``parameters`` default, with the stored
    # ``parameters`` value proven identical-empty before and after as
    # a boolean only — reads both active flags back, and runs the same
    # bounded scheduler cycle again: the fresh row is attributable only
    # to the now-active control schedule while the target's
    # already-existing SCHEDULED row is still present and unchanged —
    # exactly two flow_run rows, one per exact schedule ID, zero
    # task_run rows, exactly two genuine scheduler function entries. A
    # fresh read-only reader child re-reads only the fixed
    # allow-listed safe fields and safe-output metadata without
    # mutating the store. Every assertion of this scenario carries a
    # path/value-free argument: a failed assertion never serializes a
    # filesystem path or an environment value. The pinned API handler
    # and its future-run deletion are never invoked. This
    # characterization claims only that pinned model
    # active-transition observation — no cadence, recovery, readiness,
    # production, or semantic claim.
    occurrence = _fixture_occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    business_before = _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    )
    domain_before = (_digest(occurrence), _digest(projection))
    semantic_before = _semantic_sentinel_snapshot()

    helper = _load_probe_helper()
    state_root = (tmp_path / _ROLLBACK_STATE_ROOT_DIR_NAME).resolve()
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only: inside the OS temp directory, outside the checkout —
    # disjoint from the repo data/ tree and the domain DB without
    # enumerating, statting, or opening anything inside them. Both
    # assertion arguments are fixed labels: no path is ever serialized
    # into a failure message of this scenario.
    assert state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), "rollback state root must live inside the OS temp directory"
    assert not state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), "rollback state root must live outside the checkout"
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    reader_cwd = state_root / _READER_CWD_DIR_NAME
    reader_cwd.mkdir()
    db_path = state_root / _DB_FILE_NAME
    expected_env_pins = helper.probe_env_pins(state_root, db_path)

    # The first explicit allowlist boundary of this scenario: the
    # rollback probe child receives only the structural names, with
    # HOME/TMPDIR redirected to its own temporary root — nothing else
    # is inherited, and the builder itself refuses any credential-like
    # entry without ever recording a value.
    child_environment = helper.minimal_child_environment(
        home=state_root, tmpdir=state_root
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(PROBE_HELPER_PATH),
            "rollback",
            str(state_root),
            FIXTURE_SECRET,
        ],
        cwd=str(state_root),
        env=child_environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            stdout, stderr = process.communicate(
                timeout=_ROLLBACK_CHILD_DEADLINE_SECONDS
            )
        except subprocess.TimeoutExpired:
            process.kill()
            _reap_after_kill(process)
            pytest.fail(
                "rollback probe child exceeded the bounded "
                f"{_ROLLBACK_CHILD_DEADLINE_SECONDS} s monotonic deadline "
                f"(reaped={process.poll() is not None})"
            )
        assert process.poll() is not None, "rollback probe child not reaped"
        # Return code first, under this scenario's safe-output failure
        # discipline: the exact return code (with its signal note) and
        # fixed text only — never the child's raw stdout/stderr, a
        # traceback, an exception message, an environment value, a
        # path, a business payload, or logs. Any in-child failure
        # detail arrives only through the payload's safe error record
        # (fixed stage label plus exception class), asserted absent
        # below.
        assert process.returncode == 0, _rollback_child_failure_report(
            process.returncode
        )
        payload = _parse_rollback_payload(
            stdout, _rollback_child_failure_report(process.returncode)
        )
        assert "error" not in payload, payload["error"]

        # Independent parent-side store verification, before any
        # cleanup: the exact five-table shape of the rollback endpoint
        # and both persisted rows with their schedule origins.
        counts = _read_only_store_counts(db_path)
        assert counts == {
            "flow": 1,
            "deployment": 1,
            "deployment_schedule": 2,
            "flow_run": 2,
            "task_run": 0,
        }, counts
        store_runs = _read_only_flow_runs_two(db_path)
    finally:
        # Every worker/task/Docket/DB/loop resource is closed (asserted
        # in the payload below), the reader child is reaped, and this
        # exact probe handle is reaped — only then is the root removed,
        # within a finite monotonic bound, and nothing may survive it.
        # The bounded cleanup call itself is exact and unchanged; any
        # exception it raises is re-raised as this fixed path-free text
        # with its cause and context suppressed, so an OS cleanup
        # failure can never serialize a path onto any output surface.
        try:
            _remove_state_root_bounded(state_root)
        except Exception:
            raise AssertionError(
                "rollback temporary-root cleanup failed within its "
                "bounded retry window"
            ) from None

    # -- child-environment and protocol evidence: the rollback
    # safe-output boundary recorder emitted only approved names and
    # booleans — never an environment value or filesystem path
    assert payload["platform"] == "linux", payload["platform"]
    assert payload["cwd_isolated"] is True, payload
    # Interpreter identity at the probe boundary (the same fail-closed
    # guard as the 05E3 scenario).
    assert payload["python"] == sys.version, (
        payload["python"],
        sys.version,
    )
    allowlist = set(helper.CHILD_ENV_ALLOWLIST_NAMES)
    assert set(payload["inherited_env_names"]) <= allowlist, payload
    assert payload["cleared_env_names"] == [], payload
    assert payload["scrubbed_prefect_vars"] == [], payload
    # The pin NAMES only, plus the boolean that the exact pin contract
    # held inside the child — the path-bearing pin values stay inside
    # the child and are never emitted.
    assert payload["env_pin_names"] == sorted(expected_env_pins), payload
    assert payload["env_pins_held"] is True, payload
    assert payload["api_url_unset"] is True, payload
    assert payload["db_url_is_expected_temp_sqlite"] is True, payload

    # -- passive import-time Prefect service metadata (never executed)
    assert payload["perpetual_service_count"] == 14, payload
    assert payload["perpetual_services"] == list(
        helper.EXPECTED_PERPETUAL_SERVICES
    ), payload["perpetual_services"]
    assert payload["prohibited_entry_points_patched"] is True, payload
    assert payload["forbidden_modules_present"] == [], payload
    assert payload["events_client_trap_modules"], payload
    assert payload["events_client_instantiations"] == 0, payload

    # -- fixture identity and the store shape at each observation point
    fixture_ids = payload["fixture_ids"]
    assert set(fixture_ids) == {
        "flow_id",
        "deployment_id",
        "target_schedule_id",
        "control_schedule_id",
    }, fixture_ids
    assert (
        fixture_ids["target_schedule_id"]
        != fixture_ids["control_schedule_id"]
    ), fixture_ids
    assert payload["counts_fixture"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_FIXTURE
    ), payload
    assert payload["counts_after_first_cycle"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_AFTER_FIRST_CYCLE
    ), payload
    assert payload["counts_after_model_update"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_AFTER_MODEL_UPDATE
    ), payload
    assert payload["counts_after_second_cycle"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE
    ), payload

    # -- Docket registry/queue/worker boundary (both cycles use the
    # exact 05E3 seam)
    assert payload["docket_builtin_tasks"] == ["fail", "sleep", "trace"], payload
    assert payload["docket_registry_after"] == ["schedule_deployments"], payload
    assert payload["docket_registry_final"] == ["schedule_deployments"], payload
    cycles = (payload["cycle_one"], payload["cycle_two"])
    for cycle in cycles:
        assert cycle["queued_key"], cycle
        assert cycle["queued_result_type"], cycle
        assert (
            cycle["queued_disposition"].upper() == "SCHEDULED"
        ), cycle["queued_disposition"]
        assert cycle["worker_concurrency"] == 1, cycle
        assert cycle["run_at_most_form"] in {
            "async-context-manager",
            "coroutine",
        }, cycle
        assert cycle["run_at_most_exited"] is True, cycle
        assert cycle["worker_task_done"] is True, cycle
        assert cycle["worker_closed"] is True, cycle
        # Exactly one genuine entry of the raw function per window,
        # with the await-resumes recorded and never counted.
        assert cycle["scheduler_starts"] == 1, cycle
        assert cycle["scheduler_invocations"] == 1, cycle
        assert cycle["scheduler_resumes"] >= 0, cycle
        assert cycle["run_at_most_ran_task"] is True, cycle
        assert cycle["scheduler_invocation_entry_offset"] >= 0, cycle
        assert cycle["scheduler_invocation_settings"] == dict(
            helper.EXPECTED_SCHEDULER_SETTINGS
        ), cycle
        assert cycle["scheduler_invocation_thread_ids"] == [
            payload["profile_thread_id"]
        ], cycle
    assert cycles[0]["queued_key"] != cycles[1]["queued_key"], cycles
    assert cycles[1]["queued_key_distinct"] is True, cycles[1]

    # -- the six scheduler controls plus the loop interval at start
    assert payload["scheduler_settings_at_start"] == dict(
        helper.EXPECTED_SCHEDULER_SETTINGS
    ), payload

    # -- exactly two genuine scheduler entries with no surviving
    # successor after the second cycle
    assert payload["scheduler_starts"] == 2, payload
    assert payload["scheduler_invocations"] == 2, payload
    assert payload["scheduler_resumes"] >= 0, payload
    assert payload["successor_check"] == {
        "window_seconds": helper.SUCCESSOR_WINDOW_SECONDS,
        "scheduler_invocations": 2,
        "flow_run_rows": 2,
    }, payload["successor_check"]

    # -- the pinned model active transition itself: exactly the two
    # scoped updates, the actual update-value fields of the pinned
    # dump (``active`` plus the action's non-None empty ``parameters``
    # default), both reporting a row updated, the stored
    # ``parameters`` value identical (empty) before and after —
    # recorded as a boolean only — and the exact flag read-back before
    # the second cycle
    assert payload["model_update"] == {
        "target_deactivated": True,
        "control_activated": True,
        "fields": list(helper.ROLLBACK_MODEL_UPDATE_FIELDS),
        "parameters_value_identical": True,
    }, payload["model_update"]
    assert payload["active_flags_after_model_update"] == {
        "target": False,
        "control": True,
    }, payload["active_flags_after_model_update"]

    # -- first cycle: exactly one row, attributed to the target only,
    # inside its dynamic window
    first_run = payload["first_cycle_run"]
    assert set(first_run) == {
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
        "next_scheduled_start_time_utc",
        "created_by",
        "auto_scheduled",
    }, first_run
    assert first_run["state_type"] == "SCHEDULED", first_run
    assert (
        first_run["deployment_id"] == fixture_ids["deployment_id"]
    ), first_run
    assert first_run["created_by"] == {
        "type": "SCHEDULE",
        "id": fixture_ids["target_schedule_id"],
    }, first_run
    assert first_run["auto_scheduled"] is True, first_run
    assert (
        payload["cycle_one"]["scheduled_time_bounds_ok"] is True
    ), payload["cycle_one"]
    snapshot_one = datetime.fromisoformat(payload["cycle_one"]["snapshot_utc"])
    scheduled_one = datetime.fromisoformat(first_run["scheduled_time_utc"])
    assert snapshot_one.tzinfo is not None and scheduled_one.tzinfo is not None
    assert snapshot_one < scheduled_one, (snapshot_one, scheduled_one)
    assert scheduled_one <= snapshot_one + timedelta(
        seconds=_SCHEDULED_TIME_WINDOW_SECONDS
    ), (snapshot_one, scheduled_one)

    # -- second cycle: the fresh control row inside its dynamic window,
    # the target row still present and unchanged
    assert payload["target_row_unchanged"] is True, payload
    assert (
        payload["cycle_two"]["scheduled_time_bounds_ok"] is True
    ), payload["cycle_two"]
    snapshot_two = datetime.fromisoformat(payload["cycle_two"]["snapshot_utc"])
    rows = payload["scheduled_runs"]
    assert len(rows) == 2, rows
    by_schedule = {row["schedule_id"]: row for row in rows}
    assert set(by_schedule) == {
        fixture_ids["target_schedule_id"],
        fixture_ids["control_schedule_id"],
    }, sorted(by_schedule)
    target_row = by_schedule[fixture_ids["target_schedule_id"]]
    control_row = by_schedule[fixture_ids["control_schedule_id"]]
    for row in rows:
        assert set(row) == {
            "flow_run_id",
            "deployment_id",
            "schedule_id",
            "state_type",
            "scheduled_time_utc",
            "next_scheduled_start_time_utc",
            "auto_scheduled",
        }, row
        assert row["state_type"] == "SCHEDULED", row
        assert row["deployment_id"] == fixture_ids["deployment_id"], row
        assert row["auto_scheduled"] is True, row
    assert target_row["flow_run_id"] == first_run["flow_run_id"], target_row
    assert target_row["state_type"] == first_run["state_type"], target_row
    assert (
        target_row["scheduled_time_utc"]
        == first_run["scheduled_time_utc"]
    ), target_row
    assert (
        target_row["next_scheduled_start_time_utc"]
        == first_run["next_scheduled_start_time_utc"]
    ), target_row
    assert (
        target_row["auto_scheduled"] == first_run["auto_scheduled"]
    ), target_row
    assert target_row["flow_run_id"] != control_row["flow_run_id"], rows
    scheduled_two = datetime.fromisoformat(control_row["scheduled_time_utc"])
    assert scheduled_two.tzinfo is not None
    assert snapshot_two < scheduled_two, (snapshot_two, scheduled_two)
    assert scheduled_two <= snapshot_two + timedelta(
        seconds=_SCHEDULED_TIME_WINDOW_SECONDS
    ), (snapshot_two, scheduled_two)

    # -- the fresh read-only reader child: exactly the fixed
    # allow-listed fields, identical values, a clean network record,
    # and a store left unchanged by the read
    assert payload["reader_returncode"] == 0, payload
    assert payload["reader_reaped"] is True, payload
    reader_record = payload["reader_record"]
    assert set(reader_record) == {"rows", "counts"}, reader_record
    assert reader_record["counts"] == {"flow_run": 2, "task_run": 0}, (
        reader_record
    )
    assert len(reader_record["rows"]) == 2, reader_record
    for row in reader_record["rows"]:
        assert set(row) == set(helper.ROLLBACK_READER_ROW_FIELDS), row
    assert reader_record["rows"] == [
        {field: row[field] for field in helper.ROLLBACK_READER_ROW_FIELDS}
        for row in rows
    ], reader_record["rows"]
    reader_meta = payload["reader_meta"]
    # Safe-output reader metadata only: the boolean clean-network flag,
    # the allowlisted environment NAMES, the cwd-isolation boolean
    # (checked inside the reader against its own redirected
    # HOME/TMPDIR — the path itself never emitted), and the
    # interpreter version.
    assert reader_meta["network_clean"] is True, reader_meta
    assert set(reader_meta["inherited_env_names"]) <= allowlist, reader_meta
    assert reader_meta["cwd_isolated"] is True, reader_meta
    # The same interpreter-identity guard at the second child boundary.
    assert reader_meta["python"] == sys.version, (
        reader_meta["python"],
        sys.version,
    )
    assert payload["counts_before_reader"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE
    ), payload
    assert payload["counts_after_reader"] == dict(
        helper.EXPECTED_COUNTS_ROLLBACK_AFTER_SECOND_CYCLE
    ), payload

    # -- the independent parent-side read agrees on both rows and both
    # schedule attributions, including the unchanged target row
    parent_by_schedule = {
        record["created_by"]["id"]: record for record in store_runs
    }
    assert set(parent_by_schedule) == set(by_schedule), sorted(
        parent_by_schedule
    )
    for schedule_id, row in by_schedule.items():
        parent_row = parent_by_schedule[schedule_id]
        assert parent_row["flow_run_id"] == row["flow_run_id"], (
            parent_row,
            row,
        )
        assert parent_row["deployment_id"] == row["deployment_id"], (
            parent_row,
            row,
        )
        assert parent_row["state_type"] == "SCHEDULED", parent_row
        assert parent_row["auto_scheduled"] is True, parent_row
        assert parent_row["created_by"] == {
            "type": "SCHEDULE",
            "id": schedule_id,
        }, parent_row["created_by"]
        assert datetime.fromisoformat(
            parent_row["scheduled_time_utc"]
        ) == datetime.fromisoformat(row["scheduled_time_utc"]), (
            parent_row,
            row,
        )
    parent_target = parent_by_schedule[fixture_ids["target_schedule_id"]]
    assert parent_target["flow_run_id"] == first_run["flow_run_id"], (
        parent_target
    )
    assert datetime.fromisoformat(
        parent_target["scheduled_time_utc"]
    ) == scheduled_one, (parent_target, scheduled_one)

    # -- resource closure before the (already performed) root removal
    assert payload["docket_closed"] is True, payload
    assert payload["engine_disposed"] is True, payload
    assert payload["loop_cancel_cleanup"]["deadline_seconds"] > 0, payload
    assert payload["loop_is_closed"] is True, payload
    assert payload["non_daemon_stragglers"] == [], payload
    assert payload["network_violations"] == [], payload
    assert not state_root.exists(), "temporary root still present"

    # -- no secret, semantic claim, environment value, or path on any
    # scenario surface: every check reports a fixed label only, so a
    # failed check never prints the forbidden value itself. The
    # path-bearing pin values are covered by the temp-path tokens; the
    # SQLite URL prefix and the two ISO-8601 timer pin values are
    # banned directly (the numeric/boolean pin values are
    # indistinguishable from legitimate numeric evidence and are
    # covered by the boolean-only boundary recorder instead).
    scenario_surfaces = stdout + stderr + json.dumps(payload)
    for surface_label, forbidden in (
        ("temporary state-root path", str(state_root)),
        ("temporary parent path", str(tmp_path)),
        ("temporary SQLite URL prefix", "sqlite+aiosqlite:///"),
        ("scheduler minimum-time pin value", "PT0S"),
        ("scheduler maximum-time pin value", "PT5M"),
        ("fixture secret", FIXTURE_SECRET),
        ("semantic GREEN token", "GREEN"),
    ):
        assert forbidden not in scenario_surfaces, surface_label

    # -- domain separation: the fixture DomainJob, checkpoint prefix,
    # occurrence/projection digests, and the semantic-outcome sentinel
    # stay byte/value-identical around the whole scenario.
    assert _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    ) == business_before
    assert domain_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    assert _semantic_sentinel_snapshot() == semantic_before
    # The caller's cwd never moved into (or stayed inside) the root:
    # the comparison is reduced to a boolean against fixed text only,
    # so a failed assertion can never serialize either absolute path.
    assert (Path.cwd() == _MODULE_IMPORT_CWD) is True, (
        "rollback scenario must leave the caller's cwd unchanged"
    )


# -- the separate bounded Linux stop-and-resume scenario (V3-07B) ---------------


@requires_prefect_poc
def test_pinned_model_schedule_stop_and_resume_same_schedule_id(
    tmp_path,
    external_network_guard,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen V3-07B fixture-only stop-and-resume scenario, as one
    # isolated two-child proof with the exact 05E3 guards under the
    # shared safe-output mode: the test-owned stop-and-resume probe
    # child (fresh temp root, empty cwd, scrubbed env, pinned
    # settings, direct-ORM fixture of one flow, one unpaused
    # deployment, and ONE fixed UTC cron schedule — no other schedule
    # of any kind, initially active) first calls the pinned
    # models-layer ``update_deployment_schedule`` with a typed
    # ``DeploymentScheduleUpdate(active=False)`` scoped to that exact
    # schedule ID inside one explicit bounded transaction — the
    # submitted update-value fields being ``active`` plus the action's
    # non-None empty ``parameters`` default, with the stored
    # ``parameters`` value proven identical-empty before and after as
    # a boolean only — and reads the flag back ``False``; one bounded
    # Worker(concurrency=1, schedule_automatic_tasks=False) /
    # run_at_most({key: 1}) cycle in which the raw pinned scheduler
    # function genuinely enters exactly once then materializes no
    # flow-run row at all; a separate explicit bounded transaction
    # reactivates the SAME schedule ID with a typed
    # ``DeploymentScheduleUpdate(active=True)`` (read back ``True``,
    # stored ``parameters`` value still identical-empty, and the
    # eligible schedule shape byte-identical to the fixture's); the
    # identical bounded cycle under the same resolved settings then
    # materializes exactly one fresh future SCHEDULED flow run
    # attributed to that same schedule ID (``created_by`` type
    # ``SCHEDULE``, ``auto_scheduled`` true, inside its own dynamic
    # window) — exactly two bounded scheduler calls and exactly two
    # genuine scheduler function entries across the scenario. A fresh
    # read-only reader child re-reads only the fixed allow-listed safe
    # fields and safe-output metadata without mutating the store, and
    # this parent verifies the endpoint store independently. The
    # paired stage counts and snapshots exclude deduplication (no
    # flow-run row existed at any point before the resumed cycle, so
    # no idempotency conflict could suppress an insert), exhausted
    # scheduler quota, and an absent eligible time window (the
    # resumed cycle produced its row under the identical settings and
    # schedule shape) as explanations for the inactive-stage zero.
    # Every assertion of this scenario carries a path/value-free
    # argument. The pinned API handler and its future-run deletion are
    # never invoked. This characterization claims only that
    # no-new-schedule-originated-row-while-inactive in this bounded
    # cycle and one-new-row-after-reactivating-the-same-schedule in
    # the next comparable bounded cycle — never cancellation of
    # existing scheduled or running tasks, replay, backfill,
    # production recovery, sidecar migration or rollout, or any
    # cadence, recovery, readiness, production, or semantic claim.
    occurrence = _fixture_occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    business_before = _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    )
    domain_before = (_digest(occurrence), _digest(projection))
    semantic_before = _semantic_sentinel_snapshot()

    helper = _load_probe_helper()
    state_root = (tmp_path / _STOP_RESUME_STATE_ROOT_DIR_NAME).resolve()
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only: inside the OS temp directory, outside the checkout —
    # disjoint from the repo data/ tree and the domain DB without
    # enumerating, statting, or opening anything inside them. Both
    # assertion arguments are fixed labels: no path is ever serialized
    # into a failure message of this scenario.
    assert state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), "stop-resume state root must live inside the OS temp directory"
    assert not state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), "stop-resume state root must live outside the checkout"
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    reader_cwd = state_root / _READER_CWD_DIR_NAME
    reader_cwd.mkdir()
    db_path = state_root / _DB_FILE_NAME
    expected_env_pins = helper.probe_env_pins(state_root, db_path)

    # The first explicit allowlist boundary of this scenario: the
    # stop-and-resume probe child receives only the structural names,
    # with HOME/TMPDIR redirected to its own temporary root — nothing
    # else is inherited, and the builder itself refuses any
    # credential-like entry without ever recording a value.
    child_environment = helper.minimal_child_environment(
        home=state_root, tmpdir=state_root
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(PROBE_HELPER_PATH),
            "stop-resume",
            str(state_root),
            FIXTURE_SECRET,
        ],
        cwd=str(state_root),
        env=child_environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            stdout, stderr = process.communicate(
                timeout=_STOP_RESUME_CHILD_DEADLINE_SECONDS
            )
        except subprocess.TimeoutExpired:
            process.kill()
            _reap_after_kill(process)
            pytest.fail(
                "stop-resume probe child exceeded the bounded "
                f"{_STOP_RESUME_CHILD_DEADLINE_SECONDS} s monotonic "
                f"deadline (reaped={process.poll() is not None})"
            )
        assert process.poll() is not None, "stop-resume probe child not reaped"
        # Return code first, under this scenario's safe-output failure
        # discipline: the exact return code (with its signal note) and
        # fixed text only — never the child's raw stdout/stderr, a
        # traceback, an exception message, an environment value, a
        # path, a business payload, or logs. Any in-child failure
        # detail arrives only through the payload's safe error record
        # (fixed stage label plus exception class), asserted absent
        # below.
        assert process.returncode == 0, _stop_resume_child_failure_report(
            process.returncode
        )
        payload = _parse_stop_resume_payload(
            stdout, _stop_resume_child_failure_report(process.returncode)
        )
        assert "error" not in payload, payload["error"]

        # Independent parent-side store verification, before any
        # cleanup: the exact five-table shape of the stop-and-resume
        # endpoint (still exactly one schedule) and the single
        # persisted row with its schedule origin.
        counts = _read_only_store_counts(db_path)
        assert counts == {
            "flow": 1,
            "deployment": 1,
            "deployment_schedule": 1,
            "flow_run": 1,
            "task_run": 0,
        }, counts
        store_run = _read_only_flow_run(db_path)
    finally:
        # Every worker/task/Docket/DB/loop resource is closed (asserted
        # in the payload below), the reader child is reaped, and this
        # exact probe handle is reaped — only then is the root removed,
        # within a finite monotonic bound, and nothing may survive it.
        # The bounded cleanup call itself is exact and unchanged; any
        # exception it raises is re-raised as this fixed path-free text
        # with its cause and context suppressed, so an OS cleanup
        # failure can never serialize a path onto any output surface.
        try:
            _remove_state_root_bounded(state_root)
        except Exception:
            raise AssertionError(
                "stop-resume temporary-root cleanup failed within its "
                "bounded retry window"
            ) from None

    # -- child-environment and protocol evidence: the safe-output
    # boundary recorder emitted only approved names and booleans —
    # never an environment value or filesystem path
    assert payload["platform"] == "linux", payload["platform"]
    assert payload["cwd_isolated"] is True, payload
    # Interpreter identity at the probe boundary (the same fail-closed
    # guard as the 05E3 scenario).
    assert payload["python"] == sys.version, (
        payload["python"],
        sys.version,
    )
    allowlist = set(helper.CHILD_ENV_ALLOWLIST_NAMES)
    assert set(payload["inherited_env_names"]) <= allowlist, payload
    assert payload["cleared_env_names"] == [], payload
    assert payload["scrubbed_prefect_vars"] == [], payload
    # The pin NAMES only, plus the boolean that the exact pin contract
    # held inside the child — the path-bearing pin values stay inside
    # the child and are never emitted.
    assert payload["env_pin_names"] == sorted(expected_env_pins), payload
    assert payload["env_pins_held"] is True, payload
    assert payload["api_url_unset"] is True, payload
    assert payload["db_url_is_expected_temp_sqlite"] is True, payload

    # -- passive import-time Prefect service metadata (never executed)
    assert payload["perpetual_service_count"] == 14, payload
    assert payload["perpetual_services"] == list(
        helper.EXPECTED_PERPETUAL_SERVICES
    ), payload["perpetual_services"]
    assert payload["prohibited_entry_points_patched"] is True, payload
    assert payload["forbidden_modules_present"] == [], payload
    assert payload["events_client_trap_modules"], payload
    assert payload["events_client_instantiations"] == 0, payload

    # -- fixture identity and the store shape at each observation point
    fixture_ids = payload["fixture_ids"]
    assert set(fixture_ids) == {
        "flow_id",
        "deployment_id",
        "schedule_id",
    }, fixture_ids
    assert payload["counts_fixture"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_FIXTURE
    ), payload
    assert payload["counts_after_deactivation"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_DEACTIVATION
    ), payload
    assert payload["counts_after_inactive_cycle"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_INACTIVE_CYCLE
    ), payload
    assert payload["counts_after_reactivation"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_REACTIVATION
    ), payload
    assert payload["counts_after_resumed_cycle"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE
    ), payload

    # -- Docket registry/queue/worker boundary (both cycles use the
    # exact 05E3 seam)
    assert payload["docket_builtin_tasks"] == ["fail", "sleep", "trace"], payload
    assert payload["docket_registry_after"] == ["schedule_deployments"], payload
    assert payload["docket_registry_final"] == ["schedule_deployments"], payload
    cycles = (payload["cycle_inactive"], payload["cycle_resumed"])
    for cycle in cycles:
        assert cycle["queued_key"], cycle
        assert cycle["queued_result_type"], cycle
        assert (
            cycle["queued_disposition"].upper() == "SCHEDULED"
        ), cycle["queued_disposition"]
        assert cycle["worker_concurrency"] == 1, cycle
        assert cycle["run_at_most_form"] in {
            "async-context-manager",
            "coroutine",
        }, cycle
        assert cycle["run_at_most_exited"] is True, cycle
        assert cycle["worker_task_done"] is True, cycle
        assert cycle["worker_closed"] is True, cycle
        # Exactly one genuine entry of the raw function per window,
        # with the await-resumes recorded and never counted.
        assert cycle["scheduler_starts"] == 1, cycle
        assert cycle["scheduler_invocations"] == 1, cycle
        assert cycle["scheduler_resumes"] >= 0, cycle
        assert cycle["run_at_most_ran_task"] is True, cycle
        assert cycle["scheduler_invocation_entry_offset"] >= 0, cycle
        assert cycle["scheduler_invocation_settings"] == dict(
            helper.EXPECTED_SCHEDULER_SETTINGS
        ), cycle
        assert cycle["scheduler_invocation_thread_ids"] == [
            payload["profile_thread_id"]
        ], cycle
    assert cycles[0]["queued_key"] != cycles[1]["queued_key"], cycles
    assert cycles[1]["queued_key_distinct"] is True, cycles[1]

    # -- the six scheduler controls plus the loop interval at start
    assert payload["scheduler_settings_at_start"] == dict(
        helper.EXPECTED_SCHEDULER_SETTINGS
    ), payload

    # -- exactly two genuine scheduler entries with no surviving
    # successor after the resumed cycle
    assert payload["scheduler_starts"] == 2, payload
    assert payload["scheduler_invocations"] == 2, payload
    assert payload["scheduler_resumes"] >= 0, payload
    assert payload["successor_check"] == {
        "window_seconds": helper.SUCCESSOR_WINDOW_SECONDS,
        "scheduler_invocations": 2,
        "flow_run_rows": 1,
    }, payload["successor_check"]

    # -- the two separate pinned model transitions on the SAME exact
    # schedule ID: each submitting exactly the pinned dump fields of
    # the typed action (``active`` plus the action's non-None empty
    # ``parameters`` default), each reporting a row updated, the
    # stored ``parameters`` value identical (empty) before and after
    # each transition — recorded as a boolean only — and the exact
    # flag read-back chain True -> False -> True, with the eligible
    # schedule shape byte-identical to the fixture's after both flips
    assert payload["deactivation"] == {
        "fields": list(helper.ROLLBACK_MODEL_UPDATE_FIELDS),
        "updated": True,
        "parameters_value_identical": True,
    }, payload["deactivation"]
    assert payload["reactivation"] == {
        "fields": list(helper.ROLLBACK_MODEL_UPDATE_FIELDS),
        "updated": True,
        "parameters_value_identical": True,
    }, payload["reactivation"]
    assert payload["active_flag_initial"] is True, payload
    assert payload["active_flag_after_deactivation"] is False, payload
    assert payload["active_flag_after_reactivation"] is True, payload
    assert (
        payload["schedule_shape_after_reactivation_matches_fixture"] is True
    ), payload

    # -- the inactive stage: the scheduler genuinely ran once and the
    # store provably held no flow-run row of any kind — so no new row,
    # no row attributed to this schedule, zero task-run rows, and no
    # pre-existing row any idempotency deduplication could have
    # suppressed an insert against
    assert payload["flow_run_rows_after_inactive_cycle"] == 0, payload
    assert payload["schedule_attributed_rows_after_inactive_cycle"] == 0, (
        payload
    )
    assert payload["counts_after_inactive_cycle"]["flow_run"] == 0, payload
    assert payload["counts_after_inactive_cycle"]["task_run"] == 0, payload

    # -- the resumed cycle: exactly one fresh row, attributed to the
    # same exact schedule ID, inside its own dynamic window
    assert payload["cycle_resumed"]["scheduled_time_bounds_ok"] is True, (
        payload["cycle_resumed"]
    )
    snapshot_resumed = datetime.fromisoformat(
        payload["cycle_resumed"]["snapshot_utc"]
    )
    resumed_run = payload["resumed_run"]
    assert set(resumed_run) == {
        "flow_run_id",
        "deployment_id",
        "schedule_id",
        "state_type",
        "scheduled_time_utc",
        "next_scheduled_start_time_utc",
        "auto_scheduled",
    }, resumed_run
    assert resumed_run["state_type"] == "SCHEDULED", resumed_run
    assert (
        resumed_run["deployment_id"] == fixture_ids["deployment_id"]
    ), resumed_run
    assert resumed_run["schedule_id"] == fixture_ids["schedule_id"], resumed_run
    assert resumed_run["auto_scheduled"] is True, resumed_run
    scheduled_resumed = datetime.fromisoformat(
        resumed_run["scheduled_time_utc"]
    )
    assert (
        snapshot_resumed.tzinfo is not None
        and scheduled_resumed.tzinfo is not None
    )
    assert snapshot_resumed < scheduled_resumed, (
        snapshot_resumed,
        scheduled_resumed,
    )
    assert scheduled_resumed <= snapshot_resumed + timedelta(
        seconds=_SCHEDULED_TIME_WINDOW_SECONDS
    ), (snapshot_resumed, scheduled_resumed)

    # -- the fresh read-only reader child: exactly the fixed
    # allow-listed fields, identical values, a clean network record,
    # and a store left unchanged by the read
    assert payload["reader_returncode"] == 0, payload
    assert payload["reader_reaped"] is True, payload
    reader_record = payload["reader_record"]
    assert set(reader_record) == {"rows", "counts"}, reader_record
    assert reader_record["counts"] == {"flow_run": 1, "task_run": 0}, (
        reader_record
    )
    assert len(reader_record["rows"]) == 1, reader_record
    for row in reader_record["rows"]:
        assert set(row) == set(helper.ROLLBACK_READER_ROW_FIELDS), row
    assert reader_record["rows"] == [
        {field: row[field] for field in helper.ROLLBACK_READER_ROW_FIELDS}
        for row in payload["scheduled_runs"]
    ], reader_record["rows"]
    reader_row = reader_record["rows"][0]
    assert reader_row["flow_run_id"] == resumed_run["flow_run_id"], reader_row
    assert reader_row["deployment_id"] == resumed_run["deployment_id"], (
        reader_row
    )
    assert reader_row["schedule_id"] == fixture_ids["schedule_id"], reader_row
    assert reader_row["state_type"] == "SCHEDULED", reader_row
    reader_meta = payload["reader_meta"]
    # Safe-output reader metadata only: the boolean clean-network flag,
    # the allowlisted environment NAMES, the cwd-isolation boolean
    # (checked inside the reader against its own redirected
    # HOME/TMPDIR — the path itself never emitted), and the
    # interpreter version.
    assert reader_meta["network_clean"] is True, reader_meta
    assert set(reader_meta["inherited_env_names"]) <= allowlist, reader_meta
    assert reader_meta["cwd_isolated"] is True, reader_meta
    # The same interpreter-identity guard at the second child boundary.
    assert reader_meta["python"] == sys.version, (
        reader_meta["python"],
        sys.version,
    )
    assert payload["counts_before_reader"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE
    ), payload
    assert payload["counts_after_reader"] == dict(
        helper.EXPECTED_COUNTS_STOP_RESUME_AFTER_RESUMED_CYCLE
    ), payload

    # -- the independent parent-side read agrees on the single row and
    # its schedule attribution, state, auto-scheduling, and timestamp
    assert store_run["flow_run_id"] == resumed_run["flow_run_id"], store_run
    assert store_run["deployment_id"] == resumed_run["deployment_id"], (
        store_run
    )
    assert store_run["state_type"] == "SCHEDULED", store_run
    assert store_run["auto_scheduled"] is True, store_run
    assert store_run["created_by"] == {
        "type": "SCHEDULE",
        "id": fixture_ids["schedule_id"],
    }, store_run["created_by"]
    assert datetime.fromisoformat(
        store_run["scheduled_time_utc"]
    ) == scheduled_resumed, (store_run, scheduled_resumed)

    # -- resource closure before the (already performed) root removal
    assert payload["docket_closed"] is True, payload
    assert payload["engine_disposed"] is True, payload
    assert payload["loop_cancel_cleanup"]["deadline_seconds"] > 0, payload
    assert payload["loop_is_closed"] is True, payload
    assert payload["non_daemon_stragglers"] == [], payload
    assert payload["network_violations"] == [], payload
    assert not state_root.exists(), "temporary root still present"

    # -- no secret, semantic claim, environment value, or path on any
    # scenario surface: every check reports a fixed label only, so a
    # failed check never prints the forbidden value itself. The
    # path-bearing pin values are covered by the temp-path tokens; the
    # SQLite URL prefix and the two ISO-8601 timer pin values are
    # banned directly (the numeric/boolean pin values are
    # indistinguishable from legitimate numeric evidence and are
    # covered by the boolean-only boundary recorder instead).
    scenario_surfaces = stdout + stderr + json.dumps(payload)
    for surface_label, forbidden in (
        ("temporary state-root path", str(state_root)),
        ("temporary parent path", str(tmp_path)),
        ("temporary SQLite URL prefix", "sqlite+aiosqlite:///"),
        ("scheduler minimum-time pin value", "PT0S"),
        ("scheduler maximum-time pin value", "PT5M"),
        ("fixture secret", FIXTURE_SECRET),
        ("semantic GREEN token", "GREEN"),
    ):
        assert forbidden not in scenario_surfaces, surface_label

    # -- domain separation: the fixture DomainJob, checkpoint prefix,
    # occurrence/projection digests, and the semantic-outcome sentinel
    # stay byte/value-identical around the whole scenario.
    assert _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    ) == business_before
    assert domain_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    assert _semantic_sentinel_snapshot() == semantic_before
    # The caller's cwd never moved into (or stayed inside) the root:
    # the comparison is reduced to a boolean against fixed text only,
    # so a failed assertion can never serialize either absolute path.
    assert (Path.cwd() == _MODULE_IMPORT_CWD) is True, (
        "stop-resume scenario must leave the caller's cwd unchanged"
    )


# -- the separate bounded Linux api-boundary scenario (V3-07C) ------------------


@requires_prefect_poc
def test_pinned_api_handler_schedule_update_deletes_only_eligible_future_auto_runs(
    tmp_path,
    external_network_guard,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen V3-07C fixture-only api-boundary scenario, as one
    # isolated two-child proof under the shared safe-output mode: the
    # NEW independent test-owned probe child (fresh temp root, empty
    # cwd, scrubbed env, pinned settings, fail-closed network guard —
    # the exact intact 05E3 process protections, loaded from the
    # frozen helper's exact source path) builds the smallest complete
    # synthetic fixture — one flow; one target deployment carrying the
    # named schedule (initially active) plus one second schedule; one
    # other deployment with its own schedule; six explicit synthetic
    # flow-run rows with explicit far-future (2100) and far-past
    # (2000) UTC timestamps — captures the bounded complete pre-state
    # over the exact owner scope read-only, then calls the genuine
    # in-process API handler
    # prefect.server.api.deployments.update_deployment_schedule exactly
    # ONCE with one typed DeploymentScheduleUpdate(active=False) action
    # scoped to the exact synthetic deployment and schedule IDs on the
    # fresh temporary SQLite DB interface (no HTTP/ASGI/TestClient/
    # server, no scheduler/Docket/Worker, no task or flow execution,
    # no clock faking or sleeps). The handler's OWN cleanup call
    # performs the deletion: the named schedule's future auto-scheduled
    # SCHEDULED run_count=0 row AND the second schedule's equivalent
    # row (both of the target deployment) are deleted — the measured
    # cleanup scope is deployment-wide even though only one schedule
    # was updated — while the same deployment's hand-created manual
    # future row, past auto-scheduled row, and AwaitingConcurrencySlot
    # non-eligible control row survive byte-identically, and the other
    # deployment's eligible row is fully protected. The typed action's
    # active commits on the exact named schedule only. The probe never
    # calls a deletion entry point or issues DELETE SQL (structurally
    # guarded). A mismatched deployment/schedule negative boundary is
    # deliberately omitted: it would require a second handler
    # invocation, and this scenario allows exactly one. Three
    # independent observers (probe child, fresh stdlib read-only reader
    # child, and this parent) agree on the endpoint state. Every
    # assertion carries a path/value-free argument. This
    # characterization claims only that handler-only cleanup
    # observation in this bounded fixture — never cancellation of
    # already-running work, recovery, D2 dispatch, C6A, production
    # switching, migration, or any cadence, readiness, or semantic
    # claim.
    occurrence = _fixture_occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    business_before = _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    )
    domain_before = (_digest(occurrence), _digest(projection))
    semantic_before = _semantic_sentinel_snapshot()

    helper = _load_probe_helper()
    probe = _load_api_boundary_probe()
    state_root = (tmp_path / _API_BOUNDARY_STATE_ROOT_DIR_NAME).resolve()
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only: inside the OS temp directory, outside the checkout —
    # disjoint from the repo data/ tree and the domain DB without
    # enumerating, statting, or opening anything inside them. Both
    # assertion arguments are fixed labels: no path is ever serialized
    # into a failure message of this scenario.
    assert state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), "api-boundary state root must live inside the OS temp directory"
    assert not state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), "api-boundary state root must live outside the checkout"
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    reader_cwd = state_root / _READER_CWD_DIR_NAME
    reader_cwd.mkdir()
    db_path = state_root / _DB_FILE_NAME
    expected_env_pins = helper.probe_env_pins(state_root, db_path)

    # The first explicit allowlist boundary of this scenario: the
    # api-boundary probe child receives only the structural names, with
    # HOME/TMPDIR redirected to its own temporary root — nothing else
    # is inherited, and the builder itself refuses any credential-like
    # entry without ever recording a value.
    child_environment = helper.minimal_child_environment(
        home=state_root, tmpdir=state_root
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(API_BOUNDARY_PROBE_PATH),
            "api-boundary",
            str(state_root),
            FIXTURE_SECRET,
        ],
        cwd=str(state_root),
        env=child_environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            stdout, stderr = process.communicate(
                timeout=_API_BOUNDARY_CHILD_DEADLINE_SECONDS
            )
        except subprocess.TimeoutExpired:
            process.kill()
            _reap_after_kill(process)
            pytest.fail(
                "api-boundary probe child exceeded the bounded "
                f"{_API_BOUNDARY_CHILD_DEADLINE_SECONDS} s monotonic "
                f"deadline (reaped={process.poll() is not None})"
            )
        assert process.poll() is not None, "api-boundary probe child not reaped"
        # Return code first, under this scenario's safe-output failure
        # discipline: the exact return code (with its signal note) and
        # fixed text only — never the child's raw stdout/stderr, a
        # traceback, an exception message, an environment value, a
        # path, a business payload, or logs. Any in-child failure
        # detail arrives only through the payload's safe error record
        # (fixed stage label plus exception class), asserted absent
        # below.
        assert process.returncode == 0, _api_boundary_child_failure_report(
            process.returncode
        )
        payload = _parse_api_boundary_payload(
            stdout, _api_boundary_child_failure_report(process.returncode)
        )
        assert "error" not in payload, payload["error"]

        # Independent parent-side store verification, before any
        # cleanup: the exact five-table shape of the api-boundary
        # endpoint, the four surviving rows with their full fixed
        # allow-listed fields, and the three schedule active flags.
        counts = _read_only_store_counts(db_path)
        assert counts == dict(
            probe.EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER
        ), counts
        store_rows = _read_only_07c_flow_runs(db_path)
        store_flags = _read_only_07c_schedule_flags(db_path)
    finally:
        # Every DB/loop resource is closed (asserted in the payload
        # below), the reader child is reaped, and this exact probe
        # handle is reaped — only then is the root removed, within a
        # finite monotonic bound, and nothing may survive it. The
        # bounded cleanup call itself is exact and unchanged; any
        # exception it raises is re-raised as this fixed path-free text
        # with its cause and context suppressed, so an OS cleanup
        # failure can never serialize a path onto any output surface.
        try:
            _remove_state_root_bounded(state_root)
        except Exception:
            raise AssertionError(
                "api-boundary temporary-root cleanup failed within its "
                "bounded retry window"
            ) from None

    # -- child-environment and protocol evidence: the shared
    # safe-output boundary recorder emitted only approved names and
    # booleans — never an environment value or filesystem path
    assert payload["platform"] == "linux", payload["platform"]
    assert payload["cwd_isolated"] is True, payload
    # Interpreter identity at the probe boundary (the same fail-closed
    # guard as the 05E3 scenario).
    assert payload["python"] == sys.version, (
        payload["python"],
        sys.version,
    )
    allowlist = set(helper.CHILD_ENV_ALLOWLIST_NAMES)
    assert set(payload["inherited_env_names"]) <= allowlist, payload
    assert payload["cleared_env_names"] == [], payload
    assert payload["scrubbed_prefect_vars"] == [], payload
    # The pin NAMES only, plus the boolean that the exact pin contract
    # held inside the child — the path-bearing pin values stay inside
    # the child and are never emitted.
    assert payload["env_pin_names"] == sorted(expected_env_pins), payload
    assert payload["env_pins_held"] is True, payload
    assert payload["api_url_unset"] is True, payload
    assert payload["db_url_is_expected_temp_sqlite"] is True, payload

    # -- the handler identity and the single-invocation evidence: the
    # exact pinned API module and function names (fixed labels), a
    # genuine coroutine function, exactly one call, and the pinned
    # handler's no-content success return
    assert payload["handler_module"] == probe.HANDLER_MODULE_NAME, payload
    assert payload["handler_qualname"] == probe.HANDLER_FUNCTION_NAME, (
        payload
    )
    assert payload["handler_is_coroutine_function"] is True, payload
    assert payload["handler_calls"] == 1, payload
    assert payload["handler_returned_none"] is True, payload

    # -- the typed action evidence: the exact pinned dump fields of the
    # action (``active`` plus the action's non-None empty
    # ``parameters`` default) and the deactivation value
    assert payload["action_fields"] == list(
        helper.ROLLBACK_MODEL_UPDATE_FIELDS
    ), payload["action_fields"]
    assert payload["action_active_value"] is False, payload

    # -- fixture identity and the store shape at each observation point
    fixture_ids = payload["fixture_ids"]
    assert set(fixture_ids) == {
        "flow_id",
        "target_deployment_id",
        "named_schedule_id",
        "second_schedule_id",
        "other_deployment_id",
        "other_deployment_schedule_id",
    }, fixture_ids
    assert fixture_ids == {
        "flow_id": str(probe.FLOW_ID),
        "target_deployment_id": str(probe.TARGET_DEPLOYMENT_ID),
        "named_schedule_id": str(probe.NAMED_SCHEDULE_ID),
        "second_schedule_id": str(probe.SECOND_SCHEDULE_ID),
        "other_deployment_id": str(probe.OTHER_DEPLOYMENT_ID),
        "other_deployment_schedule_id": str(
            probe.OTHER_DEPLOYMENT_SCHEDULE_ID
        ),
    }, fixture_ids
    assert payload["counts_fixture"] == dict(
        probe.EXPECTED_COUNTS_API_BOUNDARY_FIXTURE
    ), payload
    assert payload["counts_after_handler"] == dict(
        probe.EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER
    ), payload
    assert payload["counts_before_reader"] == dict(
        probe.EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER
    ), payload
    assert payload["counts_after_reader"] == dict(
        probe.EXPECTED_COUNTS_API_BOUNDARY_AFTER_HANDLER
    ), payload

    # -- the expected six-row pre-state and four-row post-state, fully
    # determined by the frozen synthetic constants
    future_iso = probe.FUTURE_RUN_TIME.isoformat()
    past_iso = probe.PAST_RUN_TIME.isoformat()

    def _expected_row(
        run_id: str,
        deployment_id: str,
        schedule_id: str | None,
        created_by_type: str | None,
        state_name: str,
        time_iso: str,
        auto_scheduled: bool,
    ) -> dict:
        return {
            "flow_run_id": run_id,
            "deployment_id": deployment_id,
            "schedule_id": schedule_id,
            "created_by_type": created_by_type,
            "state_type": "SCHEDULED",
            "state_name": state_name,
            "run_count": 0,
            "auto_scheduled": auto_scheduled,
            "next_scheduled_start_time_utc": time_iso,
        }

    def _sort_key(row: dict) -> tuple[str, str]:
        return (
            row["next_scheduled_start_time_utc"],
            row["flow_run_id"],
        )
    expected_pre = sorted(
        (
            _expected_row(
                str(probe.RUN_ELIGIBLE_NAMED_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.NAMED_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_ELIGIBLE_SECOND_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.SECOND_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_MANUAL_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                None,
                None,
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                False,
            ),
            _expected_row(
                str(probe.RUN_PAST_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.NAMED_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                past_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_AWAITING_SLOT_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.NAMED_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_AWAITING_CONCURRENCY_SLOT,
                future_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_OTHER_DEPLOYMENT_ID),
                str(probe.OTHER_DEPLOYMENT_ID),
                str(probe.OTHER_DEPLOYMENT_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                True,
            ),
        ),
        key=_sort_key,
    )
    expected_post = sorted(
        (
            _expected_row(
                str(probe.RUN_MANUAL_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                None,
                None,
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                False,
            ),
            _expected_row(
                str(probe.RUN_PAST_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.NAMED_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                past_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_AWAITING_SLOT_ID),
                str(probe.TARGET_DEPLOYMENT_ID),
                str(probe.NAMED_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_AWAITING_CONCURRENCY_SLOT,
                future_iso,
                True,
            ),
            _expected_row(
                str(probe.RUN_OTHER_DEPLOYMENT_ID),
                str(probe.OTHER_DEPLOYMENT_ID),
                str(probe.OTHER_DEPLOYMENT_SCHEDULE_ID),
                "SCHEDULE",
                probe.STATE_NAME_SCHEDULED,
                future_iso,
                True,
            ),
        ),
        key=_sort_key,
    )

    # -- the bounded complete pre-state over the exact owner scope:
    # exactly the six frozen synthetic rows with their exact frozen
    # field values, and all three schedules initially active
    assert payload["pre_state_rows"] == expected_pre, payload[
        "pre_state_rows"
    ]
    assert payload["schedule_active_flags_pre"] == {
        str(probe.NAMED_SCHEDULE_ID): True,
        str(probe.SECOND_SCHEDULE_ID): True,
        str(probe.OTHER_DEPLOYMENT_SCHEDULE_ID): True,
    }, payload["schedule_active_flags_pre"]

    # -- the measured cleanup: exactly the two eligible future
    # auto-scheduled SCHEDULED run_count=0 rows of the TARGET
    # DEPLOYMENT are deleted (the named schedule's own row AND the
    # second schedule's row — the scope is deployment-wide although
    # only the named schedule was updated); every surviving row is
    # byte-identical on the whole fixed allow-listed field set
    assert payload["deleted_row_labels"] == [
        probe.ROW_LABEL_ELIGIBLE_NAMED,
        probe.ROW_LABEL_ELIGIBLE_SECOND,
    ], payload["deleted_row_labels"]
    assert payload["preserved_row_labels"] == [
        probe.ROW_LABEL_MANUAL,
        probe.ROW_LABEL_PAST,
        probe.ROW_LABEL_AWAITING_SLOT,
        probe.ROW_LABEL_OTHER_DEPLOYMENT,
    ], payload["preserved_row_labels"]
    assert payload["post_state_rows"] == expected_post, payload[
        "post_state_rows"
    ]
    assert payload["preserved_rows_identical"] is True, payload
    pre_ids = {row["flow_run_id"] for row in payload["pre_state_rows"]}
    post_ids = {row["flow_run_id"] for row in payload["post_state_rows"]}
    assert pre_ids - post_ids == {
        str(probe.RUN_ELIGIBLE_NAMED_ID),
        str(probe.RUN_ELIGIBLE_SECOND_ID),
    }, sorted(pre_ids - post_ids)
    assert post_ids <= pre_ids, sorted(post_ids - pre_ids)

    # -- the typed action committed on the EXACT named schedule only:
    # its flag flipped True -> False while the second schedule of the
    # same deployment and the other deployment's schedule stayed
    # active
    assert payload["schedule_active_flags_after_handler"] == {
        str(probe.NAMED_SCHEDULE_ID): False,
        str(probe.SECOND_SCHEDULE_ID): True,
        str(probe.OTHER_DEPLOYMENT_SCHEDULE_ID): True,
    }, payload["schedule_active_flags_after_handler"]
    assert payload["named_schedule_active_committed_false"] is True, payload

    # -- the fresh read-only reader child: exactly the fixed
    # allow-listed fields for the four surviving rows, the same three
    # schedule flags, the two store counts, a clean network record,
    # and a store left unchanged by the read
    assert payload["reader_returncode"] == 0, payload
    assert payload["reader_reaped"] is True, payload
    reader_record = payload["reader_record"]
    assert set(reader_record) == {
        "rows",
        "schedule_active_flags",
        "counts",
    }, reader_record
    assert reader_record["counts"] == {"flow_run": 4, "task_run": 0}, (
        reader_record
    )
    for row in reader_record["rows"]:
        assert set(row) == set(probe.API_BOUNDARY_READER_ROW_FIELDS), row
    assert reader_record["rows"] == [
        {field: row[field] for field in probe.API_BOUNDARY_READER_ROW_FIELDS}
        for row in payload["post_state_rows"]
    ], reader_record["rows"]
    assert reader_record["schedule_active_flags"] == (
        payload["schedule_active_flags_after_handler"]
    ), reader_record["schedule_active_flags"]
    reader_meta = payload["reader_meta"]
    # Safe-output reader metadata only: the boolean clean-network flag,
    # the allowlisted environment NAMES, the cwd-isolation boolean
    # (checked inside the reader against its own redirected
    # HOME/TMPDIR — the path itself never emitted), and the
    # interpreter version.
    assert reader_meta["network_clean"] is True, reader_meta
    assert set(reader_meta["inherited_env_names"]) <= allowlist, reader_meta
    assert reader_meta["cwd_isolated"] is True, reader_meta
    # The same interpreter-identity guard at the second child boundary.
    assert reader_meta["python"] == sys.version, (
        reader_meta["python"],
        sys.version,
    )

    # -- the independent parent-side read agrees on the four surviving
    # rows (every fixed allow-listed field) and the three schedule
    # flags
    assert store_rows == payload["post_state_rows"], store_rows
    assert store_flags == payload["schedule_active_flags_after_handler"], (
        store_flags
    )

    # -- import-boundary and resource-closure evidence before the
    # (already performed) root removal: no serving surface was even
    # imported, no prefect.server.services module (or submodule) was
    # even imported (the child's fail-closed boolean, re-asserted
    # here), no events client was ever instantiated, the engine is
    # disposed, the retained loop is PROVEN closed, no non-daemon
    # straggler thread exists, and the network guard stayed clean
    assert payload["forbidden_modules_present"] == [], payload
    assert payload["prefect_service_modules_absent"] is True, payload
    assert payload["events_client_trap_modules"], payload
    assert payload["events_client_instantiations"] == 0, payload
    assert payload["engine_disposed"] is True, payload
    assert payload["loop_cancel_cleanup"]["deadline_seconds"] > 0, payload
    assert payload["loop_is_closed"] is True, payload
    assert payload["non_daemon_stragglers"] == [], payload
    assert payload["network_violations"] == [], payload
    assert not state_root.exists(), "temporary root still present"

    # -- no secret, semantic claim, environment value, or path on any
    # scenario surface: every check reports a fixed label only, so a
    # failed check never prints the forbidden value itself. The
    # path-bearing pin values are covered by the temp-path tokens; the
    # SQLite URL prefix and the two ISO-8601 timer pin values are
    # banned directly (the numeric/boolean pin values are
    # indistinguishable from legitimate numeric evidence and are
    # covered by the boolean-only boundary recorder instead).
    scenario_surfaces = stdout + stderr + json.dumps(payload)
    for surface_label, forbidden in (
        ("temporary state-root path", str(state_root)),
        ("temporary parent path", str(tmp_path)),
        ("temporary SQLite URL prefix", "sqlite+aiosqlite:///"),
        ("scheduler minimum-time pin value", "PT0S"),
        ("scheduler maximum-time pin value", "PT5M"),
        ("fixture secret", FIXTURE_SECRET),
        ("semantic GREEN token", "GREEN"),
    ):
        assert forbidden not in scenario_surfaces, surface_label

    # -- domain separation: the fixture DomainJob, checkpoint prefix,
    # occurrence/projection digests, and the semantic-outcome sentinel
    # stay byte/value-identical around the whole scenario.
    assert _business_snapshot(
        occurrence.parent_job, occurrence.checkpoints
    ) == business_before
    assert domain_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    assert _semantic_sentinel_snapshot() == semantic_before
    # The caller's cwd never moved into (or stayed inside) the root:
    # the comparison is reduced to a boolean against fixed text only,
    # so a failed assertion can never serialize either absolute path.
    assert (Path.cwd() == _MODULE_IMPORT_CWD) is True, (
        "api-boundary scenario must leave the caller's cwd unchanged"
    )


# -- the separate bounded SQLite scratch-restore scenario (V3-07D) ------------


@requires_prefect_poc
def test_prefect_operational_store_online_backup_restores_to_independent_scratch(
    tmp_path,
    external_network_guard,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    """Verify one committed Prefect schedule/run snapshot in a scratch backup.

    The existing 05E3 probe is the only producer: its one bounded
    scheduler call creates the test-owned SCHEDULED row. The scenario
    then uses SQLite's online backup API, independently reads both
    databases in read-only mode, and changes only the scratch schedule
    as a negative isolation contrast. It says nothing about concurrent
    writers or crash recovery.
    """

    helper = _load_probe_helper()
    state_root = (tmp_path / "v3-07d-scratch-restore-root").resolve()
    state_root.mkdir()
    root_is_inside_os_temp = state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    )
    root_is_outside_checkout = not state_root.is_relative_to(PROJECT_ROOT.resolve())
    assert root_is_inside_os_temp, "V3-07D root was outside the OS temporary directory"
    assert root_is_outside_checkout, "V3-07D root overlapped the checkout"
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    (state_root / _READER_CWD_DIR_NAME).mkdir()
    db_path = state_root / _DB_FILE_NAME
    scratch_path = state_root / "scratch-restore.db"
    expected_env_pins = helper.probe_env_pins(state_root, db_path)
    child_environment = helper.minimal_child_environment(
        home=state_root, tmpdir=state_root
    )
    process: subprocess.Popen | None = None
    source_connection: sqlite3.Connection | None = None

    def read_snapshot(connection: sqlite3.Connection) -> dict:
        counts = {
            table: int(
                connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            )
            for table in (
                "flow",
                "deployment",
                "deployment_schedule",
                "flow_run",
                "task_run",
            )
        }
        schedule_columns = tuple(
            row[1]
            for row in connection.execute("PRAGMA table_info(deployment_schedule)")
        )
        flow_run_columns = tuple(
            row[1] for row in connection.execute("PRAGMA table_info(flow_run)")
        )
        schedules = tuple(
            connection.execute(
                "SELECT * FROM deployment_schedule ORDER BY id"
            ).fetchall()
        )
        flow_runs = tuple(
            connection.execute("SELECT * FROM flow_run ORDER BY id").fetchall()
        )
        return {
            "counts": counts,
            "schedule_columns": schedule_columns,
            "flow_run_columns": flow_run_columns,
            "schedules": schedules,
            "flow_runs": flow_runs,
        }

    try:
        process = subprocess.Popen(
            [
                sys.executable,
                str(PROBE_HELPER_PATH),
                "probe",
                str(state_root),
                FIXTURE_SECRET,
            ],
            cwd=str(isolated_cwd),
            env=child_environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            stdout, _stderr = process.communicate(timeout=_PROBE_CHILD_DEADLINE_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            _reap_after_kill(process)
            pytest.fail("V3-07D source producer exceeded its bounded deadline")
        assert process.poll() is not None, "V3-07D source producer was not reaped"
        assert process.returncode == 0, "V3-07D source producer failed"
        records = [
            line[len(PROBE_RESULT_MARK) :]
            for line in stdout.splitlines()
            if line.startswith(PROBE_RESULT_MARK)
        ]
        assert len(records) == 1, "V3-07D source evidence was incomplete"
        try:
            payload = json.loads(records[0])
        except (TypeError, ValueError):
            pytest.fail("V3-07D source evidence was malformed")
        producer_reported_successfully = "error" not in payload
        assert producer_reported_successfully, "V3-07D source producer reported failure"
        producer_settings_match = payload["env_pins"] == dict(
            sorted(expected_env_pins.items())
        )
        assert producer_settings_match, "V3-07D source producer settings did not match"
        producer_network_is_clean = payload["network_violations"] == []
        assert producer_network_is_clean, (
            "V3-07D source producer recorded a network violation"
        )
        assert payload["worker_closed"] is True, "V3-07D source worker remained open"
        assert payload["docket_closed"] is True, "V3-07D source Docket remained open"
        assert payload["engine_disposed"] is True, "V3-07D source engine remained open"
        assert payload["loop_is_closed"] is True, (
            "V3-07D source event loop remained open"
        )
        assert payload["counts_after_scheduler"] == dict(
            helper.EXPECTED_COUNTS_AFTER_SCHEDULER
        ), "V3-07D source producer counts did not match"
        run_evidence = payload["scheduled_run"]
        fixture_ids = payload["fixture_ids"]
        assert run_evidence["state_type"] == "SCHEDULED", (
            "V3-07D source run was not pending"
        )
        assert run_evidence["deployment_id"] == fixture_ids["deployment_id"], (
            "V3-07D source run deployment did not match"
        )
        assert run_evidence["schedule_id"] == fixture_ids["schedule_id"], (
            "V3-07D source run schedule did not match"
        )
        assert run_evidence["created_by_type"] == "SCHEDULE", (
            "V3-07D source run origin did not match"
        )
        assert run_evidence["created_by_id"] == fixture_ids["schedule_id"], (
            "V3-07D source run origin ID did not match"
        )
        assert run_evidence["auto_scheduled"] is True, (
            "V3-07D source run was not marked auto-scheduled"
        )

        # The source connection stays open across online backup. Its
        # committed evidence came from the bounded Prefect scheduler
        # producer above; this fixture makes no concurrent-write claim.
        source_uri = db_path.as_uri() + "?mode=ro"
        try:
            source_connection = sqlite3.connect(source_uri, uri=True)
            source_before = read_snapshot(source_connection)
            assert source_before["counts"] == {
                "flow": 1,
                "deployment": 1,
                "deployment_schedule": 1,
                "flow_run": 1,
                "task_run": 0,
            }, "V3-07D source store counts did not match"
            assert len(source_before["schedules"]) == 1, (
                "V3-07D source schedule count did not match"
            )
            assert len(source_before["flow_runs"]) == 1, (
                "V3-07D source run count did not match"
            )
            assert "schedule" in source_before["schedule_columns"], (
                "V3-07D schedule expression was unavailable"
            )
            assert "active" in source_before["schedule_columns"], (
                "V3-07D schedule state was unavailable"
            )
            assert "id" in source_before["schedule_columns"], (
                "V3-07D schedule identity was unavailable"
            )
            assert "state_type" in source_before["flow_run_columns"], (
                "V3-07D run state was unavailable"
            )
            assert "expected_start_time" in source_before["flow_run_columns"], (
                "V3-07D run time was unavailable"
            )
            schedule_row = dict(
                zip(
                    source_before["schedule_columns"],
                    source_before["schedules"][0],
                    strict=True,
                )
            )
            run_row = dict(
                zip(
                    source_before["flow_run_columns"],
                    source_before["flow_runs"][0],
                    strict=True,
                )
            )
            schedule_value = schedule_row["schedule"]
            if isinstance(schedule_value, str):
                schedule_value = json.loads(schedule_value)
            assert schedule_row["id"] == fixture_ids["schedule_id"], (
                "V3-07D source schedule identity did not match"
            )
            assert schedule_row["deployment_id"] == fixture_ids["deployment_id"], (
                "V3-07D source schedule deployment did not match"
            )
            assert schedule_row["active"] in (True, 1), (
                "V3-07D source schedule was inactive"
            )
            assert schedule_value["cron"] == helper.FIXTURE_CRON, (
                "V3-07D source schedule expression did not match"
            )
            assert schedule_value["timezone"] == helper.FIXTURE_TIMEZONE, (
                "V3-07D source schedule timezone did not match"
            )
            assert run_row["id"] == run_evidence["flow_run_id"], (
                "V3-07D source run identity did not match"
            )
            assert run_row["deployment_id"] == fixture_ids["deployment_id"], (
                "V3-07D source run deployment did not match"
            )
            assert run_row["state_type"] == "SCHEDULED", (
                "V3-07D source run was not pending"
            )
            assert run_row["auto_scheduled"] in (True, 1), (
                "V3-07D source run was not marked auto-scheduled"
            )
            created_by = run_row["created_by"]
            if isinstance(created_by, str):
                created_by = json.loads(created_by)
            assert created_by["type"] == "SCHEDULE", (
                "V3-07D source run origin did not match"
            )
            assert created_by["id"] == fixture_ids["schedule_id"], (
                "V3-07D source run origin ID did not match"
            )
            expected_start = datetime.fromisoformat(str(run_row["expected_start_time"]))
            if expected_start.utcoffset() is None:
                expected_start = expected_start.replace(tzinfo=UTC)
            else:
                expected_start = expected_start.astimezone(UTC)
            assert expected_start.utcoffset() == timedelta(0), (
                "V3-07D source run time was not UTC"
            )
            assert expected_start.isoformat() == run_evidence["scheduled_time_utc"], (
                "V3-07D source run time did not match scheduler evidence"
            )

            # This is the SQLite online-backup API, never a file copy.
            scratch_writer = sqlite3.connect(scratch_path)
            try:
                source_connection.backup(scratch_writer)
            finally:
                scratch_writer.close()

            assert scratch_path.is_file(), "V3-07D scratch backup was not created"
            source_and_scratch_are_distinct = not os.path.samefile(
                db_path, scratch_path
            )
            assert source_and_scratch_are_distinct, (
                "V3-07D scratch and source were the same file"
            )
            scratch_uri = scratch_path.as_uri() + "?mode=ro"
            try:
                scratch_reader = sqlite3.connect(scratch_uri, uri=True)
                try:
                    quick_check = tuple(
                        row[0] for row in scratch_reader.execute("PRAGMA quick_check")
                    )
                    scratch_snapshot = read_snapshot(scratch_reader)
                finally:
                    scratch_reader.close()
                assert quick_check == ("ok",), "V3-07D scratch quick_check failed"
                scratch_matches_source = scratch_snapshot == source_before
                assert scratch_matches_source, (
                    "V3-07D source and scratch snapshots differed"
                )
            except sqlite3.Error:
                raise AssertionError("V3-07D scratch read failed") from None

            # Change only this test-created scratch DB after parity was
            # established; the source's schedule remains active.
            scratch_writer = sqlite3.connect(scratch_path)
            try:
                update = scratch_writer.execute(
                    "UPDATE deployment_schedule SET active = 0 WHERE id = ?",
                    (fixture_ids["schedule_id"],),
                )
                scratch_writer.commit()
                assert update.rowcount == 1, "V3-07D scratch contrast missed"
            finally:
                scratch_writer.close()
            source_reader = sqlite3.connect(source_uri, uri=True)
            try:
                source_after = read_snapshot(source_reader)
            finally:
                source_reader.close()
            scratch_reader = sqlite3.connect(scratch_uri, uri=True)
            try:
                scratch_after = read_snapshot(scratch_reader)
                quick_check_after = tuple(
                    row[0] for row in scratch_reader.execute("PRAGMA quick_check")
                )
            finally:
                scratch_reader.close()
            source_unchanged = source_after == source_before
            assert source_unchanged, "V3-07D scratch mutation changed the source"
            assert scratch_after["schedules"][0][
                source_after["schedule_columns"].index("active")
            ] in (False, 0), "V3-07D scratch contrast was not isolated"
            assert quick_check_after == ("ok",), (
                "V3-07D scratch contrast damaged the DB"
            )
        except sqlite3.Error:
            raise AssertionError("V3-07D SQLite operation failed") from None
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            _reap_after_kill(process)
        if source_connection is not None:
            source_connection.close()
        try:
            _remove_state_root_bounded(state_root)
        except Exception:
            raise AssertionError("V3-07D temporary-root cleanup failed") from None
