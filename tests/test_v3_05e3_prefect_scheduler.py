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
