"""Hermetic fixture-only characterization of the V3-05A Prefect POC.

Implements the acceptance matrix of the frozen boundary ADR
``docs/architecture/2026-10-25-v3-05a-prefect-local-operational-poc-adr.md``
against ``trader/runtime/sidecar_prefect_poc.py``:

- a fixture port returning one existing immutable V3 continuation
  projection value: flow/task completes, the observation is
  inspectable, and the fixture DomainJob snapshot plus checkpoint
  prefix stay byte/value-equal before and after;
- a fixture port raising a fixed exception: failure is observable as
  failed, the exception surface carries no fixture secret, and after
  the V3-05C frozen bound exactly one retry runs — the initial attempt
  plus that single retry, never a third call or recovery;
- a deterministic fixture-bounded deadline: the timeout/failure is
  observable in the run result/state — the portable timeout
  contract, because the fixture owns the deadline and needs no
  platform-specific interruption — plus a characterization of the
  native task bound that claims no uniform outcome: the pinned
  version's sync cancellation is an unconditional no-op on Windows
  (its cancellation module yields a null scope for every sync scope
  there), while the official docs and its POSIX alarm scope allow
  interrupting blocking work from the main thread, so the exact-head
  CI run demonstrates each platform's actual behavior;
- ambient runtime isolation: one fresh temporary Prefect state root
  (a managed TemporaryDirectory removed — and asserted removed —
  after the ephemeral loopback Prefect process stops), every ambient
  ``PREFECT_*`` override scrubbed before the first Prefect import
  and exactly five pinned values set instead (temp
  ``PREFECT_HOME``, a temp ``PREFECT_PROFILES_PATH`` holding an
  explicit local ephemeral-only test profile — a pin over PROFILE
  DISCOVERY only: the pinned Prefect 3.8.8 also builds dotenv
  (``.env``), ``prefect.toml``, and ``Path("pyproject.toml")``
  pydantic settings sources against the process cwd at every
  settings construction, independently of the profiles path, so
  scrubbing the environment cannot stop a caller's ``.env`` or
  project config from being consumed as settings — which is why
  every Prefect settings construction (the first Prefect imports
  and every flow/task invocation, where the ephemeral subprocess
  inherits the cwd and builds its own settings) runs from an
  isolated empty cwd inside the temporary root, with the caller's
  cwd restored as each boundary ends so no unrelated test ever runs
  from there — analytics
  off, UI off, server API host ``127.0.0.1`` with a dynamic port;
  the caller's environment is restored only after the ephemeral
  process has stopped and the temporary root is removed, so it is
  never left pointing at a deleted path — and a teardown step that
  fails surfaces its primary error with the run pins scrubbed
  rather than left naming a partially removed root — and an import
  that fails after the scrub, before any session fixture exists,
  aborts through the same order in compressed form: the caller's
  cwd comes back first (Windows cannot remove the current
  directory), the fresh root
  is removed, the caller's exact environment is restored, and the
  identical import error re-raises), the background
  API log and
  event workers drained while the ephemeral process still serves
  them (their interpreter-exit drain would otherwise retry the last
  batch against the stopped server and stall process exit after the
  summary prints), a non-loopback socket guard, a repo ``data/``
  open audit guard, and a repository-tree sentinel that prunes
  ``data/`` (and bookkeeping directories) before traversal — never
  listing, statting, or opening anything inside them — proving no
  repo-local state or artifacts;
- dependency/import boundary: the production package requires no
  Prefect, pure domain imports load no Prefect, no production module
  imports the adapter, and the adapter surface stays frozen at one
  port, one task, one flow.

Prefect COMPLETED, process exit, and any task/flow result are
operational observations only: nothing here advances a DomainJob or
checkpoint, and no semantic outcome is created, validated, upgraded,
or verified — any green value stays an unverified claim (g1, L-015).

The Prefect-dependent tests skip when the optional ``v3-prefect-poc``
extra is absent (e.g. the full suite without the extra): the extra is
installed by the focused POC CI job, which is where these tests run.
They skip identically — before any Prefect import, from installed
distribution metadata alone — when the ambient
Prefect/FastAPI/SQLAlchemy trio falls outside the extra's pinned
window (exactly Prefect 3.8.8 with ``fastapi>=0.139,<0.155`` and
exactly ``sqlalchemy==2.0.44``), so a stale FastAPI — or the ambient
SQLAlchemy a full-suite ``.[dev]``-only install leaves in the shared
persistent environment, which breaks the pinned server's schedule
bulk DML at runtime — cannot crash this module's collection or fail
mid-characterization. The static boundary tests run everywhere.

V3-05B (ADR
``docs/architecture/2026-10-25-v3-05b-prefect-runtime-store-history-adr.md``)
extends this module with the two-process terminal-history
characterization: a writer child creates one completed and one failed
fixture run against a fresh explicit Prefect runtime state root and
exits naturally; a fresh reader child — scrubbed of every inherited
``PREFECT_*`` override, started inside a hostile configured working
directory with hostile overrides injected into its own environment,
and pinned to the same root — reads both runs' stable identity,
terminal states, and safe failure text back through the adapter's
additive read-only ``read_local_terminal_history`` surface, with the
ephemeral loopback service each child starts observed, loopback-only,
and reaped before exit. The reader surface deliberately exposes no
run parameters: the pinned Prefect persists flow-run parameters
including the serialized injected port object in the local store, so
the synthetic secret marker must stay absent from every reader-visible
surface (asserted on all record text and both children's output).

Five Codex exact-head review revisions are folded into the same
scenario: the children load the adapter from its exact source file —
never by importing the ``trader`` package, whose initializer parses
the repo-root ``.env.local`` at import time — and the repository-open
audit explicitly rejects ``.env.local``; the reader surface takes no
argument at all (no caller-controlled flow selector — the query is
bound to the POC flow name); the writer also persists one
deliberately nonterminal SCHEDULED flow run (created, never executed)
and both children's reads must exclude it, every returned state type
belonging to the adapter's frozen terminal set; read-only sqlite
counts of the ``flow``/``flow_run``/``task_run`` tables under the
temporary Prefect DB path, captured after the writer exits and again
after the reader exits, must be equal (the reader mutates nothing in
the store); and the physical store separation is explicit pre-launch:
the resolved runtime state root is asserted, before either child
starts and purely on resolved paths, to lie inside
``Path(tempfile.gettempdir()).resolve()`` and outside
``PROJECT_ROOT.resolve()`` — which also makes it disjoint from the
repo ``data/`` tree and the domain DB without enumerating, statting,
or opening anything inside them.

V3-05C (ADR
``docs/architecture/2026-10-25-v3-05c-prefect-fixture-retry-isolation-adr.md``)
adds the bounded operational retry characterization on top of the same
hermetic boundary: the adapter task now carries the frozen strictly
finite setting of at most one retry after the initial attempt (at most
two total port calls) with a deterministic zero delay, and the tests
prove the three frozen scenarios — a transient attempt-one failure
recovered by exactly that one retry, a fixed always-failing port
stopping at the bound with its terminal FAILED flow/task state and
safe fixed failure text readable through the 05B reader (its existing
surface extended only by the permitted ``run_count`` scalar; every
other reader boundary unchanged), and
an independent sibling invocation completing and remaining readable in
the same isolated store despite the exhausted failure — while the
immutable fixture DomainJob snapshot and checkpoint prefix stay
byte/value-equal around every scenario. The evidence that Prefect
itself recorded the bounded attempts is the row's own integer
``run_count`` — the one additive field the revised 05C ADR permits on
the reader's existing immutable record, copied from the same rows its
two unchanged queries already return (task runs record 2 after the
one retry, 1 on a first-attempt success; flow runs record 1 — the
bound retries the task attempt, never the flow) — so no
intermediate-attempt status is claimed and no assertion rests on the
fake counter alone; the
pinned-engine facts the scenarios rely on (every failed attempt
consumes the bound with no exception classifier; a zero delay
transitions the task run straight to an immediate RUNNING-type
``Retrying`` state; the retry re-runs the same task run, adding no
second task-run row) were measured before implementation with a
standalone probe outside the repository.

V3-05D (ADR
``docs/architecture/2026-10-25-v3-05d-prefect-interruption-characterization-adr.md``)
adds the process-interruption characterization on top of the same
hermetic boundary: one test-owned writer child — spawned as its own
process-group/session leader, with the exact group membership (the
writer and the Prefect ephemeral API service alone) verified through
``/proc`` before anything is interrupted — runs the POC flow against an
injected read-only fake port that records exactly one entry into a
fixed marker file and then blocks forever. The parent issues one
abrupt interruption to exactly that test-owned process group (one
signal reaps writer and service together), with every wait bounded and
every owned process and group verified gone before the store is opened
or the temporary root removed; the reader interpreter runs in its own
equally owned group so a bounded timeout can never orphan its service.
Cleanup and the finalizer re-signal only a retained owned group and
verify it empty — never a bare reported service PID — an owned group
that cannot be reaped fails closed with the temporary root preserved
for diagnosis, and every known retained PID is additionally verified
not alive after group cleanup, so an escaped or reused PID fails
closed the same way. A fresh reader on the same isolated root then
invokes only the existing parameter-free terminal-only reader
``read_local_terminal_history``: the interrupted run — present in the
raw store in a nonterminal state, measured without naming a state
type, with at most one strictly nonterminal task-run row (the pinned
engine persists sync task-run state lazily; the count at the block
point measured both zero and one across platforms) — is absent from
every returned terminal record (an empty terminal result is an
observation, never success; the reader child is the UNMODIFIED 05B
two-process reader program, launched in its own equally owned
session), the
marker still records exactly one entry (no automatic replay; the reader
adds no calls), the store is logically unchanged across the reader, and
the whole fixture occurrence, its continuation projection, and the
DomainJob/checkpoint snapshot stay digest-equal with no semantic marker
on any scenario surface. The scenario runs only where the disposable
probe proved ownership — POSIX sessions/groups with ``/proc``; on
Windows a venv ``python.exe`` trampoline splits the interpreter PID
from the Popen PID (measured by that probe), so the test skips before
any side effect rather than stop a process by an identity it cannot
re-verify. This is a process-interruption characterization only: no
Prefect ``CRASHED`` claim, no business crash recovery, no
resume/retry/idempotency guarantee, and no DomainJob/checkpoint
progress is claimed or implied.
"""

import ast
import builtins
import errno
import hashlib
import importlib.metadata
import importlib.util
import inspect
import json
import os
import pickle
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarContinuationProjection,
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

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPO_DATA_ROOT = PROJECT_ROOT / "data"

#: The caller's cwd at module import, before any Prefect boundary
#: runs: every ``_isolated_prefect_cwd`` exit restores it, so tests
#: can prove no boundary left the process running from the temporary
#: state root.
_MODULE_IMPORT_CWD = Path.cwd()

#: Sentinel held only inside fixture objects; no failure surface may
#: ever render it.
FIXTURE_SECRET = "v3-05a-fixture-secret-5f2c9b-not-for-any-surface"

FIXED_READ_FAILURE_TEXT = "fixed fixture continuation read failure"
BOUNDED_DEADLINE_TEXT = "fixed fixture bounded continuation read deadline elapsed"

#: The only ``PREFECT_*`` variables the run may carry: every other
#: ambient Prefect override — API/database/cloud connection URLs,
#: server hosts or ports, profile selections, keys, telemetry — is
#: scrubbed before the first Prefect import so no user configuration
#: can route run state outside the temporary root or bind beyond
#: loopback. Environment scrubbing alone is NOT sufficient: the
#: cwd-relative ``.env``/``prefect.toml``/``pyproject.toml``
#: settings sources Prefect builds at every settings construction
#: never consult ``PREFECT_*`` names at all — that isolation is
#: ``_isolated_prefect_cwd``'s job.
_PREFECT_TEST_ENV_ALLOWLIST = frozenset(
    {
        "PREFECT_HOME",
        "PREFECT_PROFILES_PATH",
        "PREFECT_SERVER_ANALYTICS_ENABLED",
        "PREFECT_UI_ENABLED",
        "PREFECT_SERVER_API_HOST",
    }
)

#: The explicit test profile written inside the managed temporary
#: state root: exactly one local profile that enables only the
#: documented ephemeral loopback API — no API/database/cloud URL, no
#: host or port, no key — and is selected as active, so the run never
#: depends on the packaged default profiles' active choice.
_TEST_PROFILE_NAME = "v3-05a-local-poc"

_TEST_PROFILE_FILE_BODY = (
    f'active = "{_TEST_PROFILE_NAME}"\n'
    "\n"
    f"[profiles.{_TEST_PROFILE_NAME}]\n"
    'PREFECT_SERVER_EPHEMERAL_ENABLED = "true"\n'
)

#: The profile file name inside the temporary state root.
_TEST_PROFILE_FILE_NAME = "profiles.toml"

#: Name of the isolated empty working directory inside the temporary
#: state root from which every Prefect settings construction runs
#: (see ``_isolated_prefect_cwd``). It is created empty and nothing
#: config-named is ever written under the root, so the cwd-relative
#: ``.env``/``prefect.toml``/``pyproject.toml`` settings sources
#: Prefect 3.8.8 builds at every settings construction resolve
#: against a directory that cannot hold a caller configuration
#: file.
_ISOLATED_RUN_CWD_DIR_NAME = "run-cwd"

#: Directory names pruned from the sentinel traversal BEFORE descent:
#: test-process bookkeeping, plus ``data`` — the repository
#: business-state subtree a run must never traverse, list, stat, or
#: open anything inside of.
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

#: How long the session finalizer keeps retrying the temporary
#: state-root removal while Windows releases the sqlite WAL sidecar
#: locks held by the freshly stopped ephemeral server. A module-level
#: constant so the focused finalizer-policy test can collapse the
#: window without touching the real one.
_STATE_ROOT_CLEANUP_RETRY_SECONDS = 10.0


def _scrub_and_pin_prefect_environment(state_root: str) -> dict[str, str]:
    """Scrub every ambient ``PREFECT_*`` override, then pin the run.

    Snapshots each scrubbed name and value into the returned dict —
    held only in memory by ``POC`` so the session teardown can restore
    the caller's environment verbatim — and pins exactly: the temp
    ``PREFECT_HOME`` at the caller-managed fresh temporary root
    (removed after the ephemeral Prefect process stops), a temp
    ``PREFECT_PROFILES_PATH`` at the explicit test profile written
    inside that root (pinning PROFILE DISCOVERY — which file supplies
    the active profile — so a dotenv ``.env``, ``prefect.toml``, or
    ``pyproject.toml`` in the working directory cannot redirect
    profile selection, and the run never depends on the packaged
    default profiles' active choice), analytics and
    UI disabled, and the server API host pinned to loopback — the
    port stays dynamic. The profiles-path pin does NOT stop those
    same files being consumed as SETTINGS: Prefect 3.8.8 builds its
    dotenv/toml settings sources from the process cwd at every
    settings construction independently of the profiles path — that
    isolation is ``_isolated_prefect_cwd``'s job. With every override
    scrubbed, the home pinned, the only active profile carrying no
    setting but the ephemeral flag, and every settings construction
    running from the isolated empty cwd, the effective sqlite API
    database can resolve nowhere but ``<state_root>/prefect.db``.
    The only path touched is
    the profile file inside ``state_root``; must run before the first
    ``import prefect``, which would otherwise also create
    ``<user home>/.prefect`` immediately.
    """

    saved: dict[str, str] = {}
    for name in list(os.environ):
        if name.startswith("PREFECT_"):
            saved[name] = os.environ.pop(name)
    profiles_path = Path(state_root) / _TEST_PROFILE_FILE_NAME
    profiles_path.write_text(_TEST_PROFILE_FILE_BODY, encoding="utf-8")
    os.environ["PREFECT_HOME"] = state_root
    os.environ["PREFECT_PROFILES_PATH"] = str(profiles_path)
    os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
    os.environ["PREFECT_UI_ENABLED"] = "false"
    os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
    return saved


def _restore_ambient_prefect_environment(saved: dict[str, str]) -> None:
    """Restore the caller's ``PREFECT_*`` environment after the run."""

    for name in list(os.environ):
        if name.startswith("PREFECT_"):
            del os.environ[name]
    os.environ.update(saved)


@contextmanager
def _isolated_prefect_cwd(isolated_cwd: Path) -> Iterator[Path]:
    """Run one Prefect boundary from the isolated empty run cwd.

    Prefect 3.8.8 configures ``PrefectBaseSettings`` with
    ``env_file=".env"`` and ``toml_file="prefect.toml"`` and adds a
    ``PyprojectTomlConfigSettingsSource`` over ``Path("pyproject.toml")``
    — all resolved against the CURRENT WORKING DIRECTORY at every
    settings construction, independently of
    ``PREFECT_PROFILES_PATH`` (which pins only profile discovery).
    Scrubbing every ambient ``PREFECT_*`` override therefore cannot
    stop a caller's ``.env`` or project config from being consumed:
    a caller-configured ``PREFECT_API_URL`` or
    ``PREFECT_API_DATABASE_CONNECTION_URL`` in those files would
    route run state outside the temporary root. Every boundary that
    can construct Prefect settings — the first Prefect imports
    (where ``prefect.context`` builds the process-global settings
    context at import time) and every actual flow/task invocation
    (where the ephemeral server subprocess inherits the parent's
    cwd via ``subprocess.Popen`` and builds its own settings, and
    the engine may re-read settings) — runs from ``isolated_cwd``,
    an empty directory inside the caller-managed temporary state
    root that no caller config file can exist in. The caller's cwd
    is restored in ``finally`` as each boundary ends, so no pytest
    test — in this file or any other — runs from the temporary
    root, and the root is never the parent process's cwd when it is
    deleted (Windows cannot remove the current directory); the
    ephemeral subprocess's inherited cwd is released before then by
    the frozen teardown order, which stops and reaps the server
    before removing the root.
    """

    caller_cwd = Path.cwd()
    os.chdir(isolated_cwd)
    try:
        yield isolated_cwd
    finally:
        os.chdir(caller_cwd)


#: The only dependency window the POC may import against — a verbatim
#: mirror of the pinned ``v3-prefect-poc`` extra in ``pyproject.toml``
#: (kept in lockstep by a unit test below). FastAPI 0.155 removed the
#: deprecated unknown ``Body()`` kwargs that Prefect 3.8.8's server
#: still passes, so the first ``prefect.server.api`` import under a
#: newer FastAPI raises ``TypeError`` (source and rationale in the
#: V3-05A ADR); the floor is Prefect 3.8.8's own declared
#: ``fastapi>=0.139.0`` requirement.
POC_REQUIRED_PREFECT_VERSION = "3.8.8"
POC_FASTAPI_MIN_VERSION = "0.139"
POC_FASTAPI_MAX_EXCLUSIVE_VERSION = "0.155"
#: SQLAlchemy is part of the same pinned window, at an exact pin:
#: the ADR's disposable probe measured the unbounded resolution 2.1.6
#: breaking the pinned server's bulk DML inside the schedule
#: endpoint at runtime where 2.0.44 succeeded, the full-suite job
#: installs only ``.[dev]`` (its install log does not report the
#: ambient SQLAlchemy version at all), so the persistent
#: environment's ambient SQLAlchemy is never constrained by the
#: optional extra. The pre-import gate must therefore prove the
#: exact pin from distribution metadata before any Prefect import.
POC_REQUIRED_SQLALCHEMY_VERSION = "2.0.44"
#: pydocket is pinned by the extra at the exact resolved version the
#: V3-05E3 ADR recorded for the Docket-worker scheduler probe; it is
#: part of this module's extra mirror (lockstep with
#: ``pyproject.toml``) while the loader window above stays governed by
#: the Prefect/FastAPI/SQLAlchemy trio this POC imports.
POC_REQUIRED_PYDOCKET_VERSION = "0.27.1"

_POC_REQUIRED_PREFECT_KEY = (3, 8, 8)
_POC_FASTAPI_MIN_KEY = (0, 139)
_POC_FASTAPI_MAX_EXCLUSIVE_KEY = (0, 155)
_POC_REQUIRED_SQLALCHEMY_KEY = (2, 0, 44)
_POC_REQUIRED_PYDOCKET_KEY = (0, 27, 1)


def _numeric_version_key(version: str) -> tuple[int, ...] | None:
    """Pure dotted-numeric key for one installed distribution version.

    ``"3.8.8"`` maps to ``(3, 8, 8)`` so plain tuple comparison gives
    the specifier semantics the pinned extra declares: a longer
    equal-prefix tuple is greater, so ``"0.139.0"`` satisfies
    ``>=0.139`` while ``"0.155"`` fails ``<0.155``. Any part that is
    not plain digits — a pre-release, dev, local, or epoch marker —
    is outside this key's alphabet and yields ``None``; the window
    decision treats that as NOT compatible, because a version that
    cannot be proven inside the pinned window never unlocks the POC.
    """

    parts = version.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _installed_distribution_version(distribution: str) -> str | None:
    """Read one installed distribution's version without importing it.

    ``importlib.metadata`` scans installed dist-info directories on
    ``sys.path`` only — no package module is imported — so a Prefect
    install whose server import would crash under a stale ambient
    FastAPI is detected, and declined, before any Prefect import
    runs.
    """

    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _prefect_poc_dependencies_in_window(
    prefect_version: str | None,
    fastapi_version: str | None,
    sqlalchemy_version: str | None,
) -> bool:
    """Pure decision: may the POC import the installed Prefect?

    True only for exactly the pinned Prefect together with a FastAPI
    inside the extra's transitive ``>=0.139,<0.155`` bound and exactly
    the pinned SQLAlchemy; a missing distribution (``None``) or a
    version the numeric key cannot prove is never inside the window.
    SQLAlchemy is gated exactly like Prefect because the full-suite
    job installs only ``.[dev]``: that install neither constrains nor
    reports the persistent environment's ambient SQLAlchemy version,
    and the ADR's disposable probe measured 2.1.6 breaking the pinned
    server's bulk DML inside the schedule endpoint at runtime where
    2.0.44 succeeded — so an unpinned ambient SQLAlchemy must make
    the Prefect-dependent tests skip before any Prefect import
    instead of surfacing the bulk-DML 503 mid-characterization.
    """

    if (
        prefect_version is None
        or fastapi_version is None
        or sqlalchemy_version is None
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
    return sqlalchemy_key is not None and (
        sqlalchemy_key == _POC_REQUIRED_SQLALCHEMY_KEY
    )


def _import_poc_surface() -> SimpleNamespace:
    """Import the Prefect surface and the adapter behind the pinned run.

    Every import that can fail after the state root exists and the
    caller's ``PREFECT_*`` environment is scrubbed lives in this one
    step behind the loader's guard, so a failure aborts through the
    loader's cleanup-restore-reraise policy instead of leaking the
    root and the run pins with no session fixture to clean either.
    """

    import prefect.server.api.server as prefect_server_module
    import prefect.settings as prefect_settings_module
    import prefect.settings.profiles as prefect_profiles_module
    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker
    from prefect.server.api.server import SubprocessASGIServer

    from trader.runtime import sidecar_prefect_poc

    return SimpleNamespace(
        prefect_server_module=prefect_server_module,
        prefect_settings_module=prefect_settings_module,
        prefect_profiles_module=prefect_profiles_module,
        subprocess_asgi_server=SubprocessASGIServer,
        api_log_worker=APILogWorker,
        events_worker=EventsWorker,
        adapter=sidecar_prefect_poc,
    )


def _load_poc_modules() -> SimpleNamespace | None:
    """Import Prefect and the adapter lazily behind the environment.

    Returns ``None`` when the optional extra is not installed so the
    module collects (and the static boundary tests still run) in any
    environment; Prefect-dependent tests then skip explicitly. The
    same ``None`` results when the installed
    Prefect/FastAPI/SQLAlchemy trio falls outside the pinned window:
    the check reads installed distribution metadata only and precedes
    every Prefect import, so a stale FastAPI (0.155+ leaves
    ``Body(min_items=...)`` removed while Prefect 3.8.8's server
    still passes it) degrades to the ordinary skip instead of a
    collection-time ``TypeError`` — the exact failure this
    repository's shared-persistent-environment CI runner hit when an
    earlier attempt left FastAPI 0.162 next to Prefect 3.8.8 in the
    global site-packages that non-focused jobs never reinstall — and
    an ambient SQLAlchemy other than the extra's exact 2.0.44 pin
    (the full-suite job installs only ``.[dev]`` and its install log
    does not report the ambient version at all; the ADR's disposable
    probe separately measured 2.1.6 failing the pinned server's
    schedule bulk DML where 2.0.44 succeeded) skips the same way
    instead of failing the schedule materialization at runtime with
    the pinned server's bulk DML 503.

    The imports run from the isolated empty run cwd inside the state
    root (``_isolated_prefect_cwd``): ``import prefect.context``
    constructs the process-global settings — and with it the
    cwd-relative ``.env``/``prefect.toml``/``pyproject.toml``
    settings sources — at import time, so the first import is itself
    a settings construction that must not observe the caller's
    working directory.

    A Prefect/adapter import that fails — including an interrupt
    mid-import — after the state root exists and the caller's
    ``PREFECT_*`` environment is scrubbed never reaches a session
    fixture: no server was started, so there is nothing to stop, and
    the loader aborts through the frozen teardown policy in compressed
    form right here. The caller's cwd is restored first (the guard's
    ``finally`` — Windows cannot remove the current directory), the
    temporary root is removed next, then the
    caller's exact saved environment is restored (never left naming a
    removed root), then the identical import error re-raises; a
    removal that itself fails cannot mask that error (first error
    wins, as in ``_finalize_prefect_state_root``).
    """

    if importlib.util.find_spec("prefect") is None:
        return None
    # Pinned-version gate, BEFORE any Prefect import, any state root,
    # and any environment scrub: distribution metadata imports
    # nothing, so an out-of-window environment resolves to the same
    # POC=None skip as an absent extra instead of crashing here.
    if not _prefect_poc_dependencies_in_window(
        prefect_version=_installed_distribution_version("prefect"),
        fastapi_version=_installed_distribution_version("fastapi"),
        sqlalchemy_version=_installed_distribution_version("sqlalchemy"),
    ):
        return None
    state_root_manager = tempfile.TemporaryDirectory(
        prefix="v3-05a-prefect-state-"
    )
    saved_ambient_prefect_env = _scrub_and_pin_prefect_environment(
        state_root_manager.name
    )
    isolated_cwd = Path(state_root_manager.name) / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    try:
        with _isolated_prefect_cwd(isolated_cwd):
            poc_surface = _import_poc_surface()
    except BaseException:
        # No server exists on this abort path, so removing the root is
        # unconditionally safe — nothing holds handles inside it, and
        # one attempt needs no retry. The guard's finally has already
        # restored the caller's cwd, so Windows can remove the root. A
        # removal failure here is
        # secondary to the import error: it must neither mask it nor
        # skip the restore, whose delete-everything-then-reinstate
        # step clears every run pin before the saved names return.
        try:
            state_root_manager.cleanup()
        except Exception:
            pass
        _restore_ambient_prefect_environment(saved_ambient_prefect_env)
        raise
    return SimpleNamespace(
        **vars(poc_surface),
        state_root=Path(state_root_manager.name),
        state_root_manager=state_root_manager,
        saved_ambient_prefect_env=saved_ambient_prefect_env,
        isolated_cwd=isolated_cwd,
    )


POC = _load_poc_modules()

requires_prefect_poc = pytest.mark.skipif(
    POC is None,
    reason=(
        "optional extra v3-prefect-poc (prefect==3.8.8 with "
        "fastapi>=0.139,<0.155 and sqlalchemy==2.0.44) is not "
        "available in this environment; the focused POC CI job "
        "installs it in a per-run venv"
    ),
)


# -- fixture business values (pure, in-memory, immutable) ---------------------

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
FURTHER = NOW + timedelta(minutes=10)
LEASE_UNTIL = NOW + timedelta(hours=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64

#: The fixture checkpoint prefix: three records (prepare intent,
#: prepare completed, spawn intent) of the fixed V3-04V1 chain.
FIXTURE_CHECKPOINT_COUNT = 3


def _parent_job() -> DomainJob:
    """One valid RUNNING parent snapshot; fixed lifecycle facts."""

    return DomainJob(
        identity=JobIdentity(
            job_id="job-v3-05a-1",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-v3-05a-1",
            idempotency_key="idem-v3-05a-1",
        ),
        status=JobStatus.RUNNING,
        scheduled_at=NOW,
        deadline_at=NOW + timedelta(hours=4),
        attempt_count=1,
        max_attempts=3,
        input_ref="runs/run-v3-05a-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
        lease_owner="worker-v3-05a",
        claim_token="token-v3-05a",
        lease_until=LEASE_UNTIL,
        started_at=NOW,
    )


def _checkpoint_chain(count: int = FIXTURE_CHECKPOINT_COUNT) -> tuple:
    """One valid domain-shaped durable prefix of exactly ``count``."""

    records: list[SidecarCheckpointRecord] = []
    for sequence in range(1, count + 1):
        phase, kind = sidecar_boundary_for_sequence(sequence)
        predecessor = records[-1] if records else None
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=f"checkpoint-{sequence}",
                schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
                occurrence_id="occ-v3-05a-1",
                parent_job_id="job-v3-05a-1",
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"k-{sequence}",
                operation_key=f"op-{phase.value}",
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
                    SidecarEvidenceRef(ref=f"evidence://{sequence}", sha256=SHA_B),
                ),
            )
        )
    return tuple(records)


def _occurrence() -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id="occ-v3-05a-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=_parent_job(),
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=_checkpoint_chain(),
    )


def _digest(value: object) -> str:
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


def _business_snapshot(parent: DomainJob, checkpoints: tuple) -> tuple[str, str]:
    """Byte-level snapshot of the fixture DomainJob and prefix."""

    return (_digest(parent), _digest(checkpoints))


def _repo_tree_snapshot(root: Path | None = None) -> dict[str, tuple[int, int]]:
    """Size/mtime snapshot of repo files outside pruned subtrees.

    ``os.walk`` with in-place ``dirnames`` pruning so no pruned
    directory — crucially the repo ``data`` business-state subtree —
    is ever descended into: nothing inside a pruned subtree is
    listed, statted, or opened by the sentinel.
    """

    base = PROJECT_ROOT if root is None else root
    snapshot: dict[str, tuple[int, int]] = {}
    for directory, subdirectories, filenames in os.walk(base):
        subdirectories[:] = [
            name for name in subdirectories if name not in _TREE_SENTINEL_PRUNED_DIRS
        ]
        for filename in filenames:
            if filename.endswith(".pyc"):
                continue
            path = Path(directory) / filename
            stat = path.stat()
            snapshot[str(path.relative_to(base))] = (
                stat.st_size,
                stat.st_mtime_ns,
            )
    return snapshot


# -- fixture port fakes --------------------------------------------------------


class _FixturePort:
    """Base fake: counts calls, holds the secret, renders nothing."""

    def __init__(self, *, secret: str = FIXTURE_SECRET) -> None:
        self._secret = secret
        self.calls = 0

    def __repr__(self) -> str:  # Prefect renders parameters/logs
        return "<v3-05a fixture continuation read port>"


class _ReturningFixturePort(_FixturePort):
    """Returns one existing immutable projection value."""

    def __init__(self, value: object, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._value = value

    def read_continuation(self) -> object:
        self.calls += 1
        return self._value


class _RaisingFixturePort(_FixturePort):
    """Raises one fixed, secret-free exception."""

    def read_continuation(self) -> object:
        self.calls += 1
        raise RuntimeError(FIXED_READ_FAILURE_TEXT)


class _TransientFailureThenValueFixturePort(_FixturePort):
    """Fails once with the fixed exception, then returns the value.

    The synthetic transient shape for the frozen bounded retry
    characterization (V3-05C): attempt one fails with the same fixed
    secret-free exception the always-raising fake uses, and every
    later attempt returns the existing immutable value.
    """

    def __init__(self, value: object, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._value = value

    def read_continuation(self) -> object:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError(FIXED_READ_FAILURE_TEXT)
        return self._value


class _BoundedDeadlineFixturePort(_FixturePort):
    """Self-bounded deterministic deadline; no thread interruption.

    Sleeps in small slices until its fixed deadline, then raises one
    fixed ``TimeoutError``: the timeout observation relies only on the
    fixture's own deadline, never on Prefect interrupting a blocking
    worker thread (the docs caveat the ADR quotes).
    """

    def __init__(self, deadline_seconds: float, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._deadline_seconds = deadline_seconds

    def read_continuation(self) -> object:
        self.calls += 1
        deadline = time.monotonic() + self._deadline_seconds
        while time.monotonic() < deadline:
            time.sleep(0.02)
        raise TimeoutError(BOUNDED_DEADLINE_TEXT)


class _OverrunningFixturePort(_ReturningFixturePort):
    """Blocks past the task bound, then returns the value normally."""

    def __init__(
        self, value: object, overrun_seconds: float, **kwargs: object
    ) -> None:
        super().__init__(value, **kwargs)
        self._overrun_seconds = overrun_seconds

    def read_continuation(self) -> object:
        self.calls += 1
        time.sleep(self._overrun_seconds)
        return self._value


# -- hermetic environment fixtures ---------------------------------------------


def _finalize_prefect_state_root(poc: SimpleNamespace) -> None:
    """Tear one run down in the frozen order, exception-safely.

    Drains the background API log/event workers while the ephemeral
    server still serves them, stops and reaps the server, removes the
    temporary state root only once the server is confirmed stopped,
    and restores the caller's exact saved ``PREFECT_*`` environment
    only once the root is confirmed removed. No step's failure may
    abort the ordering or the environment policy, and no teardown
    failure is ever swallowed as success: the first drain or stop
    error is recorded while the leak-preventing order still runs —
    every later step still executes — and, once the policy completes
    cleanly (server confirmed stopped, root confirmed removed,
    environment restored verbatim), that first error re-raises as the
    identical object. Failures that make clean completion impossible
    supersede it as the primary error instead: a server that never
    confirmed stopped leaves the root untouched (the pinned overrides
    still name an existing path, and the stop/reap failure is the
    primary error), while a removal that was attempted but never
    confirmed — any cleanup exception, not only ``PermissionError``
    (which alone is retried, while Windows releases the sqlite WAL
    sidecar locks), or a cleanup that returns with the root still
    present — leaves the root's on-disk state indeterminate
    (``TemporaryDirectory`` cleanup removes files one by one and may
    raise partway), so the run-pinned ``PREFECT_*`` overrides are
    scrubbed — never left naming a deleted or partially removed path
    — the caller's saved environment stays unrestored (restore
    requires confirmed removal), and the primary cleanup error
    re-raises there too, as the identical object.
    """

    # Ship and stop the background API log/event workers while the
    # ephemeral server is still serving them. Prefect
    # registers their drain via threading._register_atexit, so an
    # undrained worker would, at interpreter shutdown — after the
    # pytest summary has already printed — retry its last batch
    # against the stopped server (connection failures and 502s
    # are retried with backoff), stalling process exit for
    # minutes or, against a black-holed port, indefinitely.
    teardown_error: Exception | None = None
    for worker in (poc.api_log_worker, poc.events_worker):
        try:
            worker.drain_all(timeout=10)
        except Exception as error:
            # Record the first teardown failure — it re-raises after
            # the policy below — but keep the order running: the
            # remaining drain and the stop are still needed to
            # prevent the leaks this teardown exists to prevent.
            if teardown_error is None:
                teardown_error = error
    # Stop the ephemeral loopback server while the streams are
    # still open (Prefect's own atexit handler would otherwise
    # log after pytest closed capture) and bound its lifecycle to
    # this test session rather than to interpreter exit, then
    # prove the subprocess was terminated and reaped.
    server = poc.subprocess_asgi_server()
    try:
        server.stop()
    except Exception as error:
        # Same recording policy: the stop still had its chance to
        # reap the subprocess, and its failure re-raises after the
        # policy unless a surviving server or a failed removal —
        # strictly worse outcomes — supersede it as the primary
        # error. First error wins.
        if teardown_error is None:
            teardown_error = error
    server_stopped = server.server_process is None and server.running is False
    # Remove the fresh temporary state root only after the
    # ephemeral process has confirmed stopped (it holds the sqlite
    # handles inside the root), retrying briefly while Windows
    # releases the WAL sidecar locks, and prove the cleanup happened.
    root_removed = False
    cleanup_error: Exception | None = None
    if server_stopped:
        deadline = time.monotonic() + _STATE_ROOT_CLEANUP_RETRY_SECONDS
        while True:
            try:
                poc.state_root_manager.cleanup()
                root_removed = not poc.state_root.exists()
                break
            except Exception as error:
                # Every failure leaves removal unconfirmed — the root
                # may be partially removed — so none may escape around
                # the scrub-then-raise policy below, where the run
                # pins stop naming an indeterminate path. Only the
                # Windows WAL PermissionError is worth retrying; any
                # other failure breaks out immediately as the primary
                # cleanup error.
                cleanup_error = error
                if not isinstance(error, PermissionError):
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.1)
    if root_removed:
        # Hand the caller's PREFECT_* environment back verbatim, from
        # the in-memory snapshot taken before the first import — only
        # now that the server has stopped and the root is gone, so
        # the restored environment never points at a deleted path —
        # and only then surface a recorded teardown error, so a
        # drain or stop failure is never swallowed as success.
        _restore_ambient_prefect_environment(poc.saved_ambient_prefect_env)
        if teardown_error is not None:
            raise teardown_error
    elif server_stopped:
        # Removal was attempted but never confirmed: the root's
        # on-disk state is indeterminate, so scrub the run-pinned
        # PREFECT_* overrides rather than leave them naming a deleted
        # or partially removed path, keep the caller's saved
        # environment unrestored, and raise the primary error.
        for name in list(os.environ):
            if name.startswith("PREFECT_"):
                del os.environ[name]
        if cleanup_error is not None:
            raise cleanup_error
        assert not poc.state_root.exists(), (
            "temporary Prefect state root still present after cleanup"
        )
    else:
        # The server never confirmed stopped: the root was never
        # touched, so the pinned overrides still name an existing
        # path and the stop/reap failure is the primary error.
        assert server.server_process is None, (
            "ephemeral server subprocess was not stopped and reaped"
        )
        assert server.running is False, "ephemeral server still running"


@pytest.fixture(scope="session")
def prefect_state_root():
    """The run's single fresh temporary Prefect state root.

    Prefect 3.8.8's ephemeral-boot health poll builds a bare
    ``httpx.Client()`` (5s default per-request timeout) and does not
    catch ``ReadTimeout``; on slow-starting self-hosted runners the
    first ``/api/health`` can exceed it, so the session raises the
    default timeout for that poll only. All traffic stays loopback.
    Finalization runs ``_finalize_prefect_state_root`` — the frozen
    order and failure policy are documented and unit-proven there —
    and only then asserts no non-daemon thread outlives the session.
    """

    if POC is None:  # pragma: no cover - guarded by skipif marker
        pytest.skip("prefect POC extra not installed")
    server_module = POC.prefect_server_module
    real_client = server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs) -> None:
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    server_module.httpx.Client = _PatientPollClient
    try:
        yield POC.state_root
    finally:
        server_module.httpx.Client = real_client
        _finalize_prefect_state_root(POC)
        # No Prefect-owned non-daemon thread may outlive the session:
        # the interpreter joins non-daemon threads only after the
        # registered exit drains have already run, so any survivor
        # here is exactly what turns "summary printed" into "process
        # did not exit".
        stragglers = [
            thread
            for thread in threading.enumerate()
            if thread is not threading.main_thread() and not thread.daemon
        ]
        assert stragglers == [], (
            f"non-daemon threads outlived the session: {stragglers}"
        )


_DATA_AUDIT: dict = {"armed": False, "violations": [], "prefixes": ()}


def _data_open_audit_hook(event, args):
    if event == "open" and _DATA_AUDIT["armed"]:
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            prefixes = _DATA_AUDIT["prefixes"]
            if normalized.startswith(prefixes):
                _DATA_AUDIT["violations"].append(os.fsdecode(target))


@pytest.fixture(scope="session")
def data_open_auditor():
    """Install (once) the repo ``data/`` open audit hook."""

    data_root = os.path.normcase(str(REPO_DATA_ROOT))
    _DATA_AUDIT["prefixes"] = (data_root + os.sep, data_root)
    sys.addaudithook(_data_open_audit_hook)
    yield


@pytest.fixture()
def data_open_guard(data_open_auditor):
    """Fail if anything opens a repo ``data/`` path during a scenario."""

    _DATA_AUDIT["armed"] = True
    before = list(_DATA_AUDIT["violations"])
    try:
        yield
    finally:
        _DATA_AUDIT["armed"] = False
        new = _DATA_AUDIT["violations"][len(before):]
    assert new == [], f"repo data/ paths opened during the scenario: {new}"


@pytest.fixture()
def loopback_socket_guard():
    """Forbid every non-loopback socket connection attempt."""

    allowed = {"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1", ""}
    attempts: list[object] = []
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _host(address):
        return address[0] if isinstance(address, tuple) else address

    def guarded_connect(self, address):
        host = _host(address)
        if host not in allowed and not str(host).startswith("127."):
            attempts.append(address)
            raise AssertionError(f"non-loopback connect attempted: {address!r}")
        return real_connect(self, address)

    def guarded_connect_ex(self, address):
        host = _host(address)
        if host not in allowed and not str(host).startswith("127."):
            attempts.append(address)
            raise AssertionError(f"non-loopback connect attempted: {address!r}")
        return real_connect_ex(self, address)

    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    try:
        yield attempts
    finally:
        socket.socket.connect = real_connect
        socket.socket.connect_ex = real_connect_ex


@pytest.fixture()
def repo_tree_sentinel():
    """Fail if a scenario leaves or changes any repo-local file.

    The snapshot prunes ``data/`` before traversal: the sentinel
    itself never lists, stats, or opens anything inside the repo
    business-state subtree.
    """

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


@pytest.fixture()
def hermetic_scenario(
    prefect_state_root,
    data_open_guard,
    loopback_socket_guard,
    repo_tree_sentinel,
):
    """Every ambient-isolation guard, armed around one scenario.

    ``observe`` is the one way a scenario invokes the POC flow: every
    actual flow/task invocation runs from the isolated empty run cwd
    (``_isolated_prefect_cwd``), because the invocation is a Prefect
    settings construction boundary — the engine re-reads settings and
    the ephemeral server subprocess inherits the parent's cwd when it
    is spawned and builds its own settings — and the caller's cwd is
    restored the moment the invocation returns.
    """

    def observe(port: object):
        with _isolated_prefect_cwd(POC.isolated_cwd):
            return POC.adapter.observe_continuation_read(
                port=port, return_state=True
            )

    return SimpleNamespace(
        state_root=prefect_state_root,
        socket_attempts=loopback_socket_guard,
        observe=observe,
    )


# -- static boundary tests (run without the extra) -----------------------------

_ADAPTER_MODULE = "trader/runtime/sidecar_prefect_poc.py"


def test_production_install_does_not_require_prefect() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    dependencies = pyproject["project"]["dependencies"]
    assert all(
        "prefect" not in dependency and "sqlalchemy" not in dependency
        for dependency in dependencies
    )
    extras = pyproject["project"]["optional-dependencies"]
    # fastapi bound: 0.155 removed deprecated unknown Body() kwargs, breaking
    # the prefect 3.8.8 server import (see the V3-05A ADR for the source).
    # sqlalchemy pin: an unbounded install resolves 2.1.6, whose API breaks
    # the prefect 3.8.8 server during synthetic flow metadata insertion (see
    # the V3-05E2 ADR for the measured evidence).
    # pydocket pin: exact resolved Docket version of the V3-05E3
    # background-scheduler probe (see the V3-05E3 ADR).
    assert extras["v3-prefect-poc"] == [
        "prefect==3.8.8",
        "fastapi>=0.139,<0.155",
        "sqlalchemy==2.0.44",
        "pydocket==0.27.1",
    ]


def test_pure_domain_imports_do_not_load_prefect() -> None:
    script = (
        "import sys\n"
        "import trader.jobs\n"
        "import trader.jobs.job\n"
        "import trader.jobs.daily_review_sidecar_continuation\n"
        "assert 'prefect' not in sys.modules, sorted(sys.modules)\n"
        "print('PURE-DOMAIN-IMPORTS-OK')\n"
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PREFECT")
    }
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "PURE-DOMAIN-IMPORTS-OK" in result.stdout


def test_no_production_module_imports_the_poc_adapter() -> None:
    trader_root = PROJECT_ROOT / "trader"
    scanned: set[str] = set()
    violations: list[str] = []
    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root)
        if relative.parts[0] == "runtime":
            continue
        scanned.add(str(relative))
        source = path.read_text(encoding="utf-8")
        if "sidecar_prefect_poc" in source:
            violations.append(f"{path}: mentions the POC adapter")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else []
            else:
                continue
            for name in names:
                if (
                    name == "prefect"
                    or (name or "").startswith("prefect.")
                    or name == "trader.runtime"
                    or (name or "").startswith("trader.runtime.")
                ):
                    violations.append(f"{path}: imports {name}")
    root_entry = PROJECT_ROOT / "trader.py"
    root_source = root_entry.read_text(encoding="utf-8")
    assert "sidecar_prefect_poc" not in root_source
    scanned.add("trader.py")
    assert len(scanned) > 10  # the walk really covered the package
    assert violations == []


def test_repo_tree_sentinel_prunes_the_data_subtree_before_traversal(
    tmp_path, monkeypatch
) -> None:
    # Proves the R1 pruning fix against an injected synthetic root
    # with its own ``data/`` subtree: the real repository ``data/``
    # path is never probed, and nothing strictly inside the synthetic
    # ``data/`` subtree is ever statted — pruning happens before
    # ``os.walk`` descends, so the subtree is never enumerated.
    injected_root = tmp_path / "injected-repo"
    (injected_root / "pkg").mkdir(parents=True)
    (injected_root / "pkg" / "module.py").write_text(
        "value = 1\n", encoding="utf-8"
    )
    pycache = injected_root / "pkg" / "__pycache__"
    pycache.mkdir()
    (pycache / "module.cpython-312.pyc").write_bytes(b"\x00")
    data_dir = injected_root / "data"
    data_dir.mkdir()
    (data_dir / "trader.db").write_bytes(b"must-not-be-statted")

    inside_data = os.path.normcase(str(data_dir)) + os.sep
    stated_inside: list[str] = []
    real_stat = os.stat
    real_lstat = os.lstat

    def _record_if_inside(path) -> None:
        try:
            normalized = os.path.normcase(os.fspath(path))
        except TypeError:
            return  # a raw file descriptor, never a data/ path
        if normalized.startswith(inside_data):
            stated_inside.append(os.fspath(path))

    def _spying_stat(path, *args, **kwargs):
        _record_if_inside(path)
        return real_stat(path, *args, **kwargs)

    def _spying_lstat(path, *args, **kwargs):
        _record_if_inside(path)
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", _spying_stat)
    monkeypatch.setattr(os, "lstat", _spying_lstat)

    snapshot = _repo_tree_snapshot(injected_root)

    assert set(snapshot) == {os.path.join("pkg", "module.py")}
    assert stated_inside == []


def test_prefect_environment_scrubber_pins_exactly_five_controlled_values(
    tmp_path, monkeypatch
) -> None:
    # Proves the R3 environment scrub against injected conflicting
    # ambient overrides — a foreign PREFECT_HOME, API, database, and
    # cloud connection URLs, non-loopback bind host, fixed port,
    # UI/analytics on, a key, a profiles path, and one unknown
    # PREFECT_* variable: after the scrubber runs with the managed
    # temp root, exactly the five allowlisted controlled values
    # remain (temp PREFECT_HOME, temp PREFECT_PROFILES_PATH holding
    # the explicit ephemeral-only test profile, analytics off, UI
    # off, loopback API host; the port stays dynamic), the returned
    # snapshot — the dict POC holds for the session finalizer —
    # preserves every scrubbed value verbatim for the after-run
    # restore, and no supplied path is touched: the only path the
    # scrubber opens at all is the profile file it writes inside the
    # passed tmp_path root.
    supplied_paths = [
        str(tmp_path / "ambient-home"),
        str(tmp_path / "ambient-profiles.toml"),
    ]
    conflicting = {
        "PREFECT_HOME": supplied_paths[0],
        "PREFECT_API_URL": "http://203.0.113.9:9123/api",
        "PREFECT_API_DATABASE_CONNECTION_URL": (
            "sqlite+aiosqlite:///ambient/prefect.db"
        ),
        "PREFECT_CLOUD_API_URL": "https://prefect-ambient.example.invalid/api",
        "PREFECT_SERVER_API_HOST": "0.0.0.0",
        "PREFECT_SERVER_API_PORT": "9123",
        "PREFECT_UI_ENABLED": "true",
        "PREFECT_SERVER_ANALYTICS_ENABLED": "true",
        "PREFECT_API_KEY": "ambient-fake-key",
        "PREFECT_PROFILES_PATH": supplied_paths[1],
        "PREFECT_UNKNOWN_V3_05A_FLAG": "ambient-unknown-value",
    }
    ambient_before = {
        name: os.environ[name] for name in os.environ if name.startswith("PREFECT_")
    }
    touched: list[str] = []
    real_stat = os.stat
    real_lstat = os.lstat
    real_os_open = os.open
    real_builtin_open = builtins.open

    def _record(path) -> None:
        try:
            normalized = os.fsdecode(path)
        except TypeError:
            return  # a raw file descriptor, never a path
        touched.append(normalized)

    def _spying_stat(path, *args, **kwargs):
        _record(path)
        return real_stat(path, *args, **kwargs)

    def _spying_lstat(path, *args, **kwargs):
        _record(path)
        return real_lstat(path, *args, **kwargs)

    def _spying_os_open(path, *args, **kwargs):
        _record(path)
        return real_os_open(path, *args, **kwargs)

    def _spying_builtin_open(file, *args, **kwargs):
        _record(file)
        return real_builtin_open(file, *args, **kwargs)

    monkeypatch.setattr(os, "stat", _spying_stat)
    monkeypatch.setattr(os, "lstat", _spying_lstat)
    monkeypatch.setattr(os, "open", _spying_os_open)
    monkeypatch.setattr(builtins, "open", _spying_builtin_open)
    for name, value in conflicting.items():
        monkeypatch.setenv(name, value)

    try:
        saved = _scrub_and_pin_prefect_environment(str(tmp_path))
        present = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert present == {
            "PREFECT_HOME": str(tmp_path),
            "PREFECT_PROFILES_PATH": str(tmp_path / _TEST_PROFILE_FILE_NAME),
            "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
            "PREFECT_UI_ENABLED": "false",
            "PREFECT_SERVER_API_HOST": "127.0.0.1",
        }
        # The explicit test profile was materialized inside the
        # managed root, exactly as pinned.
        pinned_profile = tmp_path / _TEST_PROFILE_FILE_NAME
        assert pinned_profile.read_text(encoding="utf-8") == (
            _TEST_PROFILE_FILE_BODY
        )
        # Every conflicting override — including the five names the
        # scrubber re-pins and the unknown variable — was preserved
        # verbatim for the restore.
        for name, value in conflicting.items():
            assert saved[name] == value, name
        # Restoration round-trips exactly the scrubbed environment.
        _restore_ambient_prefect_environment(saved)
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == {**ambient_before, **conflicting}
    finally:
        # Put the live session's pinned run environment back exactly
        # as found — the snapshot this test scrubbed is its own local
        # dict, never the POC-held original, so this unit test cannot
        # disturb the real session's restore contract.
        for name in list(os.environ):
            if name.startswith("PREFECT_"):
                del os.environ[name]
        os.environ.update(ambient_before)
        outside = [
            path
            for path in touched
            if not Path(path).is_relative_to(tmp_path)
        ]
        assert outside == [], f"paths touched outside tmp_path: {outside}"
        supplied = [
            path for path in touched if path in supplied_paths
        ]
        assert supplied == [], f"supplied ambient paths touched: {supplied}"


# -- pinned dependency window (pure; runs without the extra) ------------------
#
# The loader's second availability gate, proven pure: only exactly
# the pinned Prefect together with a FastAPI inside the extra's
# ``>=0.139,<0.155`` transitive bound may import the POC. The stale
# pair this repository's CI actually hit — Prefect 3.8.8 ambient next
# to the FastAPI 0.162 an earlier attempt left in the runner's shared
# persistent site-packages — must decline from distribution metadata
# alone, before any Prefect import that would raise the
# ``Body(min_items=...)`` ``TypeError`` at collection time.


def test_numeric_version_key_is_dotted_numeric_and_fails_closed() -> None:
    # Plain dotted numerics key by position; every marker outside
    # that alphabet — pre-release, dev, local, epoch, empty — keys to
    # None, which the window decision treats as incompatible.
    assert _numeric_version_key("3.8.8") == (3, 8, 8)
    assert _numeric_version_key("0.139.0") == (0, 139, 0)
    assert _numeric_version_key("0.139") == (0, 139)
    assert _numeric_version_key("0.162.0") == (0, 162, 0)
    assert _numeric_version_key("2.0.44") == (2, 0, 44)
    assert _numeric_version_key("2.1.6") == (2, 1, 6)
    for unprovable in (
        "0.155.0rc1",
        "3.8.8-dev",
        "0.154.2+local",
        "1!2.0.0",
        "",
        "three.eight.eight",
        "2.0.44rc1",
        "2.0.44+local",
    ):
        assert _numeric_version_key(unprovable) is None, unprovable


def test_dependency_window_accepts_only_the_pinned_trio() -> None:
    # In-window: the locally validated trio, the inclusive FastAPI
    # floor, and everything under the exclusive cap — always with
    # exactly the pinned SQLAlchemy.
    for prefect_version, fastapi_version, sqlalchemy_version in (
        ("3.8.8", "0.139.0", "2.0.44"),
        ("3.8.8", "0.139", "2.0.44"),
        ("3.8.8", "0.150.1", "2.0.44"),
        ("3.8.8", "0.154.2", "2.0.44"),
        ("3.8.8", "0.154.99", "2.0.44"),
    ):
        assert _prefect_poc_dependencies_in_window(
            prefect_version, fastapi_version, sqlalchemy_version
        ) is True, (prefect_version, fastapi_version, sqlalchemy_version)
    # Out of window: the modeled incompatible SQLAlchemy 2.1.6 (the
    # version the ADR's disposable probe measured failing the pinned
    # server's schedule bulk DML where 2.0.44 succeeded — the
    # full-suite runner's own ambient version is unreported), its
    # immediate neighbors, any marker the key cannot prove, and a
    # missing SQLAlchemy distribution — plus the prior pair's stale
    # FastAPI cases (0.155 removed the Body() kwargs; 0.162 is the
    # stale ambient version from the runner's shared site-packages),
    # the floor, any other Prefect, and any missing distribution.
    for prefect_version, fastapi_version, sqlalchemy_version in (
        ("3.8.8", "0.139.0", "2.1.6"),
        ("3.8.8", "0.139.0", "2.0.43"),
        ("3.8.8", "0.139.0", "2.0.45"),
        ("3.8.8", "0.139.0", "2.0.44rc1"),
        ("3.8.8", "0.139.0", "2.0.44+local"),
        ("3.8.8", "0.139.0", None),
        ("3.8.8", "0.138.9", "2.0.44"),
        ("3.8.8", "0.155", "2.0.44"),
        ("3.8.8", "0.155.0", "2.0.44"),
        ("3.8.8", "0.155.0rc1", "2.0.44"),
        ("3.8.8", "0.162.0", "2.0.44"),
        ("3.8.7", "0.139.0", "2.0.44"),
        ("3.8.9", "0.139.0", "2.0.44"),
        ("3.9.0", "0.139.0", "2.0.44"),
        ("3.8.8rc1", "0.139.0", "2.0.44"),
        ("3.8.8", None, "2.0.44"),
        (None, "0.139.0", "2.0.44"),
        (None, None, None),
    ):
        assert _prefect_poc_dependencies_in_window(
            prefect_version, fastapi_version, sqlalchemy_version
        ) is False, (prefect_version, fastapi_version, sqlalchemy_version)


def test_dependency_window_mirrors_the_pinned_extra_and_its_keys() -> None:
    # Drift guard in both directions: the window constants spell the
    # exact ``pyproject.toml`` specifiers of the pinned extra, and the
    # precomputed comparison keys are the numeric keys of those same
    # strings — so neither the extra nor the gate can move alone.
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
    assert _numeric_version_key(POC_REQUIRED_PREFECT_VERSION) == (
        _POC_REQUIRED_PREFECT_KEY
    )
    assert _numeric_version_key(POC_FASTAPI_MIN_VERSION) == _POC_FASTAPI_MIN_KEY
    assert _numeric_version_key(
        POC_FASTAPI_MAX_EXCLUSIVE_VERSION
    ) == _POC_FASTAPI_MAX_EXCLUSIVE_KEY
    assert _numeric_version_key(
        POC_REQUIRED_SQLALCHEMY_VERSION
    ) == _POC_REQUIRED_SQLALCHEMY_KEY
    assert _numeric_version_key(POC_REQUIRED_PYDOCKET_VERSION) == (
        _POC_REQUIRED_PYDOCKET_KEY
    )


def test_loader_declines_stale_ambient_versions_before_any_import(
    monkeypatch,
) -> None:
    # The synthetic collection-time failures: find_spec sees the
    # stale ambient Prefect, and its metadata reports exactly 3.8.8
    # while the surrounding pair is out of window. The loader must
    # decline from metadata alone — no state root, no environment
    # scrub, and above all no Prefect import — and resolve to the
    # same POC=None skip as an absent extra, for each of the three
    # stale shapes: the original stale FastAPI (0.162, with exactly
    # the pinned SQLAlchemy so the decline is attributable to
    # FastAPI), the modeled full-suite shape (in-window FastAPI next
    # to an unpinned, incompatible ambient SQLAlchemy — modeled as
    # 2.1.6 from the disposable probe's measured failure, since the
    # ``.[dev]``-only install log does not report the runner's
    # ambient version), and a missing SQLAlchemy distribution
    # entirely.
    real_find_spec = importlib.util.find_spec

    def _stale_ambient_find_spec(name, package=None):
        if name == "prefect":
            return object()  # truthy: stale ambient Prefect is present
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _stale_ambient_find_spec)

    ambient_versions = {
        "prefect": "3.8.8",
        "fastapi": "0.162.0",
        "sqlalchemy": "2.0.44",
    }

    def _stale_ambient_version(distribution):
        assert distribution in ambient_versions, distribution
        return ambient_versions[distribution]

    monkeypatch.setattr(
        sys.modules[__name__],
        "_installed_distribution_version",
        _stale_ambient_version,
    )

    def _must_not_run(*args, **kwargs):
        raise AssertionError(
            "out-of-window load proceeded past the version gate"
        )

    monkeypatch.setattr(
        sys.modules[__name__], "_import_poc_surface", _must_not_run
    )
    monkeypatch.setattr(tempfile, "TemporaryDirectory", _must_not_run)
    monkeypatch.setattr(
        sys.modules[__name__],
        "_scrub_and_pin_prefect_environment",
        _must_not_run,
    )

    for fastapi_version, sqlalchemy_version in (
        ("0.162.0", "2.0.44"),
        ("0.150.1", "2.1.6"),
        ("0.150.1", None),
    ):
        ambient_versions["fastapi"] = fastapi_version
        ambient_versions["sqlalchemy"] = sqlalchemy_version
        assert _load_poc_modules() is None, (
            fastapi_version,
            sqlalchemy_version,
        )


# -- hostile caller configuration (synthetic files; fake values only) -----------
#
# The Codex R3 correction, as a safety blocker: pinning
# ``PREFECT_PROFILES_PATH`` pins only PROFILE DISCOVERY. Prefect
# 3.8.8's ``PrefectBaseSettings`` additionally configures
# ``env_file=".env"`` and ``toml_file="prefect.toml"`` and appends a
# ``PyprojectTomlConfigSettingsSource`` over ``Path("pyproject.toml")``
# — all resolved against the process cwd at EVERY settings
# construction, independently of the profiles path — so even with
# every ambient ``PREFECT_*`` override scrubbed, a caller's ``.env``
# or project config in the working directory can still hand the run
# a configured API/database URL. The isolation that stops this is
# ``_isolated_prefect_cwd``; this test proves it against synthetic
# hostile files under ``tmp_path`` — fake TEST-NET values only, the
# real ``.env``/``prefect.toml``/``pyproject.toml`` of any checkout is
# never read, written, or inspected.

#: Synthetic hostile values (all fake: reserved-documentation
#: addresses and a fake path component). The prefect.toml key is the
#: API port, deliberately: the run pins ``PREFECT_SERVER_API_HOST``
#: (the pinned env var outranks every file source, which the guarded
#: run asserts as defense in depth), while the port stays dynamic —
#: so a fixed port in a caller config is exactly the value a hostile
#: ``prefect.toml`` can smuggle in.
_HOSTILE_DOTENV_API_URL = "http://203.0.113.7:9151/api"
_HOSTILE_DOTENV_DATABASE_URL = "sqlite+aiosqlite:///hostile-from-dotenv/prefect.db"
_HOSTILE_PREFECT_TOML_API_PORT = 4242
_HOSTILE_PYPROJECT_API_URL = "http://203.0.113.11:9162/api"
_HOSTILE_PYPROJECT_DATABASE_URL = (
    "sqlite+aiosqlite:///hostile-from-pyproject/prefect.db"
)

#: The fresh-child probe: replicate one harness Prefect boundary —
#: optionally enter the harness's isolated run cwd BEFORE the first
#: Prefect import (exactly what ``_load_poc_modules`` and
#: ``hermetic_scenario.observe`` do) — while an audit hook records
#: every file open whose basename is one of the three cwd-relative
#: config names. Effective settings are read from the same
#: process-global settings context the live harness gets at import.
_HOSTILE_CONFIG_CHILD_SOURCE = '''
import json
import os
import sys

mode, isolated_cwd = sys.argv[1], sys.argv[2]
opened_config_files = []
_config_names = {".env", "prefect.toml", "pyproject.toml"}


def _audit(event, args):
    if event != "open":
        return
    target = args[0] if args else None
    if not isinstance(target, (str, bytes, os.PathLike)):
        return
    text = os.fsdecode(target)
    if os.path.basename(text) in _config_names:
        absolute = os.path.abspath(text)
        if absolute not in opened_config_files:
            opened_config_files.append(absolute)


sys.addaudithook(_audit)
if mode == "guard":
    os.chdir(isolated_cwd)
import prefect.context
from prefect.settings import get_current_settings

settings = get_current_settings()
database_url = settings.server.database.connection_url
print(
    "HOSTILE-RESULT "
    + json.dumps(
        {
            "api_url": settings.api.url,
            "database_url": (
                database_url.get_secret_value()
                if hasattr(database_url, "get_secret_value")
                else str(database_url)
            ),
            "api_host": settings.server.api.host,
            "api_port": settings.server.api.port,
            "opened_config_files": opened_config_files,
        }
    )
)
'''


def _run_hostile_config_child(mode: str, isolated_cwd: Path, cwd: Path) -> dict:
    """Run one hostile-config probe child and parse its JSON result."""

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _HOSTILE_CONFIG_CHILD_SOURCE,
            mode,
            str(isolated_cwd),
        ],
        cwd=cwd,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    line = next(
        line
        for line in result.stdout.splitlines()
        if line.startswith("HOSTILE-RESULT")
    )
    return json.loads(line[len("HOSTILE-RESULT ") :])


@requires_prefect_poc
def test_hostile_caller_config_files_are_neither_read_nor_effective(
    tmp_path,
) -> None:
    # Three fresh children over synthetic hostile directories. The
    # guarded run starts the child IN the hostile directory — as a
    # pytest run from a configured project root would — and then
    # applies the harness guard (chdir into the isolated empty run
    # cwd before the first Prefect import): no hostile file is ever
    # opened, and the effective API/database settings resolve to the
    # pinned fake temporary root. The two unguarded controls run the
    # identical child WITHOUT the guard and prove each hostile file
    # is potent — the ``.env`` API/database URLs take effect, the
    # ``prefect.toml`` fixed bind port and ``pyproject.toml`` tables take
    # effect, and the audit hook records the very opens the guarded
    # run proves absent — so the guarded assertions bind on real
    # behavior, not on impotent fixtures.
    fake_root = tmp_path / "fake-state-root"
    fake_root.mkdir()
    isolated_cwd = fake_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()

    hostile_root = tmp_path / "hostile-caller-cwd"
    hostile_root.mkdir()
    (hostile_root / ".env").write_text(
        "PREFECT_API_URL="
        + _HOSTILE_DOTENV_API_URL
        + "\nPREFECT_API_DATABASE_CONNECTION_URL="
        + _HOSTILE_DOTENV_DATABASE_URL
        + "\n",
        encoding="utf-8",
    )
    (hostile_root / "prefect.toml").write_text(
        "[server.api]\n"
        'port = "' + str(_HOSTILE_PREFECT_TOML_API_PORT) + '"\n',
        encoding="utf-8",
    )
    (hostile_root / "pyproject.toml").write_text(
        "[tool.prefect.api]\n"
        'url = "' + _HOSTILE_PYPROJECT_API_URL + '"\n'
        "\n"
        "[tool.prefect.server.database]\n"
        'connection_url = "' + _HOSTILE_PYPROJECT_DATABASE_URL + '"\n',
        encoding="utf-8",
    )

    # Control 1: only the dotenv, the strongest single file (it
    # outranks both toml sources in Prefect's source order).
    hostile_env_only = tmp_path / "hostile-env-only"
    hostile_env_only.mkdir()
    (hostile_env_only / ".env").write_text(
        "PREFECT_API_URL="
        + _HOSTILE_DOTENV_API_URL
        + "\nPREFECT_API_DATABASE_CONNECTION_URL="
        + _HOSTILE_DOTENV_DATABASE_URL
        + "\n",
        encoding="utf-8",
    )

    # Control 2: only the two toml sources, with disjoint keys so
    # each file's potency is observable separately (the dotenv source
    # absent, the prefect.toml port carrying no pinned env override).
    hostile_tomls_only = tmp_path / "hostile-tomls-only"
    hostile_tomls_only.mkdir()
    (hostile_tomls_only / "prefect.toml").write_text(
        "[server.api]\n"
        'port = "' + str(_HOSTILE_PREFECT_TOML_API_PORT) + '"\n',
        encoding="utf-8",
    )
    (hostile_tomls_only / "pyproject.toml").write_text(
        "[tool.prefect.api]\n"
        'url = "' + _HOSTILE_PYPROJECT_API_URL + '"\n'
        "\n"
        "[tool.prefect.server.database]\n"
        'connection_url = "' + _HOSTILE_PYPROJECT_DATABASE_URL + '"\n',
        encoding="utf-8",
    )

    ambient_before = _ambient_prefect_env_snapshot()
    saved = _scrub_and_pin_prefect_environment(str(fake_root))
    try:
        # The harness boundary: guard applied from inside the hostile
        # cwd. The five run pins are the only PREFECT_* variables the
        # child sees — ambient hostility is the scrubber test's
        # subject; this test isolates the cwd file sources.
        guarded = _run_hostile_config_child("guard", isolated_cwd, hostile_root)
        assert guarded["api_url"] is None, guarded
        database_url = guarded["database_url"]
        assert database_url.startswith("sqlite+aiosqlite:///"), database_url
        database_path = Path(database_url.partition(":///")[2])
        assert database_path.is_absolute(), database_url
        assert database_path.is_relative_to(fake_root), database_url
        assert guarded["api_host"] == "127.0.0.1", guarded
        assert guarded["api_port"] == 4200, guarded  # Prefect's default
        assert guarded["opened_config_files"] == [], guarded

        # Control 1 — the .env alone routes both the API URL and the
        # sqlite database connection outside the pinned root, and its
        # open is recorded. Paths compare resolved: the child reports
        # opens as absolute strings whose short-name/casing form may
        # differ from this process's ``tmp_path`` spelling.
        dotenv = _run_hostile_config_child(
            "unguarded", isolated_cwd, hostile_env_only
        )
        assert dotenv["api_url"] == _HOSTILE_DOTENV_API_URL, dotenv
        assert dotenv["database_url"] == _HOSTILE_DOTENV_DATABASE_URL, dotenv
        assert (hostile_env_only / ".env").resolve() in [
            Path(path).resolve() for path in dotenv["opened_config_files"]
        ], dotenv

        # Control 2 — prefect.toml supplies a fixed bind port while
        # pyproject.toml supplies the API URL and database connection
        # URL, and both opens are recorded.
        tomls = _run_hostile_config_child(
            "unguarded", isolated_cwd, hostile_tomls_only
        )
        assert tomls["api_port"] == _HOSTILE_PREFECT_TOML_API_PORT, tomls
        assert tomls["api_url"] == _HOSTILE_PYPROJECT_API_URL, tomls
        assert tomls["database_url"] == _HOSTILE_PYPROJECT_DATABASE_URL, tomls
        opened = [Path(path).resolve() for path in tomls["opened_config_files"]]
        assert (hostile_tomls_only / "prefect.toml").resolve() in opened, tomls
        assert (hostile_tomls_only / "pyproject.toml").resolve() in opened, tomls
    finally:
        # This test's snapshot is its own local dict, never the
        # POC-held original (the scrubber test's pattern), so the
        # live session's pins come back exactly as found.
        _restore_ambient_prefect_environment(saved)
        assert {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        } == ambient_before


def test_runtime_package_initializer_exports_nothing() -> None:
    runtime_init = (PROJECT_ROOT / "trader" / "runtime" / "__init__.py").read_text(
        "utf-8"
    )
    tree = ast.parse(runtime_init, filename="trader/runtime/__init__.py")
    statements = [
        type(statement).__name__
        for statement in tree.body
        if not (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
        )
    ]
    assert statements == []  # docstring only: no import, no export


def test_adapter_surface_is_frozen_to_one_port_one_task_one_flow() -> None:
    # V3-05B widened the frozen surface by exactly the additive
    # read-only history observation: two immutable record types, two
    # constants (the read limit and the frozen terminal state-type
    # set), and one reader function. V3-05C widened it by exactly the
    # two frozen retry constants. V3-05E1 widened it by exactly the
    # fixture-only schedule metadata characterization: five frozen
    # schedule constants, one immutable record type, and three
    # functions (persist, read, and fire-time interpretation).
    # V3-05E2 widened it by exactly the fixture-only scheduled-run
    # observation: eleven frozen scheduled-run constants, one
    # immutable record type, and two functions (materialize and
    # read). Nothing else may grow.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    top_level_names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            top_level_names.add(node.name)
        elif isinstance(node, ast.Assign):
            top_level_names.update(
                target.id
                for target in node.targets
                if isinstance(target, ast.Name)
            )
    assert top_level_names == {
        "ContinuationReadPort",
        "POC_FLOW_NAME",
        "POC_TASK_NAME",
        "POC_TASK_TIMEOUT_SECONDS",
        "POC_TASK_RETRIES",
        "POC_TASK_RETRY_DELAY_SECONDS",
        "POC_HISTORY_READ_LIMIT",
        "POC_TERMINAL_STATE_TYPES",
        "POC_SCHEDULE_FLOW_NAME",
        "POC_SCHEDULE_DEPLOYMENT_NAME",
        "POC_SCHEDULE_CRON",
        "POC_SCHEDULE_TIMEZONE",
        "POC_SCHEDULE_DAY_OR",
        "POC_SCHEDULED_RUN_FLOW_NAME",
        "POC_SCHEDULED_RUN_DEPLOYMENT_NAME",
        "POC_SCHEDULED_RUN_CRON",
        "POC_SCHEDULED_RUN_TIMEZONE",
        "POC_SCHEDULED_RUN_DAY_OR",
        "POC_SCHEDULED_RUN_WINDOW_START_UTC",
        "POC_SCHEDULED_RUN_WINDOW_END_UTC",
        "POC_SCHEDULED_RUN_FIRE_UTC",
        "POC_SCHEDULED_RUN_MIN_TIME_SECONDS",
        "POC_SCHEDULED_RUN_MIN_RUNS",
        "POC_SCHEDULED_RUN_MAX_RUNS",
        "TerminalRunRecord",
        "LocalTerminalHistory",
        "SyntheticScheduleRecord",
        "ScheduledRunRecord",
        "read_continuation_observation",
        "observe_continuation_read",
        "read_local_terminal_history",
        "persist_local_synthetic_schedule",
        "read_local_synthetic_schedule",
        "first_scheduled_fire_utc",
        "materialize_local_scheduled_run",
        "read_local_scheduled_run",
    }


def test_task_retry_setting_is_frozen_and_explicitly_bounded() -> None:
    # Static, runs everywhere: the 05C retry policy is exactly two
    # frozen constants wired into the task decorator by name — at most
    # one retry after the initial attempt (POC_TASK_RETRIES = 1, at
    # most two total port calls) with a deterministic zero delay
    # (POC_TASK_RETRY_DELAY_SECONDS = 0, the pinned engine's immediate
    # Retrying transition) — and the decorator's keyword surface stays
    # exactly name/timeout_seconds/retries/retry_delay_seconds, so no
    # caller-supplied retry count, exception classifier, configurable
    # delay, or policy object can appear on the task silently.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    constants = {
        target.id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
        and target.id in ("POC_TASK_RETRIES", "POC_TASK_RETRY_DELAY_SECONDS")
    }
    assert constants == {
        "POC_TASK_RETRIES": 1,
        "POC_TASK_RETRY_DELAY_SECONDS": 0,
    }
    task_definition = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "read_continuation_observation"
    )
    (decorator,) = task_definition.decorator_list
    assert isinstance(decorator, ast.Call)
    keywords = {keyword.arg: keyword.value for keyword in decorator.keywords}
    assert set(keywords) == {
        "name",
        "timeout_seconds",
        "retries",
        "retry_delay_seconds",
    }
    assert isinstance(keywords["retries"], ast.Name)
    assert keywords["retries"].id == "POC_TASK_RETRIES"
    assert isinstance(keywords["retry_delay_seconds"], ast.Name)
    assert (
        keywords["retry_delay_seconds"].id == "POC_TASK_RETRY_DELAY_SECONDS"
    )


def test_adapter_source_carries_no_store_or_configuration_surface() -> None:
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    for banned in (
        "sqlite3",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "data/",
        "import os",
        "open(",
        "subprocess",
        "socket",
        "os.environ",
        "getenv",
        "PREFECT_API_URL",
        "http://",
        "https://",
        "credential",
        "db_path",
        "Path(",
    ):
        assert banned not in source, banned


@requires_prefect_poc
def test_adapter_task_and_flow_signatures_accept_only_the_port() -> None:
    adapter = POC.adapter
    for callable_object in (
        adapter.read_continuation_observation,
        adapter.observe_continuation_read,
    ):
        parameters = list(inspect.signature(callable_object.fn).parameters)
        assert parameters == ["port"], parameters


@requires_prefect_poc
def test_adapter_task_carries_the_frozen_bounded_retry_setting() -> None:
    # V3-05C widened the frozen task configuration by exactly the
    # fixed bounded operational retry: at most one retry after the
    # initial attempt (at most two total port calls) with a
    # deterministic zero delay — and no exception classifier, so every
    # failed attempt of the bound is consumed the same way.
    task_object = POC.adapter.read_continuation_observation
    assert task_object.retries == POC.adapter.POC_TASK_RETRIES == 1
    assert task_object.retry_delay_seconds == (
        POC.adapter.POC_TASK_RETRY_DELAY_SECONDS
    )
    assert POC.adapter.POC_TASK_RETRY_DELAY_SECONDS == 0
    assert task_object.retry_condition_fn is None
    assert task_object.timeout_seconds == POC.adapter.POC_TASK_TIMEOUT_SECONDS


# -- session finalizer policy (pure fakes; runs without the extra) -------------
#
# The Codex teardown-safety review point: the finalizer of
# ``prefect_state_root`` must never let a drain, stop, or cleanup
# failure skip the environment policy — nor swallow any of them as
# success. Proven against recording fakes — no live server, worker,
# or real state root is involved, so the fixture itself is not
# weakened — for every path: the frozen order, the exact-restore
# gate, the first-teardown-error re-raise after a clean policy
# completion, the primary-error preservation, and the
# no-dangling-pin scrub.


class _RecordingFinalizerWorker:
    """Fake background worker: records its bounded drain call."""

    def __init__(
        self, name: str, events: list, *, drain_error: Exception | None = None
    ) -> None:
        self._name = name
        self._events = events
        self._drain_error = drain_error

    def drain_all(self, timeout: float) -> None:
        self._events.append(("drain", self._name, timeout))
        if self._drain_error is not None:
            raise self._drain_error


class _RecordingFinalizerServer:
    """Fake ephemeral server: records stop; survives it when told to."""

    def __init__(
        self,
        events: list,
        *,
        stop_reaps_process: bool,
        stop_clears_running: bool,
        stop_error: Exception | None = None,
    ) -> None:
        self._events = events
        self._stop_reaps_process = stop_reaps_process
        self._stop_clears_running = stop_clears_running
        self._stop_error = stop_error
        self.server_process = object()
        self.running = True

    def stop(self) -> None:
        self._events.append("stop")
        if self._stop_reaps_process:
            self.server_process = None
        if self._stop_clears_running:
            self.running = False
        if self._stop_error is not None:
            raise self._stop_error


class _RecordingFinalizerManager:
    """Fake temporary-root manager: records cleanup; fails on demand."""

    def __init__(
        self, events: list, *, cleanup_error: Exception | None = None
    ) -> None:
        self._events = events
        self._cleanup_error = cleanup_error

    def cleanup(self) -> None:
        self._events.append("cleanup")
        if self._cleanup_error is not None:
            raise self._cleanup_error


def _finalizer_poc(
    *, workers: tuple, server, manager, state_root: Path, saved: dict[str, str]
) -> SimpleNamespace:
    """One POC-shaped namespace over the recording fakes."""

    return SimpleNamespace(
        api_log_worker=workers[0],
        events_worker=workers[1],
        subprocess_asgi_server=lambda: server,
        state_root=state_root,
        state_root_manager=manager,
        saved_ambient_prefect_env=saved,
    )


def _plain_finalizer_workers(events: list) -> tuple:
    return (
        _RecordingFinalizerWorker("api-log", events),
        _RecordingFinalizerWorker("events", events),
    )


def _caller_saved_prefect_env(tmp_path) -> dict[str, str]:
    """A fake caller snapshot: one re-pinned name, one scrubbed-only name."""

    return {
        "PREFECT_HOME": str(tmp_path / "caller-prefect-home"),
        "PREFECT_API_URL": "http://caller.example.invalid/api",
    }


def _ambient_prefect_env_snapshot() -> dict[str, str]:
    return {
        name: os.environ[name]
        for name in os.environ
        if name.startswith("PREFECT_")
    }


def _run_pins_for(state_root: Path) -> dict[str, str]:
    """The five run overrides a scrubbed run pins for ``state_root``."""

    return {
        "PREFECT_HOME": str(state_root),
        "PREFECT_PROFILES_PATH": str(state_root / _TEST_PROFILE_FILE_NAME),
        "PREFECT_SERVER_ANALYTICS_ENABLED": "false",
        "PREFECT_UI_ENABLED": "false",
        "PREFECT_SERVER_API_HOST": "127.0.0.1",
    }


def _pin_fake_run_environment(state_root: Path) -> dict[str, str]:
    """Pin the five fake run overrides exactly as the session does."""

    pinned = _run_pins_for(state_root)
    os.environ.update(pinned)
    return pinned


# ``_load_poc_modules`` must not leak when a Prefect/adapter import
# fails after the state root exists and the caller's ``PREFECT_*``
# environment is scrubbed: no session fixture has ever run for that
# load, so nothing else will clean the root or restore the
# environment. Proven against recording fakes over ``tmp_path`` — the
# scrubber and the restore stay real, no live Prefect and no network
# is involved — for the abort order (root removed while the run pins
# are still the only ``PREFECT_*`` values present, then the caller's
# exact environment back verbatim), the identical-object re-raise, and
# a removal failure that cannot mask the import error.


class _RecordingLoadAbortManager:
    """Fake pre-session state-root manager: records the live
    ``PREFECT_*`` environment inside cleanup — the pins a correct
    abort still carries at removal time — and fails on demand."""

    def __init__(
        self, name: str, events: list, *, cleanup_error: Exception | None = None
    ) -> None:
        self.name = name
        self._events = events
        self._cleanup_error = cleanup_error

    def cleanup(self) -> None:
        self._events.append(("cleanup", _ambient_prefect_env_snapshot()))
        if self._cleanup_error is not None:
            raise self._cleanup_error


def _arrange_failed_poc_module_load(
    monkeypatch, tmp_path, events: list, manager, import_error: Exception
) -> None:
    """Arrange one ``_load_poc_modules`` run that fails at the imports.

    ``importlib.util.find_spec`` reports the optional extra present
    (delegating every other lookup untouched) and the version-window
    reader reports the pinned pair installed, so the loader passes
    its real availability gate,
    ``tempfile.TemporaryDirectory`` yields the recording manager over
    a real directory inside ``tmp_path``, and the import step raises
    the fixed error, while the scrubber, the restore, and the caller's
    two fake saved ``PREFECT_*`` names stay real — so the abort path
    is driven exactly as a genuine Prefect import failure hits it.
    """

    real_find_spec = importlib.util.find_spec

    def _extra_present_find_spec(name, package=None):
        if name == "prefect":
            return object()  # truthy: the optional extra is "installed"
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", _extra_present_find_spec)

    def _pinned_window_version(distribution):
        # Metadata only, exactly as the real reader: the real gate
        # decides on these values and lets the load reach the imports.
        assert distribution in ("prefect", "fastapi", "sqlalchemy"), (
            distribution
        )
        return {
            "prefect": POC_REQUIRED_PREFECT_VERSION,
            "fastapi": "0.139.0",
            "sqlalchemy": POC_REQUIRED_SQLALCHEMY_VERSION,
        }[distribution]

    monkeypatch.setattr(
        sys.modules[__name__],
        "_installed_distribution_version",
        _pinned_window_version,
    )

    def _recording_temporary_directory(*, prefix):
        assert prefix == "v3-05a-prefect-state-"
        return manager

    monkeypatch.setattr(
        tempfile, "TemporaryDirectory", _recording_temporary_directory
    )

    def _failing_import_surface():
        raise import_error

    # raising=False only matters before the guarded loader exists:
    # the RED run then fails on the missing abort policy (no raise at
    # all), not on this patch target being absent.
    monkeypatch.setattr(
        sys.modules[__name__],
        "_import_poc_surface",
        _failing_import_surface,
        raising=False,
    )
    for name, value in _caller_saved_prefect_env(tmp_path).items():
        monkeypatch.setenv(name, value)


def test_finalizer_happy_path_orders_drain_stop_removal_and_exact_restore(
    tmp_path,
) -> None:
    # The frozen teardown order against recording fakes: both workers
    # drain — bounded, while the server still serves them — before
    # anything stops it; the root is removed only after the server
    # confirmed stopped; and only after the root confirmed removed
    # does the caller's exact saved environment come back verbatim,
    # the five run pins (HOME and PROFILES_PATH naming the temporary
    # root included) replaced key for key by the pre-import snapshot.
    events: list = []
    state_root = tmp_path / "state-root"
    server = _RecordingFinalizerServer(
        events, stop_reaps_process=True, stop_clears_running=True
    )
    manager = _RecordingFinalizerManager(events)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        _finalize_prefect_state_root(poc)

        assert events == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
            "cleanup",
        ]
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == _caller_saved_prefect_env(tmp_path)
    finally:
        # This test's snapshot is its own local dict, never the
        # POC-held original, so it cannot disturb the live session's
        # restore contract (the scrubber test's pattern).
        _restore_ambient_prefect_environment(ambient_before)


@pytest.mark.parametrize(
    ("stop_reaps_process", "stop_clears_running", "expected_message"),
    [
        (False, False, "ephemeral server subprocess was not stopped and reaped"),
        (True, False, "ephemeral server still running"),
    ],
)
def test_finalizer_fails_on_surviving_server_without_touching_root_or_env(
    tmp_path, stop_reaps_process, stop_clears_running, expected_message
) -> None:
    # A server that never confirmed stopped is the primary error, and
    # the ordering holds even on that failure path: the root is never
    # removed — the run pins still name an existing, intact (if
    # leaked) path and stay exactly as pinned — and the caller's
    # saved environment is not restored, because nothing was removed.
    events: list = []
    state_root = tmp_path / "state-root"
    server = _RecordingFinalizerServer(
        events,
        stop_reaps_process=stop_reaps_process,
        stop_clears_running=stop_clears_running,
    )
    manager = _RecordingFinalizerManager(events)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        pinned = _pin_fake_run_environment(state_root)

        with pytest.raises(AssertionError, match=expected_message):
            _finalize_prefect_state_root(poc)

        assert events == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
        ]
        present = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert present == pinned
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_finalizer_preserves_primary_cleanup_error_and_scrubs_dangling_pins(
    tmp_path, monkeypatch
) -> None:
    # The Windows WAL-lock retry window collapses to zero so the
    # failure path is deterministic and immediate. The surviving
    # PermissionError is the primary error — the identical exception
    # object, not a replacement and not a swallow — every run pin is
    # scrubbed so nothing names the partially removed root at process
    # exit, and the caller's saved environment stays unrestored:
    # restore requires confirmed removal.
    monkeypatch.setattr(
        sys.modules[__name__], "_STATE_ROOT_CLEANUP_RETRY_SECONDS", 0.0
    )
    events: list = []
    state_root = tmp_path / "state-root"
    lock_error = PermissionError("fixture sqlite WAL lock never released")
    server = _RecordingFinalizerServer(
        events, stop_reaps_process=True, stop_clears_running=True
    )
    manager = _RecordingFinalizerManager(events, cleanup_error=lock_error)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        with pytest.raises(PermissionError, match="WAL lock") as raised:
            _finalize_prefect_state_root(poc)

        assert raised.value is lock_error
        assert events == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
            "cleanup",
        ]
        leftover = {
            name for name in os.environ if name.startswith("PREFECT_")
        }
        assert leftover == set()
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_finalizer_scrubs_pins_when_cleanup_raises_an_unexpected_error(
    tmp_path,
) -> None:
    # Only the Windows WAL PermissionError is retried; any other
    # cleanup failure still leaves removal unconfirmed —
    # ``TemporaryDirectory`` cleanup may have removed part of the root
    # before raising — so the scrub-then-raise policy must run for it
    # too: the unexpected error may not escape around the policy
    # (which would leave the run pins naming a partially removed
    # root), it re-raises as the identical object with every pin
    # scrubbed and the saved environment unrestored (restore requires
    # confirmed removal), and cleanup is attempted exactly once — no
    # retry for anything but PermissionError.
    events: list = []
    state_root = tmp_path / "state-root"
    cleanup_error = OSError("fixture partial removal failure")
    server = _RecordingFinalizerServer(
        events, stop_reaps_process=True, stop_clears_running=True
    )
    manager = _RecordingFinalizerManager(events, cleanup_error=cleanup_error)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        with pytest.raises(OSError, match="partial removal") as raised:
            _finalize_prefect_state_root(poc)

        assert raised.value is cleanup_error
        assert events.count("cleanup") == 1  # not a PermissionError: no retry
        assert events[:3] == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
        ]
        leftover = {
            name for name in os.environ if name.startswith("PREFECT_")
        }
        assert leftover == set()
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_finalizer_fails_and_scrubs_when_cleanup_leaves_the_root_present(
    tmp_path,
) -> None:
    # cleanup() returning without an exception while the root still
    # exists is removal attempted but never confirmed: the session
    # fails on that proof, the run pins are scrubbed — the root's
    # post-cleanup contents are indeterminate — and the saved
    # environment stays unrestored.
    events: list = []
    state_root = tmp_path / "state-root"
    state_root.mkdir()
    server = _RecordingFinalizerServer(
        events, stop_reaps_process=True, stop_clears_running=True
    )
    manager = _RecordingFinalizerManager(events)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        with pytest.raises(
            AssertionError, match="state root still present after cleanup"
        ):
            _finalize_prefect_state_root(poc)

        assert events[-1] == "cleanup"
        leftover = {
            name for name in os.environ if name.startswith("PREFECT_")
        }
        assert leftover == set()
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_finalizer_reraises_first_teardown_error_after_full_cleanup_and_restore(
    tmp_path,
) -> None:
    # A drain or stop() that raises is never swallowed as success: the
    # FIRST teardown error is recorded while the ordered cleanup still
    # runs to completion — the second worker still drains, the server
    # still stops, the root is still removed — so no leak-preventing
    # step is skipped, and only after the caller's environment is
    # restored verbatim does the recorded original error re-raise, as
    # the identical exception object. The environment assertions run
    # on the caught error's way out of the finalizer, proving the
    # restore preceded the raise; the later stop error stays superseded
    # by the first (drain) error.
    events: list = []
    state_root = tmp_path / "state-root"
    drain_error = RuntimeError("fixture drain")
    server = _RecordingFinalizerServer(
        events,
        stop_reaps_process=True,
        stop_clears_running=True,
        stop_error=RuntimeError("fixture stop raised after reaping"),
    )
    manager = _RecordingFinalizerManager(events)
    poc = _finalizer_poc(
        workers=(
            _RecordingFinalizerWorker("api-log", events, drain_error=drain_error),
            _RecordingFinalizerWorker("events", events),
        ),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        with pytest.raises(RuntimeError, match="fixture drain") as raised:
            _finalize_prefect_state_root(poc)

        assert raised.value is drain_error
        assert events == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
            "cleanup",
        ]
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == _caller_saved_prefect_env(tmp_path)
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_finalizer_reraises_stop_error_after_cleaning_up_and_restoring(
    tmp_path,
) -> None:
    # The stop() failure alone is equally observable: a stop that
    # raises only after the subprocess genuinely died and the running
    # flag cleared still completes the ordered cleanup — both drains
    # already ran, the root is removed — restores the caller's
    # environment verbatim first, and then re-raises that exact stop
    # error object; nothing about the error is discarded.
    events: list = []
    state_root = tmp_path / "state-root"
    stop_error = RuntimeError("fixture stop raised after reaping")
    server = _RecordingFinalizerServer(
        events,
        stop_reaps_process=True,
        stop_clears_running=True,
        stop_error=stop_error,
    )
    manager = _RecordingFinalizerManager(events)
    poc = _finalizer_poc(
        workers=_plain_finalizer_workers(events),
        server=server,
        manager=manager,
        state_root=state_root,
        saved=_caller_saved_prefect_env(tmp_path),
    )
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _pin_fake_run_environment(state_root)

        with pytest.raises(RuntimeError, match="fixture stop raised") as raised:
            _finalize_prefect_state_root(poc)

        assert raised.value is stop_error
        assert events == [
            ("drain", "api-log", 10),
            ("drain", "events", 10),
            "stop",
            "cleanup",
        ]
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == _caller_saved_prefect_env(tmp_path)
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_module_load_failure_removes_root_before_exact_restore_and_reraises(
    tmp_path, monkeypatch
) -> None:
    # A Prefect/adapter import that fails after the state root exists
    # and the caller's PREFECT_* environment is scrubbed never reaches
    # a session fixture — no server was started, so there is nothing
    # to stop — and the loader must abort through the frozen teardown
    # policy in compressed form itself: the caller's cwd comes back
    # first (the guard's finally — Windows cannot remove the current
    # directory, so the cwd restore strictly precedes the removal),
    # the temporary root is removed
    # exactly once while the five run pins are still the only
    # PREFECT_* values present (proving removal strictly precedes the
    # restore), the caller's exact saved environment then comes back
    # verbatim, and the identical import error object re-raises — not
    # a copy, not a wrapper.
    events: list = []
    state_root = tmp_path / "load-abort-root"
    state_root.mkdir()
    manager = _RecordingLoadAbortManager(str(state_root), events)
    import_error = ImportError("fixed synthetic Prefect surface import failure")
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _arrange_failed_poc_module_load(
            monkeypatch, tmp_path, events, manager, import_error
        )

        with pytest.raises(ImportError, match="fixed synthetic Prefect") as raised:
            _load_poc_modules()

        assert raised.value is import_error
        assert Path.cwd() == _MODULE_IMPORT_CWD
        assert events == [("cleanup", _run_pins_for(state_root))]
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == {
            **ambient_before,
            **_caller_saved_prefect_env(tmp_path),
        }
    finally:
        _restore_ambient_prefect_environment(ambient_before)


def test_module_load_failure_keeps_import_error_primary_over_removal_failure(
    tmp_path, monkeypatch
) -> None:
    # A root removal that itself fails on the abort path cannot mask
    # the import error: first error wins, as in the finalizer — the
    # loader still re-raises the identical import error object, still
    # removes nothing further (exactly one cleanup attempt, no retry
    # loop: no server ever ran, so nothing holds locks inside the
    # root), and still restores the caller's exact saved environment,
    # whose delete-everything-then-reinstate step clears every run pin
    # so nothing stays naming the root the failed removal left behind.
    events: list = []
    state_root = tmp_path / "load-abort-root"
    state_root.mkdir()
    manager = _RecordingLoadAbortManager(
        str(state_root),
        events,
        cleanup_error=OSError("synthetic abort root removal failure"),
    )
    import_error = ImportError("fixed synthetic Prefect surface import failure")
    ambient_before = _ambient_prefect_env_snapshot()
    try:
        _arrange_failed_poc_module_load(
            monkeypatch, tmp_path, events, manager, import_error
        )

        with pytest.raises(ImportError, match="fixed synthetic Prefect") as raised:
            _load_poc_modules()

        assert raised.value is import_error
        # The cwd restore still precedes even a failing removal — the
        # guard's finally ran first, so the loader's cleanup attempt
        # never operated with the process inside the root.
        assert Path.cwd() == _MODULE_IMPORT_CWD
        assert events == [("cleanup", _run_pins_for(state_root))]
        restored = {
            name: os.environ[name]
            for name in os.environ
            if name.startswith("PREFECT_")
        }
        assert restored == {
            **ambient_before,
            **_caller_saved_prefect_env(tmp_path),
        }
    finally:
        _restore_ambient_prefect_environment(ambient_before)


# -- operational scenarios (Prefect; focused POC environment only) -------------


@requires_prefect_poc
def test_completed_read_observation_is_inspectable_and_changes_nothing(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    assert isinstance(projection, DailyReviewSidecarContinuationProjection)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    port = _ReturningFixturePort(projection)
    state = hermetic_scenario.observe(port)

    assert state.is_completed(), state.message
    observation = state.result()
    # The observation is exactly the existing immutable projection
    # value — an operational read-back, never a semantic outcome.
    assert type(observation) is DailyReviewSidecarContinuationProjection
    assert observation == projection
    assert port.calls == 1
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert occurrence.parent_job == _parent_job()
    assert occurrence.checkpoints == _checkpoint_chain()
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_fixed_failure_is_observable_failed_and_secret_free(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    port = _RaisingFixturePort()
    state = hermetic_scenario.observe(port)

    assert state.is_failed(), state.message
    with pytest.raises(RuntimeError, match=FIXED_READ_FAILURE_TEXT) as raised:
        state.result()
    surfaces = (
        f"{type(raised.value).__name__}: {raised.value}",
        repr(raised.value),
        str(state.message or ""),
        repr(port),
    )
    for surface in surfaces:
        assert FIXTURE_SECRET not in surface, surface
    # The frozen one-retry bound (V3-05C): the initial attempt plus
    # exactly one Prefect retry, then the failure is terminal — no
    # third call, no recovery, no unbounded repetition.
    assert port.calls == 2
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_fixture_bounded_deadline_failure_is_observable(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    port = _BoundedDeadlineFixturePort(deadline_seconds=0.15)
    started = time.monotonic()
    state = hermetic_scenario.observe(port)
    elapsed = time.monotonic() - started

    assert state.is_failed(), state.message
    with pytest.raises(TimeoutError, match=BOUNDED_DEADLINE_TEXT):
        state.result()
    # Bounded on both sides: the fixture-owned deadline elapsed on BOTH
    # attempts (the frozen one-retry bound re-invoked the read once,
    # and each 0.15s deadline stays under the per-attempt
    # documentation-only task bound), and the whole observation stayed
    # far inside that bound's magnitude — no unbounded wait anywhere.
    assert elapsed >= 0.3
    assert elapsed < 30.0
    # The deadline hit on each attempt; the bound stopped it there.
    assert port.calls == 2
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_native_task_timeout_enforcement_is_platform_dependent(
    hermetic_scenario,
) -> None:
    # Characterization, not a desired behavior, and deliberately not
    # a uniform claim. The official Prefect v3 docs (task timeout
    # behavior) say sync tasks called directly typically run on the
    # main thread where timeouts CAN use OS signals to interrupt even
    # blocking work — but the pinned 3.8.8 cancellation module yields
    # an unconditional no-op cancel scope for every sync scope on
    # Windows, so the bound is never enforced there, while its POSIX
    # alarm scope can interrupt a blocking sleep from the main
    # thread. This test therefore asserts only what holds on every
    # platform (bounded time, unchanged business snapshot, no loopback
    # leak), pins the deterministic Windows outcome the pinned source
    # guarantees, and leaves the POSIX outcome to the
    # exact-head CI run instead of claiming one behavior everywhere.
    # Under the V3-05C frozen one-retry bound an interrupted attempt
    # consumes exactly that one retry (the engine routes a timeout
    # through the same retry handling as any failure), so the POSIX
    # failure path makes exactly two port calls before stopping; the
    # Windows path never fails, so it stays at one.
    # The ADR's portable timeout observation stays the fixture-owned
    # deadline in the previous test. Codex may want to record this
    # platform split in the ADR's timeout clause.
    adapter = POC.adapter
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    overrun = adapter.POC_TASK_TIMEOUT_SECONDS * 2
    port = _OverrunningFixturePort(projection, overrun_seconds=overrun)
    started = time.monotonic()
    state = hermetic_scenario.observe(port)
    elapsed = time.monotonic() - started

    if sys.platform.startswith("win"):
        # NullCancelScope is unconditional on Windows in the pinned
        # version: the documentation-only bound is not enforced, and
        # the overrun run completes with the value only after the
        # full sleep past the bound.
        assert state.is_completed(), state.message
        assert state.result() == projection
        assert elapsed >= overrun
        assert port.calls == 1
    else:
        # POSIX direct sync call: the alarm scope may interrupt the
        # blocking sleep at the bound (a timeout subclass failure) or
        # the bound may go unenforced — both are accepted without
        # claiming which; the exact-head Linux CI run demonstrates
        # the pinned version's actual behavior there.
        assert state.is_completed() or state.is_failed(), state.message
        if state.is_failed():
            with pytest.raises(TimeoutError):
                state.result()
            # The interrupted attempt consumed the frozen single retry
            # (each retry re-enters the timeout scope fresh): exactly
            # one re-execution, then the bound stopped the task.
            assert port.calls == 2
        else:
            assert state.result() == projection
            assert port.calls == 1
    # Bounded on both sides on every platform, and the business
    # snapshot is untouched regardless of the native bound's outcome.
    assert elapsed < 30.0
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_run_uses_only_fresh_temporary_loopback_state_root(
    hermetic_scenario,
) -> None:
    projection = project_daily_review_sidecar_continuation(_occurrence())
    state = hermetic_scenario.observe(_ReturningFixturePort(projection))
    assert state.is_completed(), state.message

    # Ambient Prefect configuration stayed scrubbed for the whole run:
    # exactly the five pinned allowlist variables are present, with
    # the pinned values — no ambient override (API, database, or
    # cloud connection URL, host/port, profile, key, unknown flag)
    # survived to route run state outside the temporary root or
    # beyond loopback.
    present = {name for name in os.environ if name.startswith("PREFECT_")}
    assert present == set(_PREFECT_TEST_ENV_ALLOWLIST), sorted(present)
    assert os.environ["PREFECT_HOME"] == str(hermetic_scenario.state_root)
    assert os.environ["PREFECT_PROFILES_PATH"] == str(
        hermetic_scenario.state_root / _TEST_PROFILE_FILE_NAME
    )
    assert os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] == "false"
    assert os.environ["PREFECT_UI_ENABLED"] == "false"
    assert os.environ["PREFECT_SERVER_API_HOST"] == "127.0.0.1"
    # The settings-effective profile path is the pinned one — no
    # dotenv, prefect.toml, pyproject.toml, or packaged-default
    # profile discovery redirected it — and the only profile it
    # carries is the explicit local ephemeral-only test profile.
    # Together with the isolated empty run cwd below (the profiles
    # path pins only profile discovery; the settings sources are
    # cwd-relative), nothing but the pinned home can resolve the
    # sqlite API database location.
    assert (
        POC.prefect_settings_module.PREFECT_PROFILES_PATH.value()
        == hermetic_scenario.state_root / _TEST_PROFILE_FILE_NAME
    )
    loaded_profiles = POC.prefect_profiles_module.load_profiles(
        include_defaults=False
    )
    assert loaded_profiles.active_profile is not None
    assert loaded_profiles.active_profile.name == _TEST_PROFILE_NAME
    assert loaded_profiles.active_profile.settings == {
        "PREFECT_SERVER_EPHEMERAL_ENABLED": "true"
    }

    # Every Prefect settings construction ran from the isolated empty
    # run cwd inside the temporary root: it exists, it is exactly the
    # directory the harness created, no config-named file ever
    # materialized anywhere under the root (so the cwd-relative
    # settings sources could never have found one), and the caller's
    # cwd is intact right now — the guard restores it as each
    # boundary ends, so this test and every unrelated test run from
    # the caller's cwd, never from the temporary root.
    root = hermetic_scenario.state_root
    assert POC.isolated_cwd == root / _ISOLATED_RUN_CWD_DIR_NAME
    assert POC.isolated_cwd.is_dir()
    for config_name in (".env", "prefect.toml", "pyproject.toml"):
        assert list(root.rglob(config_name)) == [], config_name
    assert Path.cwd() == _MODULE_IMPORT_CWD

    # The documented ephemeral API: one loopback subprocess bound to
    # the temporary state root, ending with this process. The parsed
    # ephemeral address is loopback on a dynamically assigned port —
    # no pinned PREFECT_SERVER_API_PORT survived the scrub.
    server = POC.subprocess_asgi_server()
    assert server.running is True
    assert server.server_process is not None
    assert server.server_process.poll() is None
    address = urlsplit(server.address)
    assert address.hostname == "127.0.0.1", server.address
    assert address.port is not None and address.port > 0

    # All Prefect state lives under the fresh temporary root: the
    # effective settings-resolved sqlite database path — the file the
    # run would actually open, not merely any file present — is
    # inside that root, and the database has materialized there.
    assert root.is_relative_to(Path(tempfile.gettempdir()))
    assert not root.is_relative_to(PROJECT_ROOT)
    database_url = (
        POC.prefect_settings_module.PREFECT_API_DATABASE_CONNECTION_URL.value()
    )
    assert database_url.startswith("sqlite+aiosqlite:///"), database_url
    database_path = Path(database_url.partition(":///")[2])
    assert database_path.is_absolute(), database_path
    assert database_path.is_relative_to(root), database_path
    database_files = [path for path in root.rglob("*.db")]
    assert database_files, "no Prefect database inside the temporary state root"
    assert hermetic_scenario.socket_attempts == []


# -- V3-05C bounded operational retry (Prefect; focused POC env only) -----------
#
# The frozen 05C questions, as three falsifiable scenarios around the
# adapter's fixed one-retry/zero-delay setting: a transient attempt-one
# failure recovered by exactly one retry, a fixed always-failing port
# stopping at the bound with a terminal failure readable through the
# 05B reader, and an independent sibling run completing in the same
# isolated store after the exhausted failure. Prefect retries are
# operational attempts only: nothing here is a DomainJob attempt, a
# checkpoint transition, a recovery, or a semantic event. The evidence
# that Prefect itself recorded the bounded attempts is the row's own
# integer run_count — the one additive field the revised ADR permits
# on the reader's existing record, copied from the same rows its two
# unchanged queries already return — paired with the terminal state,
# so no assertion rests on the fake counter alone and no
# intermediate-attempt status is claimed (run_count and the terminal
# state are the whole observation; state history stays unqueried).


@requires_prefect_poc
def test_transient_failure_recovers_within_the_frozen_retry_bound(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    port = _TransientFailureThenValueFixturePort(projection)
    state = hermetic_scenario.observe(port)

    # The projection was reached after exactly two total port calls:
    # the failed initial attempt plus the frozen single retry — never a
    # third (the bound is strictly finite).
    assert state.is_completed(), state.message
    observation = state.result()
    assert type(observation) is DailyReviewSidecarContinuationProjection
    assert observation == projection
    assert port.calls == 2

    # The terminal observation comes from Prefect's own retained
    # history through the 05B reader, not from the counter: the
    # retried run settled COMPLETED, and Prefect itself recorded the
    # two attempts on the task-run row — run_count == 2 — while the
    # retry re-ran the same task run (exactly one task record for this
    # flow run, carrying the frozen task-name prefix) and the flow run
    # itself executed once (run_count == 1: the bound retries the task
    # attempt, never the flow).
    with _isolated_prefect_cwd(POC.isolated_cwd):
        history = POC.adapter.read_local_terminal_history()
    run_id = str(state.state_details.flow_run_id)
    flow_record = next(
        record for record in history.flow_run_records if record.run_id == run_id
    )
    assert flow_record.state_type == "COMPLETED"
    assert flow_record.run_count == 1
    task_records = [
        record
        for record in history.task_run_records
        if record.flow_run_id == run_id
    ]
    assert len(task_records) == 1
    assert task_records[0].state_type == "COMPLETED"
    assert task_records[0].run_count == 2
    assert task_records[0].name.startswith(POC.adapter.POC_TASK_NAME)
    # No intermediate attempt state is observable or claimed through
    # the reader: every returned record stays inside the frozen
    # terminal set, and the observation is exactly the terminal state
    # plus its recorded attempt count.
    assert {
        record.state_type
        for record in (*history.flow_run_records, *history.task_run_records)
    } <= POC.adapter.POC_TERMINAL_STATE_TYPES
    assert FIXTURE_SECRET not in repr(history)

    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_exhausted_failure_stops_at_the_frozen_maximum_and_is_readable(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    port = _RaisingFixturePort()
    state = hermetic_scenario.observe(port)

    assert state.is_failed(), state.message
    with pytest.raises(RuntimeError, match=FIXED_READ_FAILURE_TEXT):
        state.result()
    # Stopped at the fixed maximum: the initial attempt plus exactly one
    # retry, and no third call or recovery of any kind.
    assert port.calls == 2

    # The terminal failure is exposed by the 05B reader with safe
    # fixed failure information only: FAILED flow run and its one
    # FAILED task run, both carrying the fixed failure class and text,
    # and Prefect itself recorded the exhausted bound on the task-run
    # row — run_count == 2 — proving the second call was the recorded
    # retry, not an unrecorded repetition, while the flow run executed
    # once.
    with _isolated_prefect_cwd(POC.isolated_cwd):
        history = POC.adapter.read_local_terminal_history()
    run_id = str(state.state_details.flow_run_id)
    flow_record = next(
        record for record in history.flow_run_records if record.run_id == run_id
    )
    assert flow_record.state_type == "FAILED"
    assert flow_record.run_count == 1
    assert "RuntimeError" in flow_record.state_message
    assert FIXED_READ_FAILURE_TEXT in flow_record.state_message
    task_records = [
        record
        for record in history.task_run_records
        if record.flow_run_id == run_id
    ]
    assert len(task_records) == 1
    assert task_records[0].state_type == "FAILED"
    assert task_records[0].run_count == 2
    assert FIXED_READ_FAILURE_TEXT in task_records[0].state_message
    for surface in (
        flow_record.state_message,
        task_records[0].state_message,
        str(state.message or ""),
        repr(port),
    ):
        assert FIXTURE_SECRET not in surface, surface

    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


@requires_prefect_poc
def test_exhausted_failure_does_not_prevent_sibling_completion(
    hermetic_scenario,
) -> None:
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    exhausted = _RaisingFixturePort()
    exhausted_state = hermetic_scenario.observe(exhausted)
    assert exhausted_state.is_failed(), exhausted_state.message
    assert exhausted.calls == 2

    # The independent sibling invocation completes in the same isolated
    # runtime store despite the exhausted failure.
    sibling_port = _ReturningFixturePort(projection)
    sibling_state = hermetic_scenario.observe(sibling_port)
    assert sibling_state.is_completed(), sibling_state.message
    assert sibling_state.result() == projection
    assert sibling_port.calls == 1
    # The exhausted run stayed exhausted: no post-failure recovery call
    # was made against its port.
    assert exhausted.calls == 2

    # Both runs stay readable side by side through the 05B reader: one
    # terminal FAILED and one terminal COMPLETED flow run, each with
    # exactly its own task run in the matching terminal state — and
    # Prefect's own row counts prove the isolation left the attempts
    # independent: the exhausted run's task run records run_count == 2
    # while the sibling's records run_count == 1 (first-attempt
    # success, untouched by the neighbor's failure).
    with _isolated_prefect_cwd(POC.isolated_cwd):
        history = POC.adapter.read_local_terminal_history()
    exhausted_id = str(exhausted_state.state_details.flow_run_id)
    sibling_id = str(sibling_state.state_details.flow_run_id)
    assert exhausted_id != sibling_id
    flow_records = {
        record.run_id: record
        for record in history.flow_run_records
        if record.run_id in (exhausted_id, sibling_id)
    }
    assert set(flow_records) == {exhausted_id, sibling_id}
    assert flow_records[exhausted_id].state_type == "FAILED"
    assert flow_records[sibling_id].state_type == "COMPLETED"
    sibling_task_records = [
        record
        for record in history.task_run_records
        if record.flow_run_id in (exhausted_id, sibling_id)
    ]
    # Exactly one task record per run (the exhausted run's retry re-ran
    # its own task run; it created no second one), in the matching
    # terminal states with the recorded attempt counts 2 and 1.
    assert len(sibling_task_records) == 2
    task_records = {
        record.flow_run_id: record for record in sibling_task_records
    }
    assert set(task_records) == {exhausted_id, sibling_id}
    assert task_records[exhausted_id].state_type == "FAILED"
    assert task_records[exhausted_id].run_count == 2
    assert task_records[sibling_id].state_type == "COMPLETED"
    assert task_records[sibling_id].run_count == 1
    assert FIXTURE_SECRET not in repr(history)

    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


# -- V3-05B two-process terminal history (Prefect; focused POC env only) --------
#
# The frozen 05B ADR question, as one falsifiable scenario: process A
# creates one completed and one failed fixture flow/task run against a
# fresh explicit Prefect runtime state root and exits naturally; a
# fresh process B — hostile PREFECT_* overrides injected into its own
# environment AND started inside a hostile configured working
# directory — reads both runs' stable identity, terminal states, and
# safe failure text back from the same Prefect-owned local store
# through the adapter's additive read-only surface, without the first
# process's memory. Both children own the identical self-contained
# isolation protocol as the 05A harness (scrub every inherited
# PREFECT_* override, pin exactly the five isolated-run values, enter
# the isolated empty working directory before the first Prefect
# import), observe their own sockets and repository file opens via
# audit hooks, and drain/reap their own ephemeral loopback service
# before exiting. The reader surface exposes no run parameters: the
# pinned Prefect persists flow-run parameters including the serialized
# injected port object in the local store, so the synthetic secret
# marker must stay absent from every reader-visible surface.

_CHILD_RESULT_MARK = "V3-05B-CHILD "

#: The one child program for both roles. Plain string, no
#: interpolation: every value crosses as argv or comes from the
#: adapter, so nothing can drift out of lockstep with this module.
_TWO_PROCESS_CHILD_SOURCE = """
import asyncio
import importlib.util
import json
import os
import sys
import traceback

role, state_root, isolated_cwd, repo_root, secret, failure_text = (
    sys.argv[1:7]
)

socket_destinations = []
repo_opens = []


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            repo_prefix = os.path.normcase(repo_root)
            if normalized.startswith(repo_prefix + os.sep):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

# The 05A isolation protocol, owned by the child itself: scrub every
# inherited PREFECT_* override — including the hostile ones the parent
# injects into this process's environment on purpose — pin exactly the
# five isolated-run values for the explicit state root, and enter the
# isolated empty working directory BEFORE the first Prefect import, so
# no inherited override, dotenv, or project config can redirect the
# store or the API target.
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.chdir(isolated_cwd)

payload = {"role": role}
workers = None
server_cls = None
try:
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker
    from prefect.server.api.server import SubprocessASGIServer
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
    )

    # Credential-read boundary: importing the trader package would
    # execute trader/__init__.py, whose import-time code searches for
    # and parses the repo-root .env.local — every key/value it holds,
    # not only proxy values. This probe must not add or rely on that
    # package import or on any credential read: the adapter module is
    # loaded from its exact source file, which executes no package
    # initializer and opens no .env.local. The audit hook above plus
    # the parent's repository-open allowlist (which rejects
    # .env.local) prove the same boundary at runtime.
    adapter_source_path = os.path.join(
        repo_root, "trader", "runtime", "sidecar_prefect_poc.py"
    )
    adapter_spec = importlib.util.spec_from_file_location(
        "v3_05b_child_sidecar_prefect_poc", adapter_source_path
    )
    adapter = importlib.util.module_from_spec(adapter_spec)
    adapter_spec.loader.exec_module(adapter)

    workers = (APILogWorker, EventsWorker)
    server_cls = SubprocessASGIServer
    payload["database_url"] = str(
        PREFECT_API_DATABASE_CONNECTION_URL.value()
    )
    payload["api_url"] = str(PREFECT_API_URL.value())

    class _ReturningPort:
        def __init__(self, value):
            self._value = value

        def __repr__(self):
            return "<v3-05b child fixture returning port>"

        def read_continuation(self):
            return self._value

    class _RaisingPort:
        def __init__(self):
            self._secret = secret

        def __repr__(self):
            return "<v3-05b child fixture raising port>"

        def read_continuation(self):
            raise RuntimeError(failure_text)

    def _records(history):
        def one(record):
            return {
                "run_id": record.run_id,
                "name": record.name,
                "state_type": record.state_type,
                "state_name": record.state_name,
                "state_message": record.state_message,
                "flow_run_id": record.flow_run_id,
            }

        return {
            "flow_run_records": [
                one(record) for record in history.flow_run_records
            ],
            "task_run_records": [
                one(record) for record in history.task_run_records
            ],
        }

    if role == "writer":
        payload["cold_history"] = _records(
            adapter.read_local_terminal_history()
        )
        success = adapter.observe_continuation_read(
            port=_ReturningPort("v3-05b-fixed-observation-value"),
            return_state=True,
        )
        payload["success"] = {
            "flow_run_id": str(success.state_details.flow_run_id),
            "state_type": success.type.value,
        }
        failure = adapter.observe_continuation_read(
            port=_RaisingPort(), return_state=True
        )
        payload["failure"] = {
            "flow_run_id": str(failure.state_details.flow_run_id),
            "state_type": failure.type.value,
        }

        # One deliberately nonterminal run, for the terminal-only
        # contract: a flow run of this POC's own flow created in a
        # terminal-free SCHEDULED state and never executed — the shape
        # a crashed process leaves behind. It must persist (its id and
        # state are recorded below) yet stay excluded from every
        # terminal-history read, here and in the reader child.
        async def _create_nonterminal_run():
            from prefect.client.orchestration import get_client
            from prefect.states import Scheduled

            async with get_client() as client:
                return await client.create_flow_run(
                    flow=adapter.observe_continuation_read,
                    state=Scheduled(),
                )

        nonterminal_run = asyncio.run(_create_nonterminal_run())
        nonterminal_state = getattr(nonterminal_run.state, "type", None)
        payload["nonterminal"] = {
            "flow_run_id": str(nonterminal_run.id),
            "state_type": str(getattr(nonterminal_state, "value", "") or ""),
        }
        payload["writer_history"] = _records(
            adapter.read_local_terminal_history()
        )
    else:
        first = _records(adapter.read_local_terminal_history())
        second = _records(adapter.read_local_terminal_history())
        payload["reader_history"] = first
        payload["second_read_identical"] = first == second
    payload["exit_code"] = 0
except BaseException:
    payload["exit_code"] = 1
    payload["error"] = traceback.format_exc()

# The frozen 05A teardown order, owned by the child: drain the
# background workers while the ephemeral service still serves them,
# then stop and reap that service before this process exits.
if workers is not None and server_cls is not None:
    try:
        for worker in workers:
            worker.drain_all(timeout=10)
        server = server_cls()
        payload["server_address"] = server.address
        server.stop()
        payload["server_reaped"] = (
            server.server_process is None and server.running is False
        )
    except BaseException:
        payload["server_reaped"] = False
        payload.setdefault("error", traceback.format_exc())
        payload["exit_code"] = 1

payload["cwd_isolated"] = (
    os.path.normcase(os.getcwd()) == os.path.normcase(isolated_cwd)
)
payload["socket_destinations"] = sorted(set(socket_destinations))
payload["repo_opens"] = sorted(set(repo_opens))
text = json.dumps(payload, default=str)
if secret in text:
    print("V3-05B-CHILD-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-05B-CHILD " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""

_LOOPBACK_CHILD_HOSTS = {"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1", ""}


def _allowed_child_repo_open(path: str) -> bool:
    """Only the adapter source trio (and stale bytecode beside it).

    The children load the adapter from its exact source file, so the
    two package initializers stay permitted-but-never-executed reads;
    nothing else under the repository — least of all a repo-root
    ``.env.local`` — may ever be opened by a child.
    """

    trader_root = os.path.normcase(str(PROJECT_ROOT / "trader"))
    if not path.startswith(trader_root + os.sep):
        return False
    relative = path[len(trader_root) + 1 :]
    if relative in (
        "__init__.py",
        os.path.join("runtime", "__init__.py"),
        os.path.join("runtime", "sidecar_prefect_poc.py"),
    ):
        return True
    parent = os.path.dirname(relative)
    if parent in ("__pycache__", os.path.join("runtime", "__pycache__")):
        return relative.endswith(".pyc")
    return False


def _read_only_store_counts(state_root: Path) -> dict[str, int]:
    """Read-only sqlite row counts under one explicit temporary root.

    Opens ``<state_root>/prefect.db`` — the exact store the pinned run
    resolves for that root — through a read-only SQLite URI only
    (``file:///...?mode=ro``: no journal write, no lock escalation, no
    way to mutate the store), and returns the row counts of the three
    Prefect tables the 05B boundary observes. The database path
    derives from the passed temporary state root alone; the repository
    tree and the production ``data/`` tree are never considered,
    listed, or opened.
    """

    database_path = state_root / "prefect.db"
    assert database_path.is_relative_to(state_root), database_path
    connection = sqlite3.connect(database_path.as_uri() + "?mode=ro", uri=True)
    try:
        counts: dict[str, int] = {}
        for table in ("flow", "flow_run", "task_run"):
            counts[table] = connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
        return counts
    finally:
        connection.close()


def _remove_two_process_state_root(state_root: Path) -> None:
    """Remove the two-process root with the Windows WAL-lock retry."""

    deadline = time.monotonic() + _STATE_ROOT_CLEANUP_RETRY_SECONDS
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


def _spawn_two_process_child(
    *,
    role: str,
    state_root: Path,
    isolated_cwd: Path,
    spawn_cwd: Path,
    hostile: bool,
    hostile_home: Path | None,
) -> tuple:
    """Run one 05B child under the isolation protocol and parse its result.

    The child environment is the caller's environment minus every
    ``PREFECT_*`` override (plus ``PYTHONDONTWRITEBYTECODE`` so no child
    writes bytecode into the repository). The hostile reader variant
    deliberately re-injects conflicting overrides — an external API URL,
    an external database connection URL, a foreign home, a non-loopback
    bind host, and a fixed port — and starts inside a configured working
    directory, proving the child's own scrub/pin/isolated-cwd protocol
    neutralizes both channels before the first Prefect import.
    """

    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PREFECT_")
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if hostile:
        assert hostile_home is not None
        environment["PREFECT_API_URL"] = _HOSTILE_DOTENV_API_URL
        environment["PREFECT_API_DATABASE_CONNECTION_URL"] = (
            _HOSTILE_DOTENV_DATABASE_URL
        )
        environment["PREFECT_HOME"] = str(hostile_home)
        environment["PREFECT_SERVER_API_HOST"] = "0.0.0.0"
        environment["PREFECT_SERVER_API_PORT"] = "9123"
        environment["PREFECT_PROFILES_PATH"] = str(hostile_home / "profiles.toml")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _TWO_PROCESS_CHILD_SOURCE,
            role,
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            FIXTURE_SECRET,
            FIXED_READ_FAILURE_TEXT,
        ],
        cwd=spawn_cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    payload = None
    for line in result.stdout.splitlines():
        if line.startswith(_CHILD_RESULT_MARK):
            payload = json.loads(line[len(_CHILD_RESULT_MARK) :])
    return result, payload


@requires_prefect_poc
def test_terminal_history_survives_process_exit_and_reads_back(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen 05B matrix, one scenario: process A (writer child)
    # reads a cold empty store, creates one COMPLETED and one FAILED
    # fixture run, sees its own retained history, exits naturally with
    # its ephemeral service reaped; process B (reader child, fresh
    # interpreter, hostile overrides in its environment and a hostile
    # configured working directory) reads the same two runs back from
    # the same explicit root — stable ids, flow/task identity, terminal
    # states, safe failure class and text — without running anything,
    # and its second read is identical to its first.
    occurrence = _occurrence()
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    state_root = tmp_path / "two-process-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch and purely on
    # resolved paths (both sides resolve()d, so a Windows 8.3
    # short-name spelling of the temp directory cannot make the
    # comparison lie): the explicit runtime state root lies inside the
    # OS temp directory and outside the checkout — which also makes it
    # disjoint from the repo data/ tree and the domain DB without
    # enumerating, statting, or opening anything inside them; the
    # check names no data/ path at all.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()

    writer_start = tmp_path / "writer-start"
    writer_start.mkdir()
    hostile_dir = tmp_path / "hostile-reader-cwd"
    hostile_dir.mkdir()
    (hostile_dir / ".env").write_text(
        "PREFECT_API_URL="
        + _HOSTILE_DOTENV_API_URL
        + "\nPREFECT_API_DATABASE_CONNECTION_URL="
        + _HOSTILE_DOTENV_DATABASE_URL
        + "\n",
        encoding="utf-8",
    )
    hostile_home = hostile_dir / "hostile-home"

    try:
        writer, writer_payload = _spawn_two_process_child(
            role="writer",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=writer_start,
            hostile=False,
            hostile_home=None,
        )
        # Store-level nonmutation proof, capture point one: after the
        # writer has exited and before the reader starts, the store
        # holds exactly what the writer left. A second capture after
        # the reader exits (below) must be equal — the reader changed
        # no Prefect table.
        counts_after_writer = _read_only_store_counts(state_root)
        reader, reader_payload = _spawn_two_process_child(
            role="reader",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=hostile_dir,
            hostile=True,
            hostile_home=hostile_home,
        )
        counts_after_reader = _read_only_store_counts(state_root)
    finally:
        _remove_two_process_state_root(state_root)

    assert writer.returncode == 0, writer.stdout + writer.stderr
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert writer_payload is not None and reader_payload is not None

    # Store-level nonmutation proof: the reader's two reads left every
    # Prefect table byte-count-identical, and the counts are exactly
    # what the writer created — one flow (the POC flow's single
    # registration), three flow runs (completed, failed, and the
    # deliberately nonterminal scheduled run), two task runs (the
    # nonterminal run never executed, so it created none).
    assert counts_after_reader == counts_after_writer
    assert counts_after_writer == {"flow": 1, "flow_run": 3, "task_run": 2}

    # Store separation, hermeticity, and reaping for BOTH children: no
    # API target is configured (the hostile overrides the reader child
    # was handed did not survive its own scrub), the settings-resolved
    # sqlite store sits inside the explicit root, every socket
    # destination stayed loopback, each child's ephemeral service was
    # reaped before exit, each child stayed in the isolated cwd, and no
    # repository file outside the adapter trio (plus stale bytecode
    # beside it) was opened — the business data/ tree is never touched.
    for payload, process in (
        (writer_payload, writer),
        (reader_payload, reader),
    ):
        assert payload["api_url"] == "None", payload
        database_url = payload["database_url"]
        assert database_url.startswith("sqlite+aiosqlite:///"), database_url
        assert str(state_root) in database_url, database_url
        address = urlsplit(payload["server_address"])
        assert address.hostname == "127.0.0.1", payload["server_address"]
        assert address.port is not None and address.port > 0
        for host in payload["socket_destinations"]:
            assert (
                host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
            ), host
        assert payload["server_reaped"] is True, payload
        assert payload["cwd_isolated"] is True, payload
        extra = {
            path
            for path in payload["repo_opens"]
            if not _allowed_child_repo_open(path)
        }
        assert extra == set(), extra
        # The repository-open audit rejects the repo-root .env.local
        # explicitly, not merely via the allowlist: each child loads
        # the adapter from its exact source file and never imports the
        # trader package whose import-time code parses that file.
        env_local_opens = [
            path
            for path in payload["repo_opens"]
            if os.path.basename(path) == ".env.local"
        ]
        assert env_local_opens == [], env_local_opens
        surfaces = process.stdout + process.stderr + json.dumps(payload)
        assert FIXTURE_SECRET not in surfaces

    # Process A: the cold store read back empty (no fabricated
    # history), both runs reached their terminal states with stable
    # ids, and the retained history the writer itself observed holds
    # exactly those two runs.
    assert writer_payload["cold_history"] == {
        "flow_run_records": [],
        "task_run_records": [],
    }
    assert writer_payload["success"]["state_type"] == "COMPLETED"
    assert writer_payload["failure"]["state_type"] == "FAILED"
    writer_ids = {
        writer_payload["success"]["flow_run_id"],
        writer_payload["failure"]["flow_run_id"],
    }
    assert len(writer_ids) == 2
    assert len(writer_payload["writer_history"]["flow_run_records"]) == 2

    # The terminal-only contract: the writer's deliberately nonterminal
    # run persisted as SCHEDULED (never executed — the exact shape a
    # crashed process leaves behind) yet is excluded from its own and
    # (below) the reader's terminal history; only records whose state
    # type is in the adapter's frozen terminal set ever come back.
    assert writer_payload["nonterminal"]["state_type"] == "SCHEDULED"
    nonterminal_run_id = writer_payload["nonterminal"]["flow_run_id"]
    assert nonterminal_run_id not in writer_ids
    assert nonterminal_run_id not in {
        record["run_id"]
        for record in writer_payload["writer_history"]["flow_run_records"]
    }

    # Process B: same two stable ids, one COMPLETED and one FAILED
    # flow run with retained generated names, the safe failure class
    # and fixed failure text readable from the persisted state, both
    # task runs present with the frozen task-name prefix and linked to
    # the written flow runs, and a second identical read (identity and
    # terminal state unaltered by the queries; nothing executed).
    history = reader_payload["reader_history"]
    flow_records = history["flow_run_records"]
    assert {record["run_id"] for record in flow_records} == writer_ids
    # Terminal-only, read across the process boundary too: the
    # nonterminal SCHEDULED run is absent from the reader's records,
    # and every record state type belongs to the frozen terminal set.
    assert nonterminal_run_id not in {record["run_id"] for record in flow_records}
    assert {record["state_type"] for record in flow_records} <= set(
        POC.adapter.POC_TERMINAL_STATE_TYPES
    )
    completed = [r for r in flow_records if r["state_type"] == "COMPLETED"]
    failed = [r for r in flow_records if r["state_type"] == "FAILED"]
    assert len(completed) == 1 and len(failed) == 1
    assert all(record["name"] for record in flow_records)
    failure_message = failed[0]["state_message"]
    assert "RuntimeError" in failure_message, failure_message
    assert FIXED_READ_FAILURE_TEXT in failure_message, failure_message

    task_records = history["task_run_records"]
    assert len(task_records) == 2
    assert {record["state_type"] for record in task_records} == {
        "COMPLETED",
        "FAILED",
    }
    assert all(
        record["name"].startswith(POC.adapter.POC_TASK_NAME)
        for record in task_records
    )
    assert {record["flow_run_id"] for record in task_records} == writer_ids
    failed_task = next(
        record for record in task_records if record["state_type"] == "FAILED"
    )
    assert FIXED_READ_FAILURE_TEXT in failed_task["state_message"]
    assert failed_task["flow_run_id"] == failed[0]["run_id"]
    assert reader_payload["second_read_identical"] is True

    # Cross-layer invariance: the fixture DomainJob and checkpoint
    # prefix are byte/value-equal before and after both processes, and
    # no semantic outcome or green value is anywhere in the operational
    # record text.
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert "GREEN" not in json.dumps(reader_payload)


@requires_prefect_poc
def test_local_history_reader_observes_session_runs_read_only(
    hermetic_scenario,
) -> None:
    # The reader against the session's own isolated root, in-process:
    # after one more completed observation, the retained terminal
    # history includes that run and its task run with identity and
    # state text only, a second read is identical (read-only), the
    # record surface carries no parameters, the secret never renders,
    # and the business snapshot is untouched.
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    state = hermetic_scenario.observe(_ReturningFixturePort(projection))
    assert state.is_completed(), state.message
    run_id = str(state.state_details.flow_run_id)

    with _isolated_prefect_cwd(POC.isolated_cwd):
        history = POC.adapter.read_local_terminal_history()
        second = POC.adapter.read_local_terminal_history()

    assert history == second
    # Terminal-only contract: every returned record's state type is in
    # the adapter's explicitly frozen terminal set — no RUNNING or
    # SCHEDULED run can ever come back through this surface.
    assert {
        record.state_type
        for record in (*history.flow_run_records, *history.task_run_records)
    } <= POC.adapter.POC_TERMINAL_STATE_TYPES
    record = next(
        record for record in history.flow_run_records if record.run_id == run_id
    )
    assert record.state_type == "COMPLETED"
    assert record.state_name  # terminal state name retained
    assert record.flow_run_id is None
    assert record.name
    task_records = [
        record
        for record in history.task_run_records
        if record.flow_run_id == run_id
    ]
    assert len(task_records) == 1
    assert task_records[0].state_type == "COMPLETED"
    assert task_records[0].run_count == 1  # first-attempt success: no retry
    assert task_records[0].name.startswith(POC.adapter.POC_TASK_NAME)
    assert FIXTURE_SECRET not in repr(history)
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert hermetic_scenario.socket_attempts == []


def test_history_reader_surface_is_read_only_and_parameter_free() -> None:
    # Static, runs everywhere: the reader function's only client calls
    # are the two frozen read queries (no create/set/delete/write
    # surface can appear without failing this), and the immutable
    # record type stays exactly identity-plus-state-text plus the one
    # V3-05C-permitted additive integer (run_count, sourced from the
    # same rows those queries already return) — the field set cannot
    # grow a parameters or result surface silently.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    reader = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "read_local_terminal_history"
    )
    client_names = set()
    for node in ast.walk(reader):
        if isinstance(node, ast.AsyncWith):
            for item in node.items:
                if (
                    isinstance(item.context_expr, ast.Call)
                    and isinstance(item.context_expr.func, ast.Name)
                    and item.context_expr.func.id == "get_client"
                    and isinstance(item.optional_vars, ast.Name)
                ):
                    client_names.add(item.optional_vars.id)
    assert client_names, "reader does not manage a Prefect client"
    client_calls = {
        node.func.attr
        for node in ast.walk(reader)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in client_names
    }
    assert client_calls == {"read_flow_runs", "read_task_runs"}, sorted(
        client_calls
    )
    record_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "TerminalRunRecord"
    )
    fields = {
        statement.target.id
        for statement in record_class.body
        if isinstance(statement, ast.AnnAssign)
        and isinstance(statement.target, ast.Name)
    }
    assert fields == {
        "run_id",
        "name",
        "state_type",
        "state_name",
        "state_message",
        "run_count",
        "flow_run_id",
    }


def test_history_reader_exposes_no_caller_controlled_flow_selector() -> None:
    # Static, runs everywhere: the reader takes no argument of any
    # kind — no flow-name selector a caller could point at another
    # named flow's retained history in the local store — and its name
    # filter is bound to the frozen POC flow-name constant exactly.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    reader = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "read_local_terminal_history"
    )
    arguments = reader.args
    assert arguments.posonlyargs == []
    assert arguments.args == []
    assert arguments.vararg is None
    assert arguments.kwonlyargs == []
    assert arguments.kw_defaults == []
    assert arguments.kwarg is None
    like_values = [
        keyword.value.id
        for node in ast.walk(reader)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "like_" and isinstance(keyword.value, ast.Name)
    ]
    assert like_values == ["POC_FLOW_NAME"]


def test_terminal_history_filter_is_frozen_to_the_characterized_set() -> None:
    # Static, runs everywhere: the terminal set is an explicitly frozen
    # module constant holding exactly the two terminal state types the
    # 05B characterization observed being written (COMPLETED and
    # FAILED) — every other Prefect state type, terminal or not, stays
    # excluded until a revision of the frozen ADR characterizes it —
    # and the reader references the constant, so no record can be
    # built outside the filter.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    assignment = next(
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "POC_TERMINAL_STATE_TYPES"
            for target in node.targets
        )
    )
    outer_call = assignment.value
    assert isinstance(outer_call, ast.Call)  # frozenset({...})
    (set_literal,) = outer_call.args
    assert isinstance(set_literal, ast.Set)
    assert {element.value for element in set_literal.elts} == {
        "COMPLETED",
        "FAILED",
    }
    reader = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "read_local_terminal_history"
    )
    referenced = {node.id for node in ast.walk(reader) if isinstance(node, ast.Name)}
    assert "POC_TERMINAL_STATE_TYPES" in referenced


def test_two_process_child_loads_the_adapter_without_the_trader_package() -> None:
    # Static, runs everywhere: the child probe must never import the
    # trader package — trader/__init__.py parses the repo-root
    # .env.local (every key/value it holds, not only proxy values) at
    # import time, and the probe may not add or rely on that read. The
    # child loads the adapter module from its exact source file, which
    # executes no package initializer; the child's own audit hook and
    # the repository-open allowlist (which rejects .env.local) prove
    # the same boundary at runtime in the two-process scenario.
    tree = ast.parse(_TWO_PROCESS_CHILD_SOURCE, filename="<05b-child>")
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    for name in imported:
        assert not (name == "trader" or name.startswith("trader.")), name
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "spec_from_file_location"
        for node in ast.walk(tree)
    ), "the child must load the adapter by exact source file"


# -- V3-05D abrupt writer interruption (Prefect; focused POC env only) ----------
#
# The frozen 05D ADR question, as one falsifiable scenario: a test-owned
# writer child is abruptly interrupted while its injected read-only fake
# port is blocked after exactly one recorded entry; every process this
# fixture started (the writer and the Prefect ephemeral API service it
# spawned) is stopped by exact test-owned identity and verified gone
# under bounded waits; a fresh interpreter on the same isolated root —
# the UNMODIFIED 05B two-process reader program (role ``reader`` with
# its established arguments), launched by this test in its own equally
# owned session — then observes the store ONLY through the existing 05B
# terminal-only reader. The characterization claims nothing about
# Prefect ``CRASHED``
# semantics or business crash recovery: the interrupted run's raw
# persisted states are measured (and asserted nonterminal without
# naming a state type), the terminal-only read returns no record for it
# (an empty terminal result is an observation, not success), the port
# marker stays at exactly one entry across the interruption and the
# reader (no automatic replay), and the fixture DomainJob/checkpoint
# snapshot plus every loopback, repository-open, and redaction boundary
# hold. The scenario is POSIX-only (skipped before any side effect on
# Windows, where the measured venv ``python.exe`` trampoline splits the
# interpreter identity from the Popen PID and no re-verifiable owned
# service identity exists), and the reader runs in its own equally
# owned group so a bounded timeout can never orphan its service.
# Cleanup and the finalizer re-signal only a retained owned group and
# verify it empty — never a bare reported service PID, which carries no
# retained OS handle and could have exited, been reused, or escaped —
# and an owned group that cannot be reaped fails closed with the
# temporary root preserved for diagnosis. Every known retained PID
# additionally gets a liveness-only verification after the group
# cleanup; any survivor — escaped, exited-and-reused, or otherwise
# uncertain — fails closed the same way, and no PID is ever signaled.

#: Fixed synchronization file name inside the scenario's sync
#: directory; plain literals in the writer child stay in lockstep with
#: this constant (any drift fails the bounded wait, never silently).
_INTERRUPTION_MARKER_FILE_NAME = "port-entry.json"

#: Every wait in the scenario is explicitly finite: a timeout is a
#: failed characterization and is never converted into a pass.
_INTERRUPTION_WRITER_READY_TIMEOUT = 240.0
_INTERRUPTION_STOP_TIMEOUT = 15.0
_INTERRUPTION_READER_TIMEOUT = 300.0

#: The minimal blocking-writer child (plain string, no interpolation,
#: the 05B pattern): every value crosses as argv. ONLY the writer needs
#: its own program — the 05B writer must exit naturally through its
#: drain-and-reap teardown and print a result line, while this writer
#: must block forever inside its port with no teardown path at all —
#: and the fresh reader of the 05D scenario is the UNMODIFIED 05B
#: two-process reader program (``_TWO_PROCESS_CHILD_SOURCE``, role
#: ``reader``), launched by the test in its own equally owned session
#: with its established arguments, payload, audit, worker-drain, and
#: service-reap protocol. The duplication is confined to the shared
#: scrub/pin/cwd/audit scaffold; every parent-side helper (profile
#: body, isolated-cwd name, repository-open allowlist, loopback hosts,
#: result marker, root removal) is reused from the existing module.
#: The writer's read-only fake port records exactly one entry into the
#: fixed marker and blocks forever; no drain, stop, result payload, or
#: print exists on any path of this program.
_INTERRUPTION_WRITER_SOURCE = """
import importlib.util
import json
import os
import sys
import time
import traceback

state_root, isolated_cwd, repo_root, sync_dir, secret = sys.argv[1:6]

socket_destinations = []
repo_opens = []


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            prefix = os.path.normcase(repo_root)
            if normalized.startswith(prefix + os.sep):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.chdir(isolated_cwd)

entries = 0
try:
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from prefect.server.api.server import SubprocessASGIServer

    adapter_source_path = os.path.join(
        repo_root, "trader", "runtime", "sidecar_prefect_poc.py"
    )
    adapter_spec = importlib.util.spec_from_file_location(
        "v3_05d_child_sidecar_prefect_poc", adapter_source_path
    )
    adapter = importlib.util.module_from_spec(adapter_spec)
    adapter_spec.loader.exec_module(adapter)

    class _BlockingPort:
        def __init__(self):
            self._secret = secret

        def __repr__(self):
            return "<v3-05d child fixture blocking read port>"

        def read_continuation(self):
            global entries
            entries += 1
            server = SubprocessASGIServer()
            process = getattr(server, "server_process", None)
            entry = {
                "entries": entries,
                "writer_pid": os.getpid(),
                "server_pid": getattr(process, "pid", None),
                "server_address": getattr(server, "address", None),
                "server_running": bool(
                    getattr(server, "running", False)
                ),
                "socket_destinations": sorted(
                    set(socket_destinations)
                ),
                "repo_opens": sorted(set(repo_opens)),
            }
            with open(
                os.path.join(sync_dir, "port-entry.json"), "w"
            ) as handle:
                handle.write(json.dumps(entry))
                handle.flush()
                os.fsync(handle.fileno())
            while True:
                time.sleep(0.2)

    adapter.observe_continuation_read(
        port=_BlockingPort(), return_state=True
    )
except BaseException:
    # Reaching here means the writer FAILED to block in its port: the
    # abrupt-interruption path never runs this branch. Record the
    # failure for the parent and exit nonzero; no drain, stop, result
    # payload, or print exists on any path of this program, because
    # the parent owns every bounded cleanup identity.
    with open(
        os.path.join(sync_dir, "writer-error.txt"), "w"
    ) as handle:
        handle.write(traceback.format_exc())
    raise SystemExit(1)
"""


def _interruption_process_alive(pid: int) -> bool:
    """Exact-PID liveness on POSIX; no enumeration of other processes.

    A ``/proc`` zombie read comes first so a terminated service that
    still awaits reaping never reads as alive.
    """

    proc_stat = Path(f"/proc/{int(pid)}/stat")
    if proc_stat.exists():
        fields = (
            proc_stat.read_text(encoding="utf-8").rpartition(")")[2].split()
        )
        if fields and fields[0] == "Z":
            return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_interruption_process_gone(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _interruption_process_alive(pid):
            return True
        time.sleep(0.2)
    return not _interruption_process_alive(pid)


def _interruption_group_members(process_group_id: int) -> dict[int, str]:
    """Members (PID to /proc state) of one exact test-owned group.

    Verification only — never a kill-target discovery mechanism: the
    scan matches ``pgrp`` against the one group this scenario created
    by exact ID, the same membership evidence the disposable probe
    captured before implementation (the writer's group holds exactly
    the writer and the Prefect service, nothing else).
    """

    members: dict[int, str] = {}
    for stat_path in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = (
                stat_path.read_text(encoding="utf-8")
                .rpartition(")")[2]
                .split()
            )
        except OSError:
            continue  # a process exiting mid-scan
        if len(fields) > 2 and int(fields[2]) == process_group_id:
            members[int(stat_path.parent.name)] = fields[0]
    return members


def _wait_interruption_group_reaped(
    process_group_id: int, timeout: float
) -> bool:
    """Bounded wait until the owned group holds no live member."""

    def _reaped() -> bool:
        members = _interruption_group_members(process_group_id)
        return not members or set(members.values()) == {"Z"}

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _reaped():
            return True
        time.sleep(0.2)
    return _reaped()


def _wait_for_interruption_json(
    path: Path, timeout: float, process: subprocess.Popen | None = None
) -> dict | None:
    """Bounded wait for one fixed synchronization file to parse as JSON.

    Returns ``None`` on timeout or when the passed child process exited
    first (the caller distinguishes the two by the process state).
    """

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
        if process is not None and process.poll() is not None:
            return None
        time.sleep(0.25)
    return None


def _interruption_log_tail(path: Path, limit: int = 2000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-limit:]
    except OSError:
        return "<unreadable>"


def _read_only_interruption_store_state(state_root: Path) -> dict:
    """Logical read of the interruption store, read-only in intent.

    The abrupt interruption can leave the sqlite WAL unrecovered, which
    a ``mode=ro`` connection cannot repair, so the read falls back to a
    read-write connection under ``PRAGMA query_only=ON`` (the physical
    WAL recovery that may cause is never a logical store change, and
    the scenario's equality assertion compares logical fields only,
    never the recorded mode).
    """

    database_path = state_root / "prefect.db"
    if not database_path.exists():
        return {"present": False}
    state: dict = {"present": True}

    def _query_only() -> sqlite3.Connection:
        connection = sqlite3.connect(str(database_path))
        connection.execute("PRAGMA query_only=ON")
        return connection

    def _read_only() -> sqlite3.Connection:
        return sqlite3.connect(database_path.as_uri() + "?mode=ro", uri=True)

    for label, connect in (("ro", _read_only), ("query_only", _query_only)):
        connection = None
        try:
            connection = connect()
            state["mode"] = label
            state["counts"] = {
                table: connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()[0]
                for table in ("flow", "flow_run", "task_run")
            }
            state["flow_run_states"] = [
                list(row)
                for row in connection.execute(
                    "SELECT state_type, state_name, run_count FROM flow_run"
                )
            ]
            state["task_run_states"] = [
                list(row)
                for row in connection.execute(
                    "SELECT state_type, state_name, run_count FROM task_run"
                )
            ]
            break
        except sqlite3.Error as error:
            state[f"{label}_error"] = f"{type(error).__name__}: {error}"
        finally:
            if connection is not None:
                connection.close()
    return state


def _logical_interruption_store_state(state: dict) -> dict:
    return {
        key: state[key]
        for key in ("present", "counts", "flow_run_states", "task_run_states")
        if key in state
    }


@requires_prefect_poc
def test_abruptly_interrupted_writer_is_reaped_and_unreported_by_terminal_reader(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    if sys.platform.startswith("win") or not Path("/proc").is_dir():
        # The frozen ADR's ownership gate, as the probe measured it: the
        # scenario runs only where exact reaping was proven — POSIX
        # sessions/groups with ``/proc``. On Windows the venv
        # ``python.exe`` trampoline splits the interpreter PID from the
        # Popen PID, so a service PID reported by the child cannot be
        # re-verified as this test's own before it is stopped; skip
        # BEFORE any side effect rather than kill by an unverified
        # identity.
        pytest.skip("interruption ownership is proven only on POSIX")
    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    semantic_before = (_digest(occurrence), _digest(projection))

    state_root = tmp_path / "interruption-state-root"
    state_root.mkdir()
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    sync_dir = state_root / "sync"
    sync_dir.mkdir()
    marker_path = sync_dir / _INTERRUPTION_MARKER_FILE_NAME

    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PREFECT_")
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    writer_start = tmp_path / "writer-start"
    writer_start.mkdir()
    writer_stdout_path = state_root / "writer-stdout.log"
    writer_stderr_path = state_root / "writer-stderr.log"
    writer_stdout = open(
        writer_stdout_path, "w", encoding="utf-8", errors="replace"
    )
    writer_stderr = open(
        writer_stderr_path, "w", encoding="utf-8", errors="replace"
    )
    reader_stdout_path = state_root / "reader-stdout.log"
    reader_stderr_path = state_root / "reader-stderr.log"
    writer: subprocess.Popen | None = None
    reader: subprocess.Popen | None = None
    reader_stdout = None
    reader_stderr = None
    real_writer_pid: int | None = None
    server_pid: int | None = None
    try:
        writer = subprocess.Popen(
            [
                sys.executable,
                "-c",
                _INTERRUPTION_WRITER_SOURCE,
                str(state_root),
                str(isolated_cwd),
                str(PROJECT_ROOT),
                str(sync_dir),
                FIXTURE_SECRET,
            ],
            cwd=str(writer_start),
            env=environment,
            stdout=writer_stdout,
            stderr=writer_stderr,
            start_new_session=True,
        )
        entry = _wait_for_interruption_json(
            marker_path, _INTERRUPTION_WRITER_READY_TIMEOUT, writer
        )
        if entry is None:
            raise AssertionError(
                "writer never recorded its one port entry; exited="
                f"{writer.poll()}; error-file="
                f"{(sync_dir / 'writer-error.txt').exists()}; stderr="
                f"{_interruption_log_tail(writer_stderr_path)}"
            )

        # Exactly one recorded entry, from the exact interpreter
        # identity the test parent holds, against the retained
        # ephemeral service of this one run.
        assert entry["entries"] == 1, entry
        real_writer_pid = int(entry["writer_pid"])
        assert real_writer_pid == writer.pid, (real_writer_pid, writer.pid)
        server_pid = entry["server_pid"]
        assert isinstance(server_pid, int), entry
        assert entry["server_running"] is True, entry
        address = urlsplit(str(entry["server_address"]))
        assert address.hostname == "127.0.0.1", entry["server_address"]
        assert address.port is not None and address.port > 0
        for host in entry["socket_destinations"]:
            assert (
                host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
            ), host
        extra_writer_opens = {
            path
            for path in entry["repo_opens"]
            if not _allowed_child_repo_open(path)
        }
        assert extra_writer_opens == set(), extra_writer_opens

        # Ownership, verified before any interruption: the writer is a
        # session/group leader by construction (``start_new_session``),
        # the retained service identity came from Prefect's own Popen
        # inside the test-owned writer, and ``/proc`` proves the
        # service is the writer's child, that both share exactly the
        # writer's group, and that the group holds NO other member.
        server_stat_fields = (
            Path(f"/proc/{server_pid}/stat")
            .read_text(encoding="utf-8")
            .rpartition(")")[2]
            .split()
        )
        assert int(server_stat_fields[1]) == real_writer_pid, (
            server_stat_fields[:4]
        )
        assert int(server_stat_fields[2]) == writer.pid, (
            server_stat_fields[:4]
        )
        group_members = _interruption_group_members(writer.pid)
        assert set(group_members) == {writer.pid, server_pid}, group_members
        assert _interruption_process_alive(real_writer_pid)
        assert _interruption_process_alive(server_pid)

        # One abrupt interruption of exactly the test-owned process
        # group — the service is a member, so one signal reaps both —
        # then bounded verification of both verified members and the
        # whole group. No bare service PID is ever signaled: if the
        # group signal failed to reap a member, the group verification
        # fails closed and the finalizer below re-signals only this
        # same retained owned group (or preserves the root).
        os.killpg(writer.pid, signal.SIGKILL)
        writer.wait(timeout=_INTERRUPTION_STOP_TIMEOUT)
        if writer.poll() is None:  # pragma: no cover - defensive
            writer.kill()
            writer.wait(timeout=_INTERRUPTION_STOP_TIMEOUT)
        assert _wait_interruption_process_gone(
            real_writer_pid, _INTERRUPTION_STOP_TIMEOUT
        ), real_writer_pid
        assert _wait_interruption_process_gone(
            server_pid, _INTERRUPTION_STOP_TIMEOUT
        ), server_pid
        assert _wait_interruption_group_reaped(
            writer.pid, _INTERRUPTION_STOP_TIMEOUT
        ), writer.pid
        assert not (sync_dir / "writer-error.txt").exists()
        marker_text_after_interrupt = marker_path.read_text(encoding="utf-8")
        assert json.loads(marker_text_after_interrupt)["entries"] == 1

        # The raw store, read strictly after every owned process and
        # group is verified gone, holds exactly what Prefect 3.8.8 had
        # persisted at the moment of the abrupt interruption: the one
        # flow run in a state OUTSIDE the frozen terminal set, and at
        # most ONE task-run row, likewise strictly nonterminal — the
        # pinned engine creates the sync task run locally
        # (``_create_task_run_locally`` in ``prefect.task_engine``) and
        # persists its state lazily, so the exact task-run row count at
        # the block point is a measured platform timing fact (zero on
        # the Windows probe run, one on the Linux exact-pin run), never
        # a terminal one: nothing terminal can exist for a task whose
        # port call never returned.
        store_after_interruption = _read_only_interruption_store_state(
            state_root
        )
        assert store_after_interruption["present"] is True
        counts = store_after_interruption["counts"]
        assert counts["flow"] == 1, counts
        assert counts["flow_run"] == 1, counts
        assert counts["task_run"] in (0, 1), counts
        raw_flow_states = {
            row[0] for row in store_after_interruption["flow_run_states"]
        }
        raw_task_states = {
            row[0] for row in store_after_interruption["task_run_states"]
        }
        assert raw_flow_states, store_after_interruption
        assert raw_flow_states.isdisjoint(
            POC.adapter.POC_TERMINAL_STATE_TYPES
        ), raw_flow_states
        assert len(store_after_interruption["task_run_states"]) == (
            counts["task_run"]
        ), store_after_interruption
        assert raw_task_states.isdisjoint(
            POC.adapter.POC_TERMINAL_STATE_TYPES
        ), raw_task_states

        # Fresh reader interpreter on the same isolated root: the
        # UNMODIFIED 05B two-process reader program (role ``reader``
        # with its established arguments), launched by this test in its
        # OWN session/process group so its ephemeral service is a
        # member and a bounded group stop can never orphan it. It
        # invokes only the parameter-free terminal-only reader (twice,
        # proving an identical read), drains and reaps its own service,
        # and exits naturally with its reviewed payload.
        reader_start = tmp_path / "reader-start"
        reader_start.mkdir()
        reader_stdout = open(
            reader_stdout_path, "w", encoding="utf-8", errors="replace"
        )
        reader_stderr = open(
            reader_stderr_path, "w", encoding="utf-8", errors="replace"
        )
        reader = subprocess.Popen(
            [
                sys.executable,
                "-c",
                _TWO_PROCESS_CHILD_SOURCE,
                "reader",
                str(state_root),
                str(isolated_cwd),
                str(PROJECT_ROOT),
                FIXTURE_SECRET,
                FIXED_READ_FAILURE_TEXT,
            ],
            cwd=str(reader_start),
            env=environment,
            stdout=reader_stdout,
            stderr=reader_stderr,
            start_new_session=True,
        )
        try:
            reader.wait(timeout=_INTERRUPTION_READER_TIMEOUT)
        except subprocess.TimeoutExpired:
            # A timeout is a failed characterization, never a pass:
            # stop the reader's whole owned group (the service is a
            # member of exactly that group) and fail only after it is
            # verified gone.
            os.killpg(reader.pid, signal.SIGKILL)
            reader.wait(timeout=_INTERRUPTION_STOP_TIMEOUT)
            assert _wait_interruption_group_reaped(
                reader.pid, _INTERRUPTION_STOP_TIMEOUT
            ), reader.pid
            raise AssertionError(
                "reader exceeded its bounded timeout; its owned group "
                "was stopped and verified gone"
            ) from None
        assert reader.returncode == 0, (
            _interruption_log_tail(reader_stdout_path)
            + _interruption_log_tail(reader_stderr_path)
        )
        reader_stdout_text = reader_stdout_path.read_text(
            encoding="utf-8", errors="replace"
        )
        reader_stderr_text = reader_stderr_path.read_text(
            encoding="utf-8", errors="replace"
        )
        payload = None
        for line in reader_stdout_text.splitlines():
            if line.startswith(_CHILD_RESULT_MARK):
                payload = json.loads(line[len(_CHILD_RESULT_MARK) :])
        assert payload is not None, reader_stdout_text
        assert payload["server_reaped"] is True, payload
        assert payload["second_read_identical"] is True, payload
        assert _wait_interruption_group_reaped(
            reader.pid, _INTERRUPTION_STOP_TIMEOUT
        ), reader.pid

        # The characterization: the terminal-only reader returns NO
        # record for the interrupted run — an empty terminal result is
        # an observation, never success — so no nonterminal run is
        # misreported as terminal or as success by this reader.
        assert payload["reader_history"] == {
            "flow_run_records": [],
            "task_run_records": [],
        }, payload["reader_history"]

        # No replay across the interruption or the reader: the marker
        # still records exactly one entry, byte-identical throughout.
        assert (
            marker_path.read_text(encoding="utf-8")
            == marker_text_after_interrupt
        )
        assert json.loads(marker_text_after_interrupt)["entries"] == 1

        # Reader isolation boundaries: no configured API target, the
        # settings-resolved store inside the explicit root, loopback-only
        # sockets, repository opens limited to the adapter trio, the
        # isolated cwd held, and the secret on no child-visible surface.
        assert payload["api_url"] == "None", payload
        database_url = payload["database_url"]
        assert database_url.startswith("sqlite+aiosqlite:///"), database_url
        assert str(state_root) in database_url, database_url
        for host in payload["socket_destinations"]:
            assert (
                host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
            ), host
        extra_reader_opens = {
            path
            for path in payload["repo_opens"]
            if not _allowed_child_repo_open(path)
        }
        assert extra_reader_opens == set(), extra_reader_opens
        assert payload["cwd_isolated"] is True, payload
        reader_address = urlsplit(str(payload["server_address"]))
        assert reader_address.hostname == "127.0.0.1", payload
        assert reader_address.port is not None and reader_address.port > 0

        # The reader mutated nothing in the store Prefect kept.
        store_after_reader = _read_only_interruption_store_state(state_root)
        assert _logical_interruption_store_state(store_after_reader) == (
            _logical_interruption_store_state(store_after_interruption)
        )

        # No semantic outcome was emitted or changed: the ENTIRE fixture
        # occurrence — evidence refs, semantic fingerprints, registration
        # facts, the checkpoint prefix — and the pure continuation
        # projection are digest-equal around the whole two-process
        # scenario, the DomainJob/checkpoint snapshot is byte/value-equal,
        # and no semantic marker (a green claim, the fixture secret, or
        # any fixture fingerprint constant) appears on any scenario
        # surface the children, the marker, or the store produced.
        assert semantic_before == (
            _digest(occurrence),
            _digest(project_daily_review_sidecar_continuation(occurrence)),
        )
        scenario_surfaces = (
            reader_stdout_text
            + reader_stderr_text
            + json.dumps(payload)
            + marker_text_after_interrupt
            + json.dumps(store_after_reader, default=str)
            + _interruption_log_tail(writer_stdout_path)
            + _interruption_log_tail(writer_stderr_path)
        )
        for banned in ("GREEN", FIXTURE_SECRET, SHA_A, SHA_B, SHA_C):
            assert banned not in scenario_surfaces, banned
        after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
        assert after == before
    finally:
        # Frozen bounded cleanup. The accepted ownership boundary is
        # the retained test-owned process GROUP (the writer's and the
        # reader's — each created by this test and verified
        # pre-interruption to hold only this fixture's members). A
        # group whose owner process is still alive is signaled once
        # through its group ID; a group that then fails the reaped
        # verification is re-signaled exactly once more and waited on.
        # NO bare ephemeral service PID is ever signaled: a PID merely
        # reported by a child carries no retained OS handle here, so it
        # could have exited, been reused, or escaped, and killing it
        # could hit an unrelated process. After the group cleanup every
        # KNOWN retained PID gets a liveness-only verification — a
        # survivor (a service that escaped its group, or an
        # exited-and-reused PID, indistinguishable and equally
        # uncertain) is never signaled and never treated as clean. Any
        # unreaped group or surviving PID fails closed: the log handles
        # are closed but the temporary root is PRESERVED for diagnosis
        # — never removed — and the failure is never converted into a
        # pass.
        for owned_process in (writer, reader):
            if owned_process is not None and owned_process.poll() is None:
                try:
                    os.killpg(owned_process.pid, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    owned_process.wait(timeout=_INTERRUPTION_STOP_TIMEOUT)
                except subprocess.TimeoutExpired:  # pragma: no cover
                    pass
        unreaped_groups: list[int] = []
        for owned_process in (writer, reader):
            if owned_process is None:
                continue
            if _wait_interruption_group_reaped(
                owned_process.pid, _INTERRUPTION_STOP_TIMEOUT
            ):
                continue
            try:
                os.killpg(owned_process.pid, signal.SIGKILL)
            except OSError:
                pass
            if not _wait_interruption_group_reaped(
                owned_process.pid, _INTERRUPTION_STOP_TIMEOUT
            ):
                unreaped_groups.append(owned_process.pid)
        # Liveness-only verification of every known retained PID — in
        # particular a service that escaped its verified group before
        # the interruption (the pre-interruption pgrp assertion in the
        # body fails exactly then, landing here with the PID known and
        # possibly alive): never a signal, and any survivor blocks the
        # root removal below alongside an unreaped group.
        surviving_retained_pids = [
            retained_pid
            for retained_pid in (real_writer_pid, server_pid)
            if retained_pid is not None
            and _interruption_process_alive(retained_pid)
        ]
        for handle in (
            writer_stdout,
            writer_stderr,
            reader_stdout,
            reader_stderr,
        ):
            if handle is not None:
                handle.close()
        if unreaped_groups or surviving_retained_pids:
            raise AssertionError(
                "test-owned process cleanup could not be verified; "
                "preserving the temporary root for diagnosis: "
                f"{state_root} (unreaped groups: {unreaped_groups}; "
                f"surviving retained PIDs: {surviving_retained_pids})"
            )
        _remove_two_process_state_root(state_root)


def test_interruption_writer_child_loads_adapter_without_trader_package() -> None:
    # Static, runs everywhere: the 05D writer child never imports the
    # trader package (whose initializer parses the repo-root .env.local
    # at import time) and loads the adapter from its exact source
    # file, the same credential-read boundary as the 05B children —
    # the scenario's fresh reader IS the 05B child program, already
    # pinned by its own static test; the runtime repository-open
    # allowlist proves the same boundary on both live children.
    tree = ast.parse(_INTERRUPTION_WRITER_SOURCE, filename="<05d-writer>")
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    for name in imported:
        assert not (name == "trader" or name.startswith("trader.")), name
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "spec_from_file_location"
        for node in ast.walk(tree)
    ), "the children must load the adapter by exact source file"


# -- V3-05E1 fixture-only schedule metadata characterization --------------------
#
# The frozen 05E1 ADR question, as falsifiable evidence: one explicitly
# synthetic, future-only cron schedule — every field a frozen module
# literal — is persisted as PAUSED-DEPLOYMENT METADATA in the isolated
# local Prefect store through the same direct local API loopback path
# 05B already uses (a serialized schedule object alone is in-memory
# only in the pinned version), a writer process exits, and a fresh
# reader process re-reads the identical normalized operational fields
# (same deployment id, paused flag, cron, named IANA timezone, frozen
# day-or semantic) and interprets the same first next-fire UTC instant
# from the same explicit fixed timezone-aware observation instant. The
# interpretation path is the pinned server cron model reconstructed
# from the persisted fields — the read-back client model carries the
# fields but no date method — and the pinned schema's two measured
# fail-closed gaps (it accepts a missing timezone, and its date helper
# accepts a timezone-naive anchor and defaults an omitted one to the
# wall clock) are rejected by the adapter surface itself, before any
# Prefect call. The DST interpretation around the 2026-11-01
# America/New_York fall-back boundary is verified against an
# independent stdlib IANA-database derivation (the ambiguous 01:30
# local time resolves to its first occurrence), never against the
# adapter's own output. No workflow/deployment serving runtime
# (serve, worker, agent), scheduler, or flow/task execution is started
# or invoked anywhere: the flow row is created from a name only, the
# deployment is paused, and the store gains zero flow/task runs. The
# one service that starts is the explicitly test-owned Prefect loopback
# API process behind the direct local client — the 05A–05D-permitted
# exception — stopped and reaped by each child's teardown. A persisted
# schedule and its next fire
# are operational metadata and observations only — nothing here is or
# creates a DomainJob, candidate, checkpoint, approval, trade, retry,
# semantic outcome, or execution authority.


def test_synthetic_schedule_constants_are_frozen_literals() -> None:
    # Static, runs everywhere: the one schedule description is exactly
    # five module literals — the two frozen names, the cron expression,
    # the named IANA timezone, and the day-or semantic — each pinned as
    # a plain constant. Nothing is derived from a call, name lookup, or
    # attribute, so no schedule field can silently become
    # time/environment/host-machine dependent.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    literals = {
        "POC_SCHEDULE_FLOW_NAME": "synthetic-schedule-metadata-poc-05e1",
        "POC_SCHEDULE_DEPLOYMENT_NAME": "future-only-fixture-schedule-05e1",
        "POC_SCHEDULE_CRON": "30 1 1 * *",
        "POC_SCHEDULE_TIMEZONE": "America/New_York",
    }
    assigned: dict[str, object] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id in literals or target.id == "POC_SCHEDULE_DAY_OR":
                assert isinstance(node.value, ast.Constant), target.id
                assigned[target.id] = node.value.value
    assert assigned == {**literals, "POC_SCHEDULE_DAY_OR": True}

    # The persist and read functions take no argument at all — no
    # caller selector of any kind — and the interpretation function
    # takes exactly the record plus the explicit observation instant,
    # with no default: the fixture always supplies the anchor, so no
    # call can silently fall back to the wall clock.
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "persist_local_synthetic_schedule",
        "read_local_synthetic_schedule",
    ):
        parameters = functions[name].args
        assert [argument.arg for argument in parameters.args] == [], name
        assert parameters.vararg is None and parameters.kwarg is None, name
        assert parameters.kwonlyargs == [], name
        assert parameters.defaults == [] and parameters.kw_defaults == [], name
    interpretation = functions["first_scheduled_fire_utc"].args
    assert [argument.arg for argument in interpretation.args] == [
        "record",
        "observation_instant",
    ]
    assert interpretation.defaults == [], "the observation instant has no default"


def test_adapter_import_surface_is_frozen() -> None:
    # Static, runs everywhere: every module the adapter may ever
    # import — top-level or lazily inside a function — is pinned to
    # exactly this set. Prefect appears only through its pinned client
    # API, its two schedule schema modules, and the flow/task
    # decorators; no stdlib or third-party configuration, process,
    # network, or database module can be added silently, and nothing
    # from this repository is ever imported by the adapter.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    imported: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(("", alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "no relative imports in the adapter"
            imported.update((node.module, alias.name) for alias in node.names)
    assert imported == {
        ("", "asyncio"),
        ("dataclasses", "dataclass"),
        ("datetime", "UTC"),
        ("datetime", "datetime"),
        ("prefect", "flow"),
        ("prefect", "task"),
        ("typing", "Protocol"),
        ("typing", "runtime_checkable"),
        ("prefect.client.orchestration", "get_client"),
        ("prefect.client.schemas.actions", "DeploymentScheduleCreate"),
        ("prefect.client.schemas.filters", "DeploymentFilter"),
        ("prefect.client.schemas.filters", "DeploymentFilterId"),
        ("prefect.client.schemas.filters", "FlowFilter"),
        ("prefect.client.schemas.filters", "FlowFilterName"),
        ("prefect.client.schemas.schedules", "CronSchedule"),
        ("prefect.client.schemas.sorting", "FlowRunSort"),
        ("prefect.client.schemas.sorting", "TaskRunSort"),
        ("prefect.server.schemas.schedules", "CronSchedule"),
    }


def test_synthetic_schedule_surface_has_no_execution_channel() -> None:
    # Static, runs everywhere: the adapter text carries no run
    # creation, deployment execution, serving, worker, or scheduling
    # channel at all — the 05E1 surface may only create the metadata
    # rows and read/interpret them. Any execution-shaped call text
    # fails here before any Prefect import runs.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    for banned in (
        "create_flow_run",
        "run_deployment",
        "serve(",
        ".work(",
        "flow.deploy",
        "agent",
    ):
        assert banned not in source, banned


def test_schedule_child_loads_adapter_without_trader_package() -> None:
    # Static, runs everywhere: the 05E1 children never import the
    # trader package (whose initializer parses the repo-root .env.local
    # at import time) and load the adapter from its exact source file —
    # the same credential-read boundary as the 05B/05D children, proven
    # at runtime by the repository-open allowlist below.
    tree = ast.parse(_SCHEDULE_CHILD_SOURCE, filename="<05e1-child>")
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    for name in imported:
        assert not (name == "trader" or name.startswith("trader.")), name
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "spec_from_file_location"
        for node in ast.walk(tree)
    ), "the child must load the adapter by exact source file"


@requires_prefect_poc
def test_first_scheduled_fire_fails_closed_on_invalid_inputs() -> None:
    # The two fail-closed gates exist because the probe measured the
    # pinned version silently accepting both hazards: the pinned cron
    # schema round-trips a MISSING timezone as null, and the pinned
    # server date helper accepts a timezone-NAIVE anchor (defaulting
    # an omitted one to the wall clock). Both facts are asserted
    # first, so the gates below can never quietly become unnecessary.
    import asyncio

    from prefect.client.schemas.schedules import CronSchedule
    from prefect.server.schemas.schedules import (
        CronSchedule as ServerCronSchedule,
    )

    accepted = CronSchedule(
        cron=POC.adapter.POC_SCHEDULE_CRON, timezone=None
    )
    assert accepted.timezone is None
    server_schedule = ServerCronSchedule(
        cron=POC.adapter.POC_SCHEDULE_CRON,
        timezone=POC.adapter.POC_SCHEDULE_TIMEZONE,
        day_or=True,
    )
    naive_dates = asyncio.run(
        server_schedule.get_dates(1, start=datetime(2026, 10, 25, 0, 0))
    )
    assert naive_dates, "the pinned helper must still accept naive anchors"

    # Every invalid input raises before any fire time is produced: a
    # naive observation instant, a timezone-naive record, an
    # unsupported schedule type, a malformed cron, and an invalid
    # timezone name — no silent fallback, no host-timezone coercion,
    # no fabricated fire time.
    from dataclasses import replace

    from pydantic import ValidationError

    record = POC.adapter.SyntheticScheduleRecord(
        deployment_id="deployment-synthetic-fixture",
        deployment_name=POC.adapter.POC_SCHEDULE_DEPLOYMENT_NAME,
        paused=True,
        schedule_active=True,
        schedule_type="CRON",
        cron=POC.adapter.POC_SCHEDULE_CRON,
        timezone=POC.adapter.POC_SCHEDULE_TIMEZONE,
        day_or=POC.adapter.POC_SCHEDULE_DAY_OR,
    )
    aware = datetime(2026, 10, 25, 0, 0, tzinfo=UTC)
    # One valid interpretation through the frozen record and an aware
    # anchor first — pure, no store and no service: the returned
    # observation is exactly the declared stdlib timezone-aware UTC
    # datetime, never the pinned helper's pendulum datetime.
    valid_fire = POC.adapter.first_scheduled_fire_utc(record, aware)
    assert type(valid_fire) is datetime
    assert valid_fire.utcoffset() == timedelta(0)
    with pytest.raises(ValueError):
        POC.adapter.first_scheduled_fire_utc(record, datetime(2026, 10, 25))
    with pytest.raises(ValueError):
        POC.adapter.first_scheduled_fire_utc(
            replace(record, timezone=""), aware
        )
    with pytest.raises(ValueError):
        POC.adapter.first_scheduled_fire_utc(
            replace(record, schedule_type="INTERVAL"), aware
        )
    with pytest.raises(ValidationError):
        POC.adapter.first_scheduled_fire_utc(
            replace(record, cron="99 * * * *"), aware
        )
    with pytest.raises(ValidationError):
        POC.adapter.first_scheduled_fire_utc(
            replace(record, timezone="Not/AZone"), aware
        )


_SCHEDULE_CHILD_RESULT_MARK = "V3-05E1-CHILD "

#: The one 05E1 child program for both roles (plain string, no
#: interpolation — the 05B pattern): every value crosses as argv. The
#: writer persists the frozen schedule through the adapter and reads
#: it back; the fresh reader — launched with hostile PREFECT_* overrides
#: in its environment and a hostile configured working directory —
#: only reads. Both interpret the first next fire at two explicit
#: fixed timezone-aware anchors (ISO strings in argv, never the wall
#: clock), repeat every observation, and prove the fail-closed matrix
#: inside their own process. No flow or task exists anywhere in this
#: program: it touches schedule METADATA only.
_SCHEDULE_CHILD_SOURCE = """
import importlib.util
import json
import os
import sys
import traceback

role, state_root, isolated_cwd, repo_root, secret, anchor_before, (
    anchor_after
) = sys.argv[1:8]

socket_destinations = []
repo_opens = []


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            repo_prefix = os.path.normcase(repo_root)
            if normalized.startswith(repo_prefix + os.sep):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

# The 05A isolation protocol, owned by the child itself (the 05B
# pattern): scrub every inherited PREFECT_* override — including the
# hostile ones the parent injects into the reader's environment on
# purpose — pin exactly the five isolated-run values for the explicit
# state root, and enter the isolated empty working directory BEFORE
# the first Prefect import.
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.chdir(isolated_cwd)

payload = {"role": role}
workers = None
server_cls = None
try:
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from datetime import datetime

    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker
    from prefect.server.api.server import SubprocessASGIServer
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
    )

    # Credential-read boundary (the 05B rule): the adapter is loaded
    # from its exact source file — never by importing the trader
    # package, whose initializer parses the repo-root .env.local at
    # import time. No flow is imported or defined here at all: this
    # program persists and reads schedule METADATA only.
    adapter_source_path = os.path.join(
        repo_root, "trader", "runtime", "sidecar_prefect_poc.py"
    )
    adapter_spec = importlib.util.spec_from_file_location(
        "v3_05e1_child_sidecar_prefect_poc", adapter_source_path
    )
    adapter = importlib.util.module_from_spec(adapter_spec)
    adapter_spec.loader.exec_module(adapter)

    workers = (APILogWorker, EventsWorker)
    server_cls = SubprocessASGIServer
    payload["database_url"] = str(
        PREFECT_API_DATABASE_CONNECTION_URL.value()
    )
    payload["api_url"] = str(PREFECT_API_URL.value())

    def _record_dict(record):
        return {
            "deployment_id": record.deployment_id,
            "deployment_name": record.deployment_name,
            "paused": record.paused,
            "schedule_active": record.schedule_active,
            "schedule_type": record.schedule_type,
            "cron": record.cron,
            "timezone": record.timezone,
            "day_or": record.day_or,
        }

    if role == "writer":
        record = adapter.persist_local_synthetic_schedule()
    else:
        record = adapter.read_local_synthetic_schedule()
    payload["record"] = _record_dict(record)
    payload["second_read_identical"] = (
        _record_dict(adapter.read_local_synthetic_schedule())
        == payload["record"]
    )

    # Two explicit fixed timezone-aware observation anchors spanning
    # the 2026-11-01 America/New_York fall-back boundary, parsed from
    # ISO strings passed as argv — never the wall clock.
    observation_instants = {
        "before": datetime.fromisoformat(anchor_before),
        "after": datetime.fromisoformat(anchor_after),
    }
    for label, instant in observation_instants.items():
        payload["next_fire_" + label] = (
            adapter.first_scheduled_fire_utc(record, instant).isoformat()
        )
        payload["next_fire_repeat_" + label] = (
            adapter.first_scheduled_fire_utc(record, instant).isoformat()
        )

    # Fail-closed proof in both processes: each invalid input raises
    # before any fire time is produced.
    def _error_class(thunk):
        try:
            thunk()
        except BaseException as error:
            return type(error).__name__
        return "ACCEPTED"

    def _tampered(**changes):
        fields = _record_dict(record)
        fields.update(changes)
        return adapter.SyntheticScheduleRecord(**fields)

    payload["malformed"] = {
        "naive_anchor": _error_class(
            lambda: adapter.first_scheduled_fire_utc(
                record, datetime(2026, 10, 25)
            )
        ),
        "timezoneless_record": _error_class(
            lambda: adapter.first_scheduled_fire_utc(
                _tampered(timezone=""),
                datetime.fromisoformat(anchor_before),
            )
        ),
        "bad_cron": _error_class(
            lambda: adapter.first_scheduled_fire_utc(
                _tampered(cron="99 * * * *"),
                datetime.fromisoformat(anchor_before),
            )
        ),
    }
    payload["exit_code"] = 0
except BaseException:
    payload["exit_code"] = 1
    payload["error"] = traceback.format_exc()

# The frozen 05A teardown order, owned by the child (the 05B pattern):
# drain the background workers while the ephemeral service still
# serves them, then stop and reap that service before this process
# exits.
if workers is not None and server_cls is not None:
    try:
        for worker in workers:
            worker.drain_all(timeout=10)
        server = server_cls()
        payload["server_address"] = server.address
        server.stop()
        payload["server_reaped"] = (
            server.server_process is None and server.running is False
        )
    except BaseException:
        payload["server_reaped"] = False
        payload.setdefault("error", traceback.format_exc())
        payload["exit_code"] = 1

payload["cwd_isolated"] = (
    os.path.normcase(os.getcwd()) == os.path.normcase(isolated_cwd)
)
payload["socket_destinations"] = sorted(set(socket_destinations))
payload["repo_opens"] = sorted(set(repo_opens))
text = json.dumps(payload, default=str)
if secret in text:
    print("V3-05E1-CHILD-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-05E1-CHILD " + role + " " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""


def _read_only_schedule_store_counts(state_root: Path) -> dict[str, int]:
    """Read-only sqlite row counts of the 05E1 schedule tables.

    The 05B read-only helper's exact protocol, over the five tables
    the 05E1 boundary observes: the metadata the writer may create
    (flow, deployment, deployment_schedule) and the execution tables
    that must stay at zero (flow_run, task_run). Read-only SQLite URI
    only; the repository tree and the production ``data/`` tree are
    never considered, listed, or opened.
    """

    database_path = state_root / "prefect.db"
    assert database_path.is_relative_to(state_root), database_path
    connection = sqlite3.connect(database_path.as_uri() + "?mode=ro", uri=True)
    try:
        counts: dict[str, int] = {}
        for table in (
            "flow",
            "flow_run",
            "task_run",
            "deployment",
            "deployment_schedule",
        ):
            counts[table] = connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
        return counts
    finally:
        connection.close()


def _spawn_schedule_child(
    *,
    role: str,
    state_root: Path,
    isolated_cwd: Path,
    spawn_cwd: Path,
    hostile: bool,
    hostile_home: Path | None,
    anchor_before: str,
    anchor_after: str,
) -> tuple:
    """Run one 05E1 child under the isolation protocol and parse it."""

    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PREFECT_")
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if hostile:
        assert hostile_home is not None
        environment["PREFECT_API_URL"] = _HOSTILE_DOTENV_API_URL
        environment["PREFECT_API_DATABASE_CONNECTION_URL"] = (
            _HOSTILE_DOTENV_DATABASE_URL
        )
        environment["PREFECT_HOME"] = str(hostile_home)
        environment["PREFECT_SERVER_API_HOST"] = "0.0.0.0"
        environment["PREFECT_SERVER_API_PORT"] = "9123"
        environment["PREFECT_PROFILES_PATH"] = str(
            hostile_home / "profiles.toml"
        )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _SCHEDULE_CHILD_SOURCE,
            role,
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            FIXTURE_SECRET,
            anchor_before,
            anchor_after,
        ],
        cwd=spawn_cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    marker = _SCHEDULE_CHILD_RESULT_MARK + role + " "
    payload = None
    for line in result.stdout.splitlines():
        if line.startswith(marker):
            payload = json.loads(line[len(marker) :])
    return result, payload


@requires_prefect_poc
def test_synthetic_schedule_metadata_survives_process_exit_and_reads_back(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen 05E1 matrix, one two-process scenario: process A
    # (writer child) persists the frozen schedule as paused-deployment
    # metadata and exits naturally with its ephemeral service reaped;
    # process B (reader child, fresh interpreter, hostile overrides in
    # its environment and a hostile configured working directory)
    # reads the identical normalized record from the same explicit
    # root and interprets the identical first next-fire UTC instant at
    # both explicit anchors — with zero flow/task runs anywhere and
    # every table count unchanged across the reader.
    from zoneinfo import ZoneInfo

    occurrence = _occurrence()
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)

    state_root = tmp_path / "schedule-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()

    writer_start = tmp_path / "writer-start"
    writer_start.mkdir()
    hostile_dir = tmp_path / "hostile-reader-cwd"
    hostile_dir.mkdir()
    (hostile_dir / ".env").write_text(
        "PREFECT_API_URL="
        + _HOSTILE_DOTENV_API_URL
        + "\nPREFECT_API_DATABASE_CONNECTION_URL="
        + _HOSTILE_DOTENV_DATABASE_URL
        + "\n",
        encoding="utf-8",
    )
    hostile_home = hostile_dir / "hostile-home"

    new_york = ZoneInfo("America/New_York")
    anchor_before = datetime(2026, 10, 25, 0, 0, tzinfo=UTC).isoformat()
    anchor_after = datetime(2026, 11, 2, 12, 0, tzinfo=UTC).isoformat()
    # The independent stdlib IANA derivation both children must match:
    # the ambiguous 01:30 local time on the 2026-11-01 fall-back
    # resolves to its first occurrence (EDT, -04:00); December's fire
    # sits on the EST side (-05:00).
    expected_before = datetime(2026, 11, 1, 1, 30, tzinfo=new_york).astimezone(
        UTC
    )
    expected_after = datetime(2026, 12, 1, 1, 30, tzinfo=new_york).astimezone(
        UTC
    )
    expected = {
        "before": expected_before.isoformat(),
        "after": expected_after.isoformat(),
    }

    try:
        writer, writer_payload = _spawn_schedule_child(
            role="writer",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=writer_start,
            hostile=False,
            hostile_home=None,
            anchor_before=anchor_before,
            anchor_after=anchor_after,
        )
        counts_after_writer = _read_only_schedule_store_counts(state_root)
        reader, reader_payload = _spawn_schedule_child(
            role="reader",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=hostile_dir,
            hostile=True,
            hostile_home=hostile_home,
            anchor_before=anchor_before,
            anchor_after=anchor_after,
        )
        counts_after_reader = _read_only_schedule_store_counts(state_root)
    finally:
        _remove_two_process_state_root(state_root)

    assert writer.returncode == 0, writer.stdout + writer.stderr
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert writer_payload is not None and reader_payload is not None

    # Store-level execution and nonmutation proof: the writer created
    # exactly the synthetic metadata — one flow row (from the frozen
    # name only), one paused deployment, one schedule — and ZERO
    # flow/task runs (nothing executed, nothing due); the reader
    # changed no table at all.
    assert counts_after_reader == counts_after_writer
    assert counts_after_writer == {
        "flow": 1,
        "flow_run": 0,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }

    # Store separation, hermeticity, and reaping for BOTH children
    # (the 05B assertions): no API target configured, the
    # settings-resolved sqlite store inside the explicit root, every
    # socket destination loopback, the ephemeral service reaped, the
    # isolated cwd held, no repository file outside the adapter trio
    # (plus stale bytecode beside it) opened, and no secret rendered.
    for payload, process in (
        (writer_payload, writer),
        (reader_payload, reader),
    ):
        assert payload["api_url"] == "None", payload
        database_url = payload["database_url"]
        assert database_url.startswith("sqlite+aiosqlite:///"), database_url
        assert str(state_root) in database_url, database_url
        address = urlsplit(payload["server_address"])
        assert address.hostname == "127.0.0.1", payload["server_address"]
        assert address.port is not None and address.port > 0
        for host in payload["socket_destinations"]:
            assert (
                host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
            ), host
        assert payload["server_reaped"] is True, payload
        assert payload["cwd_isolated"] is True, payload
        extra = {
            path
            for path in payload["repo_opens"]
            if not _allowed_child_repo_open(path)
        }
        assert extra == set(), extra
        env_local_opens = [
            path
            for path in payload["repo_opens"]
            if os.path.basename(path) == ".env.local"
        ]
        assert env_local_opens == [], env_local_opens
        surfaces = process.stdout + process.stderr + json.dumps(payload)
        assert FIXTURE_SECRET not in surfaces

    # Cross-process schedule metadata identity: the fresh reader saw
    # the exact record the writer persisted — same deployment id, same
    # frozen normalized fields — and both processes' repeated reads
    # were identical.
    assert reader_payload["record"] == writer_payload["record"]
    record = writer_payload["record"]
    assert record["deployment_id"]
    assert record["deployment_name"] == POC.adapter.POC_SCHEDULE_DEPLOYMENT_NAME
    assert record["paused"] is True
    assert record["schedule_active"] is True
    assert record["schedule_type"] == "CRON"
    assert record["cron"] == POC.adapter.POC_SCHEDULE_CRON
    assert record["timezone"] == POC.adapter.POC_SCHEDULE_TIMEZONE
    assert record["day_or"] is True
    assert writer_payload["second_read_identical"] is True
    assert reader_payload["second_read_identical"] is True

    # Deterministic first next fire, cross-process: both processes, on
    # repeated interpretation, at both explicit anchors, produce the
    # exact independent stdlib IANA expectation — including across the
    # 2026-11-01 fall-back boundary — and every invalid input fails
    # closed in both processes before any fire time.
    for payload in (writer_payload, reader_payload):
        for label in ("before", "after"):
            assert payload["next_fire_" + label] == expected[label], payload
            assert (
                payload["next_fire_repeat_" + label] == expected[label]
            ), payload
        assert payload["malformed"] == {
            "naive_anchor": "ValueError",
            "timezoneless_record": "ValueError",
            "bad_cron": "ValidationError",
        }, payload

    # Cross-layer invariance: the fixture DomainJob and checkpoint
    # prefix are byte/value-equal before and after both processes, and
    # no operational text claims semantics.
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert "GREEN" not in json.dumps(writer_payload) + json.dumps(
        reader_payload
    )


# -- V3-05E2 fixture-only scheduled flow-run characterization ------------------
#
# The frozen 05E2 ADR question, as one falsifiable two-process
# scenario plus static boundary checks: a writer child on a fresh
# explicit temporary root creates ONLY the frozen synthetic fixture
# (one flow row from the name, one unpaused deployment holding one
# active literal cron schedule), invokes the exact deployment
# schedule endpoint exactly once with the frozen future UTC window
# and both run bounds pinned to one, and reads back exactly one
# SCHEDULED run at the frozen fire instant through only the four
# safe fields; a fresh reader child — hostile PREFECT_* overrides in
# its environment and a hostile configured working directory —
# re-reads the identical four fields with zero endpoint calls and
# zero store mutations. The store-level proof pins the exact fixture
# shape: one flow row, one deployment, one schedule, exactly one
# flow-run row, zero task-run rows, and unchanged counts across the
# reader. The scheduled row is operational Prefect state only —
# nothing here is or creates a DomainJob, candidate, checkpoint,
# approval, trade, execution result, or semantic outcome, and no
# background scheduler, worker, or serving runtime is ever started
# or consulted.


def test_scheduled_run_constants_are_frozen_literals() -> None:
    # Static, runs everywhere: the one scheduled-run fixture is
    # exactly eleven module literals — the two frozen names, the
    # three cron fields, the three frozen UTC instants (window
    # start, window end, and the exact fire the ADR's probe observed
    # its single run at), and the three explicit endpoint bounds.
    # Nothing is derived from a call, name lookup, attribute, or the
    # wall clock, so no scheduled-run field can silently become
    # time/environment/host-machine dependent.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    plain_literals = {
        "POC_SCHEDULED_RUN_FLOW_NAME": "synthetic-scheduled-run-poc-05e2",
        "POC_SCHEDULED_RUN_DEPLOYMENT_NAME": (
            "future-only-fixture-scheduled-run-05e2"
        ),
        "POC_SCHEDULED_RUN_CRON": "0 0 1 * *",
        "POC_SCHEDULED_RUN_TIMEZONE": "UTC",
        "POC_SCHEDULED_RUN_DAY_OR": True,
        "POC_SCHEDULED_RUN_MIN_TIME_SECONDS": 0,
        "POC_SCHEDULED_RUN_MIN_RUNS": 1,
        "POC_SCHEDULED_RUN_MAX_RUNS": 1,
    }
    datetime_literals = {
        "POC_SCHEDULED_RUN_WINDOW_START_UTC": (2030, 1, 1, 0, 0),
        "POC_SCHEDULED_RUN_WINDOW_END_UTC": (2031, 1, 1, 0, 0),
        "POC_SCHEDULED_RUN_FIRE_UTC": (2030, 1, 1, 0, 0),
    }
    assigned: dict[str, ast.expr] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id in plain_literals or target.id in datetime_literals:
                assigned[target.id] = node.value
    assert set(assigned) == set(plain_literals) | set(datetime_literals)
    for name, expected in plain_literals.items():
        assert isinstance(assigned[name], ast.Constant), name
        assert assigned[name].value == expected, name
    for name, expected_args in datetime_literals.items():
        call = assigned[name]
        assert isinstance(call, ast.Call), name
        assert isinstance(call.func, ast.Name), name
        assert call.func.id == "datetime", name
        assert all(isinstance(arg, ast.Constant) for arg in call.args), name
        assert [arg.value for arg in call.args] == list(expected_args), name
        assert [keyword.arg for keyword in call.keywords] == ["tzinfo"], name
        (timezone_keyword,) = call.keywords
        assert isinstance(timezone_keyword.value, ast.Name), name
        assert timezone_keyword.value.id == "UTC", name
    # The frozen fire instant is the window start itself: with the
    # frozen bounds the single materialized run lands exactly there.
    assert (
        datetime_literals["POC_SCHEDULED_RUN_FIRE_UTC"]
        == datetime_literals["POC_SCHEDULED_RUN_WINDOW_START_UTC"]
    )


def test_scheduled_run_surface_is_frozen_read_only_and_exact() -> None:
    # Static, runs everywhere: both scheduled-run functions take no
    # argument at all (no caller-selected deployment, schedule,
    # window, or time), the materializer performs exactly one call of
    # the exact schedule endpoint with the frozen body and the exact
    # unpaused single-active-schedule fixture shape the ADR's probe
    # created, and the reader's only client calls are the two frozen
    # read queries bound to the frozen flow name, with the frozen
    # fire instant enforced. The schedule-endpoint path appears
    # exactly once in the whole module, and the record carries
    # exactly the four safe fields.
    source = (PROJECT_ROOT / _ADAPTER_MODULE).read_text("utf-8")
    tree = ast.parse(source, filename=_ADAPTER_MODULE)
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "materialize_local_scheduled_run",
        "read_local_scheduled_run",
    ):
        parameters = functions[name].args
        assert [argument.arg for argument in parameters.args] == [], name
        assert parameters.vararg is None and parameters.kwarg is None, name
        assert parameters.kwonlyargs == [], name
        assert parameters.defaults == [] and parameters.kw_defaults == [], name

    def _client_calls(function_node):
        return [
            node
            for node in ast.walk(function_node)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "client"
        ]

    # Exactly one schedule-endpoint call site in the entire module.
    assert source.count('"/deployments/{id}/schedule"') == 1
    materialize = functions["materialize_local_scheduled_run"]
    materialize_calls = _client_calls(materialize)
    assert sorted(call.func.attr for call in materialize_calls) == [
        "create_deployment",
        "create_flow_from_name",
        "request",
    ]
    (schedule_call,) = [
        call for call in materialize_calls if call.func.attr == "request"
    ]
    assert [argument.value for argument in schedule_call.args] == [
        "POST",
        "/deployments/{id}/schedule",
    ]
    assert {keyword.arg for keyword in schedule_call.keywords} == {
        "path_params",
        "json",
    }
    body = next(
        keyword.value
        for keyword in schedule_call.keywords
        if keyword.arg == "json"
    )
    assert isinstance(body, ast.Dict)
    body_values = dict(zip([key.value for key in body.keys], body.values))
    assert sorted(body_values) == [
        "end_time",
        "max_runs",
        "min_runs",
        "min_time",
        "start_time",
    ]
    for key, expected_name in (
        ("start_time", "POC_SCHEDULED_RUN_WINDOW_START_UTC"),
        ("end_time", "POC_SCHEDULED_RUN_WINDOW_END_UTC"),
        ("min_time", "POC_SCHEDULED_RUN_MIN_TIME_SECONDS"),
        ("min_runs", "POC_SCHEDULED_RUN_MIN_RUNS"),
        ("max_runs", "POC_SCHEDULED_RUN_MAX_RUNS"),
    ):
        value = body_values[key]
        if key in ("start_time", "end_time"):
            assert isinstance(value, ast.Call), key
            assert isinstance(value.func, ast.Attribute), key
            assert value.func.attr == "isoformat", key
            assert isinstance(value.func.value, ast.Name), key
            assert value.func.value.id == expected_name, key
        else:
            assert isinstance(value, ast.Name), key
            assert value.id == expected_name, key

    # The exact unpaused fixture shape of the ADR's recorded probe:
    # one deployment created with paused explicitly false holding
    # exactly one active schedule.
    (deployment_call,) = [
        call
        for call in materialize_calls
        if call.func.attr == "create_deployment"
    ]
    deployment_keywords = {
        keyword.arg: keyword.value for keyword in deployment_call.keywords
    }
    assert isinstance(deployment_keywords["paused"], ast.Constant)
    assert deployment_keywords["paused"].value is False
    (schedule_create,) = [
        node
        for node in ast.walk(deployment_call)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "DeploymentScheduleCreate"
    ]
    schedule_create_keywords = {
        keyword.arg: keyword.value
        for keyword in schedule_create.keywords
    }
    assert isinstance(schedule_create_keywords["active"], ast.Constant)
    assert schedule_create_keywords["active"].value is True

    # The reader is read-only: its only client calls are the frozen
    # name-bound deployment read and run read, its flow-name selector
    # is the frozen constant exactly, and it enforces the frozen
    # fire instant.
    reader = functions["read_local_scheduled_run"]
    assert {call.func.attr for call in _client_calls(reader)} == {
        "read_deployment_by_name",
        "read_flow_runs",
    }
    like_values = [
        keyword.value.id
        for node in ast.walk(reader)
        if isinstance(node, ast.Call)
        for keyword in node.keywords
        if keyword.arg == "like_" and isinstance(keyword.value, ast.Name)
    ]
    assert like_values == ["POC_SCHEDULED_RUN_FLOW_NAME"]
    reader_names = {
        node.id for node in ast.walk(reader) if isinstance(node, ast.Name)
    }
    assert "POC_SCHEDULED_RUN_FIRE_UTC" in reader_names
    record_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "ScheduledRunRecord"
    )
    record_fields = {
        statement.target.id
        for statement in record_class.body
        if isinstance(statement, ast.AnnAssign)
        and isinstance(statement.target, ast.Name)
    }
    assert record_fields == {
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
    }


def test_scheduled_run_child_loads_adapter_without_trader_package() -> None:
    # Static, runs everywhere: the 05E2 children never import the
    # trader package (whose initializer parses the repo-root
    # .env.local at import time) and load the adapter from its exact
    # source file — the same credential-read boundary as the
    # 05B/05D/05E1 children, proven at runtime by the repository-open
    # allowlist below.
    tree = ast.parse(_SCHEDULED_RUN_CHILD_SOURCE, filename="<05e2-child>")
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")
    for name in imported:
        assert not (name == "trader" or name.startswith("trader.")), name
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "spec_from_file_location"
        for node in ast.walk(tree)
    ), "the child must load the adapter by exact source file"


_SCHEDULED_RUN_CHILD_RESULT_MARK = "V3-05E2-CHILD "

#: The one 05E2 child program for both roles (plain string, no
#: interpolation — the 05B pattern): every value crosses as argv.
#: The writer proves a cold store fails closed, then materializes
#: through the adapter (one flow row, one unpaused deployment with
#: one active cron schedule, exactly one schedule-endpoint call) and
#: reads back; the fresh reader — launched with hostile PREFECT_*
#: overrides in its environment and a hostile configured working
#: directory — only reads. Both children count the exact
#: schedule-endpoint calls their process made by wrapping the client
#: request method the pinned client actually resolves, repeat the
#: read to prove identity, and never import the trader package. No
#: flow or task exists anywhere in this program.
_SCHEDULED_RUN_CHILD_SOURCE = """
import importlib.util
import json
import os
import sys
import traceback

role, state_root, isolated_cwd, repo_root, secret = sys.argv[1:6]

socket_destinations = []
repo_opens = []


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            repo_prefix = os.path.normcase(repo_root)
            if normalized.startswith(repo_prefix + os.sep):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

# The 05A isolation protocol, owned by the child itself (the 05B
# pattern): scrub every inherited PREFECT_* override — including the
# hostile ones the parent injects into the reader's environment on
# purpose — pin exactly the five isolated-run values for the explicit
# state root, and enter the isolated empty working directory BEFORE
# the first Prefect import.
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.chdir(isolated_cwd)

payload = {"role": role}
workers = None
server_cls = None
schedule_endpoint_calls = []
try:
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker
    from prefect.server.api.server import SubprocessASGIServer
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
    )

    # Credential-read boundary (the 05B rule): the adapter is loaded
    # from its exact source file — never by importing the trader
    # package, whose initializer parses the repo-root .env.local at
    # import time. No flow is imported or defined here at all: this
    # program materializes and reads one synthetic scheduled run.
    adapter_source_path = os.path.join(
        repo_root, "trader", "runtime", "sidecar_prefect_poc.py"
    )
    adapter_spec = importlib.util.spec_from_file_location(
        "v3_05e2_child_sidecar_prefect_poc", adapter_source_path
    )
    adapter = importlib.util.module_from_spec(adapter_spec)
    adapter_spec.loader.exec_module(adapter)

    # Endpoint-call accounting: wrap the client request method the
    # pinned client actually resolves (the most-derived class of the
    # composed client's MRO that defines it), so the recorded count
    # is the real HTTP-surface count — the writer must call the
    # schedule endpoint exactly once, the reader never.
    from prefect.client.orchestration import PrefectClient

    request_owner = next(
        cls for cls in PrefectClient.__mro__ if "request" in vars(cls)
    )
    real_request = request_owner.request

    async def _counting_request(self, method, path, *args, **kwargs):
        if method == "POST" and path == "/deployments/{id}/schedule":
            schedule_endpoint_calls.append(kwargs.get("json"))
        return await real_request(self, method, path, *args, **kwargs)

    request_owner.request = _counting_request

    workers = (APILogWorker, EventsWorker)
    server_cls = SubprocessASGIServer
    payload["database_url"] = str(
        PREFECT_API_DATABASE_CONNECTION_URL.value()
    )
    payload["api_url"] = str(PREFECT_API_URL.value())

    def _record_dict(record):
        return {
            "flow_run_id": record.flow_run_id,
            "deployment_id": record.deployment_id,
            "state_type": record.state_type,
            "scheduled_time_utc": record.scheduled_time_utc.isoformat(),
        }

    def _error_class(thunk):
        try:
            thunk()
        except BaseException as error:
            return type(error).__name__
        return "ACCEPTED"

    if role == "writer":
        payload["cold_read"] = _error_class(
            adapter.read_local_scheduled_run
        )
        record = adapter.materialize_local_scheduled_run()
        payload["record"] = _record_dict(record)
    else:
        record = adapter.read_local_scheduled_run()
        payload["record"] = _record_dict(record)
    payload["second_read_identical"] = (
        _record_dict(adapter.read_local_scheduled_run())
        == payload["record"]
    )
    payload["schedule_endpoint_calls"] = schedule_endpoint_calls
    payload["exit_code"] = 0
except BaseException:
    payload["exit_code"] = 1
    payload["error"] = traceback.format_exc()

# The frozen 05A teardown order, owned by the child (the 05B pattern):
# drain the background workers while the ephemeral service still
# serves them, then stop and reap that service before this process
# exits.
if workers is not None and server_cls is not None:
    try:
        for worker in workers:
            worker.drain_all(timeout=10)
        server = server_cls()
        payload["server_address"] = server.address
        server.stop()
        payload["server_reaped"] = (
            server.server_process is None and server.running is False
        )
    except BaseException:
        payload["server_reaped"] = False
        payload.setdefault("error", traceback.format_exc())
        payload["exit_code"] = 1

payload["cwd_isolated"] = (
    os.path.normcase(os.getcwd()) == os.path.normcase(isolated_cwd)
)
payload["socket_destinations"] = sorted(set(socket_destinations))
payload["repo_opens"] = sorted(set(repo_opens))
text = json.dumps(payload, default=str)
if secret in text:
    print("V3-05E2-CHILD-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-05E2-CHILD " + role + " " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""


def _spawn_scheduled_run_child(
    *,
    role: str,
    state_root: Path,
    isolated_cwd: Path,
    spawn_cwd: Path,
    hostile: bool,
    hostile_home: Path | None,
) -> tuple:
    """Run one 05E2 child under the isolation protocol and parse it."""

    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PREFECT_")
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if hostile:
        assert hostile_home is not None
        environment["PREFECT_API_URL"] = _HOSTILE_DOTENV_API_URL
        environment["PREFECT_API_DATABASE_CONNECTION_URL"] = (
            _HOSTILE_DOTENV_DATABASE_URL
        )
        environment["PREFECT_HOME"] = str(hostile_home)
        environment["PREFECT_SERVER_API_HOST"] = "0.0.0.0"
        environment["PREFECT_SERVER_API_PORT"] = "9123"
        environment["PREFECT_PROFILES_PATH"] = str(
            hostile_home / "profiles.toml"
        )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _SCHEDULED_RUN_CHILD_SOURCE,
            role,
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            FIXTURE_SECRET,
        ],
        cwd=spawn_cwd,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    marker = _SCHEDULED_RUN_CHILD_RESULT_MARK + role + " "
    payload = None
    for line in result.stdout.splitlines():
        if line.startswith(marker):
            payload = json.loads(line[len(marker):])
    return result, payload


@requires_prefect_poc
def test_scheduled_run_materialization_survives_process_exit_and_reads_back(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The frozen 05E2 matrix, one two-process scenario: the writer
    # child creates ONLY the frozen synthetic fixture (one flow row
    # from the name, one unpaused deployment, one active cron
    # schedule), calls the exact schedule endpoint exactly once with
    # the frozen window and bounds, and reads back exactly one
    # SCHEDULED run at the frozen fire instant through only the four
    # safe fields; the fresh hostile reader child re-reads the
    # identical record with zero endpoint calls, and the store
    # counts prove one flow row, one deployment, one schedule,
    # exactly one flow-run row, zero task-run rows, and no reader
    # mutation of any table.
    from dataclasses import fields as dataclass_fields

    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    semantic_before = (_digest(occurrence), _digest(projection))

    state_root = tmp_path / "scheduled-run-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()

    writer_start = tmp_path / "writer-start"
    writer_start.mkdir()
    hostile_dir = tmp_path / "hostile-reader-cwd"
    hostile_dir.mkdir()
    (hostile_dir / ".env").write_text(
        "PREFECT_API_URL="
        + _HOSTILE_DOTENV_API_URL
        + "\nPREFECT_API_DATABASE_CONNECTION_URL="
        + _HOSTILE_DOTENV_DATABASE_URL
        + "\n",
        encoding="utf-8",
    )
    hostile_home = hostile_dir / "hostile-home"

    frozen_body = {
        "start_time": (
            POC.adapter.POC_SCHEDULED_RUN_WINDOW_START_UTC.isoformat()
        ),
        "end_time": POC.adapter.POC_SCHEDULED_RUN_WINDOW_END_UTC.isoformat(),
        "min_time": POC.adapter.POC_SCHEDULED_RUN_MIN_TIME_SECONDS,
        "min_runs": POC.adapter.POC_SCHEDULED_RUN_MIN_RUNS,
        "max_runs": POC.adapter.POC_SCHEDULED_RUN_MAX_RUNS,
    }
    safe_fields = {
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
    }

    try:
        writer, writer_payload = _spawn_scheduled_run_child(
            role="writer",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=writer_start,
            hostile=False,
            hostile_home=None,
        )
        counts_after_writer = _read_only_schedule_store_counts(state_root)
        reader, reader_payload = _spawn_scheduled_run_child(
            role="reader",
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            spawn_cwd=hostile_dir,
            hostile=True,
            hostile_home=hostile_home,
        )
        counts_after_reader = _read_only_schedule_store_counts(state_root)
    finally:
        _remove_two_process_state_root(state_root)

    assert writer.returncode == 0, writer.stdout + writer.stderr
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert writer_payload is not None and reader_payload is not None

    # Store-level fixture-shape and nonmutation proof: the writer
    # created exactly the synthetic fixture — one flow row, one
    # deployment, one schedule, exactly one flow-run row (the single
    # scheduled run), zero task-run rows (nothing executed) — and the
    # reader changed no table at all.
    assert counts_after_reader == counts_after_writer
    assert counts_after_writer == {
        "flow": 1,
        "flow_run": 1,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }

    # Store separation, hermeticity, and reaping for BOTH children
    # (the 05B assertions): no API target configured, the
    # settings-resolved sqlite store inside the explicit root, every
    # socket destination loopback, the ephemeral service reaped, the
    # isolated cwd held, no repository file outside the adapter trio
    # (plus stale bytecode beside it) opened, and no secret rendered.
    for payload, process in (
        (writer_payload, writer),
        (reader_payload, reader),
    ):
        assert payload["api_url"] == "None", payload
        database_url = payload["database_url"]
        assert database_url.startswith("sqlite+aiosqlite:///"), database_url
        assert str(state_root) in database_url, database_url
        address = urlsplit(payload["server_address"])
        assert address.hostname == "127.0.0.1", payload["server_address"]
        assert address.port is not None and address.port > 0
        for host in payload["socket_destinations"]:
            assert (
                host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
            ), host
        assert payload["server_reaped"] is True, payload
        assert payload["cwd_isolated"] is True, payload
        extra = {
            path
            for path in payload["repo_opens"]
            if not _allowed_child_repo_open(path)
        }
        assert extra == set(), extra
        env_local_opens = [
            path
            for path in payload["repo_opens"]
            if os.path.basename(path) == ".env.local"
        ]
        assert env_local_opens == [], env_local_opens
        surfaces = process.stdout + process.stderr + json.dumps(payload)
        assert FIXTURE_SECRET not in surfaces

    # The writer: a cold store fails closed before any fixture exists
    # (the named deployment is simply absent — no fabricated record),
    # the exact schedule endpoint was called exactly once with the
    # frozen body, and the read-back observation is exactly the four
    # safe fields with the frozen state type at the frozen fire
    # instant — the ADR's exact measured timestamp, never a
    # wall-clock default.
    assert writer_payload["cold_read"] == "ObjectNotFound", writer_payload
    assert writer_payload["schedule_endpoint_calls"] == [frozen_body]
    writer_record = writer_payload["record"]
    assert set(writer_record) == safe_fields
    assert writer_record["flow_run_id"]
    assert writer_record["deployment_id"]
    assert writer_record["state_type"] == "SCHEDULED"
    assert writer_record["scheduled_time_utc"] == (
        POC.adapter.POC_SCHEDULED_RUN_FIRE_UTC.isoformat()
    )
    assert writer_payload["second_read_identical"] is True

    # The fresh hostile reader: the identical four-field record —
    # same run id, same deployment id, same state type, same frozen
    # instant — an identical second read, and zero schedule-endpoint
    # calls of its own.
    reader_record = reader_payload["record"]
    assert set(reader_record) == safe_fields
    assert reader_record == writer_record
    assert reader_payload["second_read_identical"] is True
    assert reader_payload["schedule_endpoint_calls"] == []

    # The record type itself carries exactly the four safe fields —
    # no parameters, results, logs, idempotency key, or tags can
    # appear on the observation surface silently.
    field_names = [
        field.name
        for field in dataclass_fields(POC.adapter.ScheduledRunRecord)
    ]
    assert field_names == [
        "flow_run_id",
        "deployment_id",
        "state_type",
        "scheduled_time_utc",
    ]

    # Cross-layer invariance: the fixture DomainJob and checkpoint
    # prefix are byte/value-equal, the whole fixture occurrence and
    # its continuation projection are digest-equal, and no
    # operational text claims semantics.
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert semantic_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    assert "GREEN" not in json.dumps(writer_payload) + json.dumps(
        reader_payload
    )


# ---------------------------------------------------------------------------
# V3-05F stage 2 — bounded Prefect scheduled sidecar execution, the
# complete success scenario. ADR: docs/architecture/
# 2026-11-01-v3-05f-prefect-scheduled-sidecar-execution-poc-adr.md
# (fixture-only operational characterization: no production behavior
# change, no production caller, no change to
# trader/runtime/sidecar_prefect_poc.py).
#
# Frozen scenario literals only — nothing below is derived from a call,
# name lookup, attribute, or the wall clock.
_V3_05F_FLOW_NAME = "daily-review-sidecar"
_V3_05F_TASK_NAME = "daily-review-sidecar"
_V3_05F_DEPLOYMENT_NAME = "bounded-scheduled-execution-poc-05f"
_V3_05F_PORT_SUCCESS_RESULT = "v3-05f-fixed-synthetic-port-result"
_V3_05F_TERMINAL_STATE_TYPE = "COMPLETED"
_V3_05F_MAX_SCHEDULER_EXECUTIONS = 1
_V3_05F_MAX_RUNNER_POLL_CYCLES = 1
_V3_05F_MAX_FLOW_RUN_PROCESSES = 1
_V3_05F_MAX_PORT_CALLS = 1

#: The one test-only importable entrypoint the 05F flow-run process
#: loads (it imports only Prefect, never the trader package).
_V3_05F_FIXTURE_RELATIVE_PATH = (
    "tests/fixtures/v3_05f_daily_review_sidecar_fixture.py"
)
_V3_05F_FLOW_ENTRYPOINT_ATTR = "daily_review_sidecar_flow_success"
_V3_05F_FLOW_FAILURE_ENTRYPOINT_ATTR = (
    "daily_review_sidecar_flow_failure"
)
_V3_05F_DEPLOYMENT_SCHEDULE_SLUG = "v3-05f-sidecar-poc"
_V3_05F_CRON = "* * * * *"
_V3_05F_TIMEZONE = "UTC"
_V3_05F_DAY_OR = True
#: The pinned 3.8.8 ``Runner`` constructor expresses concurrency one
#: as the ``limit`` kwarg — its exact signature at that tag is
#: ``(name=None, query_seconds=None, prefetch_seconds=10,
#: heartbeat_seconds=None, limit=..., pause_on_shutdown=True,
#: webserver=False)`` — and the executor child inlines these literals
#: verbatim.
_V3_05F_RUNNER_NAME = "v3-05f-bounded-runner"
_V3_05F_WORK_QUEUE_NAME = "v3-05f-bounded-runner-queue"
_V3_05F_RUNNER_CONCURRENCY_LIMIT = 1
_V3_05F_RUNNER_PREFETCH_SECONDS = 300
_V3_05F_RUNNER_START_TIMEOUT_SECONDS = 240
#: The finite monotonic bound for starting the single test-owned
#: ephemeral API server (ADR review appendix item 12): the executor
#: binds a probe socket to ``127.0.0.1:0``, reads the OS-assigned
#: port, closes the probe, and starts one ``SubprocessASGIServer`` on
#: exactly that port before the runner boundary — the same patient
#: 90 s budget the module's health-poll patch already gives the
#: pinned ephemeral boot, so a slow self-hosted runner cannot flake
#: the start. The executor child inlines this literal verbatim.
_V3_05F_API_SERVER_START_TIMEOUT_SECONDS = 90.0
_V3_05F_OBSERVATION_DEADLINE_SECONDS = 60
_V3_05F_RUN_AT_MOST_CANCEL_SECONDS = 10
_V3_05F_SUCCESSOR_WINDOW_SECONDS = 2
_V3_05F_SCHEDULED_TIME_WINDOW_SECONDS = 120
_V3_05F_EXECUTOR_DEADLINE_SECONDS = 480
_V3_05F_READER_DEADLINE_SECONDS = 30
_V3_05F_OWNED_GROUP_DRAIN_SECONDS = 10.0
#: The finite monotonic bound for reaping the DIRECT child through its
#: retained handle on the timeout path — a plain bounded ``wait``,
#: never a ``communicate`` wait, so a surviving pipe holder can never
#: make an unreaped child read as reaped.
_V3_05F_TIMEOUT_REAP_SECONDS = 10
#: The finite monotonic bound for the bounded output drain after the
#: timeout kill. The drain exists ONLY for the fixed secret-marker
#: check below; the output itself is never surfaced, and a drain that
#: times out or fails proves the stdout/stderr pipe EOF unproven —
#: a surviving holder may be an unrecorded non-Python descendant —
#: so it fails the cleanup proof closed (root preserved, one fixed
#: diagnostic, no discovery or signal of the unknown holder).
_V3_05F_TIMEOUT_DRAIN_SECONDS = 10
_V3_05F_DB_FILE_NAME = "prefect.db"
_V3_05F_TERMINAL_FAILURE_STATE_TYPE = "FAILED"

#: The R2 inherited-enforcement surface: one test-owned guard
#: directory inside each scenario's temporary state root. The guard
#: module below is written there as ``sitecustomize.py`` and the
#: executor child is launched with PYTHONPATH pinned to exactly that
#: directory, so every Python process of the owned tree — the
#: executor, the ephemeral uvicorn API server, and the single
#: flow-run engine process — imports it at interpreter startup. An
#: executor-interpreter monkeypatch or audit hook cannot reach those
#: separate interpreters; this inherited guard can and does.
_V3_05F_GUARD_DIR_NAME = "descendant-guard"
_V3_05F_GUARD_MODULE_FILE_NAME = "sitecustomize.py"
_V3_05F_GUARD_EVIDENCE_FILE_NAME = "guard-events.jsonl"

#: The fixed exit code every guarded process uses to fail closed when
#: a guard event cannot be recorded (see the guard module source
#: above): the scenario rejects it explicitly below so an
#: unrecordable ``start`` or denial event can never be mistaken for a
#: normal executor exit — and in a flow-run engine process the exit
#: produces a CRASHED run, never the controlled-failure row's
#: expected terminal FAILED.
_V3_05F_GUARD_EVIDENCE_EXIT_CODE = 86

#: The inherited guard module, written verbatim under the scenario's
#: temporary guard directory (test-owned temp state only). It reads
#: no environment variable, no repository file, and no credential:
#: its only inputs are its own ``__file__`` (locating the sibling
#: evidence file), ``/proc/self`` (pid, ppid, an argv prefix truncated
#: to 160 bytes so a caller argument — including this scenario's
#: secret marker, which travels in the executor's argv — can never
#: reach the evidence, and the process's Linux ``/proc`` start-time
#: ticks, recorded in every ``start`` record as the reuse-proof
#: identity the parent's cleanup paths verify against ``/proc`` and
#: through a pidfd before any signal), and the four socket methods it
#: wraps. Non-loopback connect/connect_ex/bind/listen are denied
#: BEFORE the OS call; listeners are denied at call time too — only
#: the API-server role (the one ``python -m uvicorn ...`` subprocess)
#: may listen, non-API-role callers may bind only an OS-assigned
#: port-0 probe, and the single tree-wide listen grant (one
#: ``listen`` record, flock-serialized check-and-append written
#: BEFORE the OS listen call) refuses a second listener in any
#: process of the tree. The ONE documented non-API listener shape
#: (ADR review appendix item 11) is the pinned Prefect Runner
#: control channel: ``Runner.__aenter__`` unconditionally enters its
#: ``ControlChannel``, whose own ``__aenter__`` calls
#: ``asyncio.start_server(host="127.0.0.1", port=0)`` inside the
#: executor — a second loopback TCP listener outside the frozen
#: one-API-listener boundary. The guard refuses that attempt BEFORE
#: the OS call too, never consults the grant, and creates no
#: listener; but it records one fixed ``expected_listener_refusal``
#: event (pid and loopback host ONLY — no port, argv, or message) and
#: raises ``OSError``, not the guard's generic ``RuntimeError``,
#: because the pinned ``ControlChannel.__aenter__`` catches
#: ``OSError``, leaves its server/port unset, and returns in its
#: documented kill-only-cancellation fallback while the Runner's
#: flow-run submit path catches the resulting ``register()``
#: ``RuntimeError`` and skips control registration — a fallback this
#: no-cancellation/no-recovery/no-retry POC takes deliberately
#: instead of permitting a second listener. The refusal is pinned to
#: the exact shape: a non-API ``listen`` is treated as that one
#: expected refusal only when the socket is still the very socket its
#: own non-API port-0 ``bind`` created (tracked by retaining the
#: socket object itself plus the exact bound name and requiring
#: object identity plus the tuple match at listen time — a recycled
#: id cannot borrow the refusal even onto a socket the OS later
#: reassigns the same ephemeral port, because the retained object is
#: a different socket; those retained references live only until
#: this short-lived guard's process exits), and every other non-API
#: listener shape stays a plain
#: ``network_violation``. Evidence recording is itself fail closed: a
#: record that cannot be written — including a lost ``start`` or a
#: lost ``network_violation`` — fails the whole guarded process
#: immediately with the fixed exit code 86 and prints nothing, so an
#: unrecordable denial can never masquerade as the controlled-failure
#: row's expected terminal FAILED. If the wrappers cannot be
#: installed, the four methods are replaced by always-denying stubs
#: (fail closed) and a ``guard_error`` record is written.
_V3_05F_DESCENDANT_GUARD_SOURCE = '''
# V3-05F inherited descendant network guard (test-owned).
import json
import os
import socket
import sys

if sys.platform == "linux":

    _GUARD_EVIDENCE_PATH = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "guard-events.jsonl",
    )

    # Fail-closed evidence: a guarded process that cannot record a
    # guard event exits immediately with this fixed code and prints
    # nothing (no host, message, traceback, or log). The parent
    # rejects the code explicitly, and the abnormal exit of ANY
    # guarded descendant cascades into a failed scenario — a
    # flow-run engine process dying here is CRASHED, never the
    # controlled-failure row's expected terminal FAILED.
    _GUARD_EVIDENCE_FAILURE_EXIT_CODE = 86

    _guard_evidence_failed = False

    def _guard_write_line(line):
        # One complete JSONL line appended under an exclusive flock;
        # json.dumps is ensure_ascii so the encode cannot fail, and a
        # short write is completed (a failed or partial append is an
        # evidence failure and fails closed through the callers).
        descriptor = os.open(
            _GUARD_EVIDENCE_PATH,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        try:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX)
            data = memoryview(line.encode("ascii"))
            while data:
                written = os.write(descriptor, data)
                if not written:
                    raise OSError("incomplete evidence write")
                data = data[written:]
        finally:
            os.close(descriptor)

    def _guard_fail_closed():
        # Evidence that cannot be recorded must never let the guarded
        # process continue: set the flag (every later record attempt
        # in this process exits too), make one best-effort
        # ``guard_error`` record, and exit NOW with the fixed code.
        # os._exit never unwinds and never prints — the guaranteed
        # process-level failure in the executor, the API server, and
        # the flow-run engine alike, since the guard is inherited by
        # every Python process of the tree.
        global _guard_evidence_failed
        _guard_evidence_failed = True
        try:
            _guard_write_line(
                json.dumps(
                    {
                        "event": "guard_error",
                        "error": "evidence_write_failed",
                        "pid": os.getpid(),
                        "ppid": os.getppid(),
                    }
                )
                + "\\n"
            )
        except BaseException:
            pass  # best effort only; the exit below is the guarantee
        os._exit(_GUARD_EVIDENCE_FAILURE_EXIT_CODE)

    def _guard_record(event, **fields):
        # Fail closed: after any evidence failure this process may
        # neither record nor continue. A lost ``start`` record or a
        # lost ``network_violation`` record could otherwise turn a
        # real denial into an unobserved pass — or, in the
        # controlled-failure row, into its expected terminal FAILED —
        # which must never be possible.
        if _guard_evidence_failed:
            os._exit(_GUARD_EVIDENCE_FAILURE_EXIT_CODE)
        record = {
            "event": event,
            "pid": os.getpid(),
            "ppid": os.getppid(),
        }
        record.update(fields)
        try:
            _guard_write_line(json.dumps(record, default=str) + "\\n")
        except BaseException:
            _guard_fail_closed()

    def _guard_is_loopback(host):
        return host is not None and (
            host == "127.0.0.1"
            or host == "::1"
            or host == "localhost"
            or host == "::ffff:127.0.0.1"
            or host.startswith("127.")
        )

    def _guard_host_of(address):
        if isinstance(address, tuple):
            return str(address[0]) if address else None
        return str(address)

    def _guard_argv():
        try:
            with open("/proc/self/cmdline", "rb") as handle:
                parts = handle.read().split(b"\\0")
        except OSError:
            return "<unreadable>"
        return " ".join(
            part.decode("utf-8", "replace")
            for part in parts
            if part
        )[:160]

    def _guard_start_time_ticks():
        # The Linux /proc start-time ticks of THIS exact process
        # (field 22 of /proc/self/stat, read once at interpreter
        # startup, while this pid provably belongs to this process).
        # With the pid these ticks are the reuse-proof identity the
        # parent's cleanup paths compare against /proc/<pid>/stat and
        # through a pidfd before any signal: an unrelated process
        # that reuses this pid cannot reproduce them, while it could
        # trivially reproduce an argv prefix. An integer, or None
        # when /proc is unreadable (the parent then treats the
        # identity as unverifiable and never signals it — fail
        # closed).
        try:
            with open("/proc/self/stat", "rb") as handle:
                fields = (
                    handle.read()
                    .decode("utf-8", "replace")
                    .rpartition(")")[2]
                    .split()
                )
            return int(fields[19])
        except (OSError, ValueError, IndexError):
            return None

    def _guard_bound_name(sock):
        try:
            name = sock.getsockname()
        except OSError:
            return None, None
        if isinstance(name, tuple) and len(name) == 2:
            return str(name[0]), name[1]
        return str(name), None

    def _guard_is_api_server_role():
        # The one intended listener of this scenario is the test-owned
        # ephemeral Prefect API: the ``python -m uvicorn ...``
        # subprocess the executor's SubprocessASGIServer starts. Role
        # evidence is the same 160-byte argv prefix every start record
        # carries; the executor's ``-c`` program and the
        # ``prefect.engine`` flow-run process never match it. Exact
        # intended identity — the reported API pid and port — remains
        # the post-run evidence assertions; the call-time policy is
        # role plus the single grant below.
        return "uvicorn" in (_guard_argv() or "")

    def _guard_deny(kind, host, reason):
        # The violation record is written FIRST — failing closed if
        # it cannot be, so a denial can never be silently lost — and
        # only then is the fixed, non-sensitive denial raised, always
        # before the OS socket call.
        _guard_record(
            "network_violation",
            kind=kind,
            host=str(host),
            reason=reason,
        )
        raise RuntimeError(
            "V3-05F descendant guard denied a disallowed " + kind
        )

    def _guard_grant_single_listener(host, port):
        # The durable single-listener grant, checked and appended as
        # one transaction under the evidence file's exclusive flock:
        # if any ``listen`` record already exists anywhere in the
        # tree this returns False (a second listener, refused before
        # the OS call in the caller), otherwise the granted listen
        # record is appended BEFORE the OS listen call, so the grant
        # survives even a process dying mid-listen. That one granted
        # record is exactly the listen evidence the parent's exact
        # pid/port assertions read after the run.
        import fcntl

        descriptor = os.open(
            _GUARD_EVIDENCE_PATH,
            os.O_RDWR | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            limit = 1 << 20
            existing = os.pread(descriptor, limit + 1, 0)
            if len(existing) > limit:
                return False  # history too large to verify: fail shut
            for raw in existing.decode("utf-8", "replace").splitlines():
                line = raw.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("event") == "listen":
                    return False
            record = {
                "event": "listen",
                "pid": os.getpid(),
                "ppid": os.getppid(),
                "host": str(host),
                "port": port,
            }
            data = memoryview(
                (json.dumps(record, default=str) + "\\n").encode(
                    "ascii"
                )
            )
            while data:
                written = os.write(descriptor, data)
                if not written:
                    raise OSError("incomplete evidence write")
                data = data[written:]
            return True
        finally:
            os.close(descriptor)

    # The pinned Prefect 3.8.8 Runner control channel (ADR review
    # appendix item 11): Runner.__aenter__ unconditionally enters its
    # ControlChannel, whose __aenter__ calls asyncio.start_server(
    # host="127.0.0.1", port=0) INSIDE the executor process. The one
    # expected non-API listener shape is therefore a listen on the
    # exact socket that socket's own non-API port-0 bind created, so
    # each probe socket is remembered here as the socket OBJECT
    # itself plus the EXACT bound name read after the bind, and the
    # listen-time policy below requires object identity against that
    # retained reference plus the tuple match — an id recycled onto
    # another socket object can never borrow the expected refusal,
    # even when the OS later reassigns that socket the same ephemeral
    # port, because the retained object is a different socket.
    # Retaining the objects keeps each probe socket alive until this
    # guarded process exits, acceptable for this short-lived guard.
    # Only that one shape ever receives the fixed
    # expected_listener_refusal + OSError path below; every other
    # non-API listener stays a plain network_violation.
    _guard_port0_probe_sockets = {}

    try:
        _real_connect = socket.socket.connect
        _real_connect_ex = socket.socket.connect_ex
        _real_bind = socket.socket.bind
        _real_listen = socket.socket.listen

        def _guard_connect(sock, address):
            host = _guard_host_of(address)
            if not _guard_is_loopback(host):
                _guard_deny("connect", host, "non_loopback")
            return _real_connect(sock, address)

        def _guard_connect_ex(sock, address):
            host = _guard_host_of(address)
            if not _guard_is_loopback(host):
                _guard_deny("connect_ex", host, "non_loopback")
            return _real_connect_ex(sock, address)

        def _guard_bind(sock, address):
            host = _guard_host_of(address)
            if not _guard_is_loopback(host):
                _guard_deny("bind", host, "non_loopback")
            requested_port = (
                address[1]
                if isinstance(address, tuple) and len(address) >= 2
                else None
            )
            if (
                requested_port not in (None, 0)
                and not _guard_is_api_server_role()
            ):
                # Only the one test-owned API server may bind a fixed
                # port in this tree; every other caller may take only
                # an OS-assigned port-0 probe. This denial is
                # deliberately kept for the executor's own pinned
                # ``find_available_port`` probes (random fixed loopback
                # ports in 8000–8999 bound inside the caller): that
                # method is what an unset-``PREFECT_API_URL``
                # ``get_client()`` reaches for, and permitting it would
                # let a second API process be constructed from the
                # executor instead of connecting to the one test-owned
                # server (ADR review appendix item 12) — so the
                # executor's only port-0 binds are the test-owned
                # OS-assigned-port probe and the pinned Runner control
                # channel's attempt, and no probe may ever become a
                # listener except through the one refused
                # control-channel shape below.
                _guard_deny(
                    "bind", host, "fixed_port_non_api_role"
                )
            result = _real_bind(sock, address)
            bound_host, bound_port = _guard_bound_name(sock)
            if (
                requested_port in (None, 0)
                and not _guard_is_api_server_role()
            ):
                # A non-API port-0 probe: the test-owned
                # OS-assigned-port probe the executor performs before
                # starting the one API server (ADR review appendix
                # item 12), and the pinned Runner control channel's
                # documented bind-port-0 loopback listener attempt
                # (ADR review appendix item 11). Remember the socket
                # object itself plus the exact bound name for the
                # listen-time identity policy — the probe may bind,
                # but no probe may ever become an actual listener;
                # only the one control-channel shape (the very same
                # retained socket object with the same bound name) is
                # answered with the fixed expected refusal below.
                _guard_port0_probe_sockets[id(sock)] = (
                    sock,
                    bound_host,
                    bound_port,
                )
            _guard_record(
                "bind",
                requested=str(host),
                host=bound_host,
                port=bound_port,
            )
            return result

        def _guard_listen(sock, *args, **kwargs):
            # Call-time listener policy: only the API-server role,
            # only loopback, and only the single tree-wide grant may
            # listen. A second listener or any non-API listener is
            # refused BEFORE the OS call; the granted listen record
            # (written before the OS call) is the grant.
            bound_host, bound_port = _guard_bound_name(sock)
            if not _guard_is_loopback(bound_host):
                _guard_deny("listen", bound_host, "non_loopback")
            if not _guard_is_api_server_role():
                probe = _guard_port0_probe_sockets.get(id(sock))
                if (
                    probe is not None
                    and probe[0] is sock
                    and probe[1:] == (bound_host, bound_port)
                ):
                    # The pinned Prefect Runner control channel's
                    # documented bind-port-0 loopback listener attempt
                    # — pinned by object identity against the retained
                    # probe socket plus the exact bound name (ADR
                    # review appendix item 11): still refused
                    # BEFORE the OS call, with no listener ever
                    # created — but recorded as one fixed
                    # expected_listener_refusal event (pid and
                    # loopback host ONLY: no port, argv, or message)
                    # and answered with OSError, never the guard's
                    # generic RuntimeError. The pinned
                    # ControlChannel.__aenter__ catches exactly
                    # OSError from this listener setup, leaves its
                    # server/port unset, and returns in its documented
                    # kill-only-cancellation fallback; the Runner's
                    # flow-run submit path then catches the resulting
                    # register() RuntimeError and skips control
                    # registration. This POC never cancels, recovers,
                    # or retries, so that fallback disables only the
                    # unused control listener while the normal
                    # start(run_once=True) scheduled-run consumer is
                    # retained. The single-listener grant is never
                    # consulted or consumed here, and any second
                    # refusal of any shape fails the scenario
                    # parent-side.
                    _guard_record(
                        "expected_listener_refusal",
                        host=str(bound_host),
                    )
                    raise OSError(
                        "V3-05F descendant guard refused the non-API "
                        "control-channel port-0 listener"
                    )
                _guard_deny("listen", bound_host, "non_api_role")
            try:
                granted = _guard_grant_single_listener(
                    bound_host, bound_port
                )
            except BaseException:
                # The single-listener invariant could not be verified
                # or recorded: fail the process closed instead of
                # letting it listen.
                _guard_fail_closed()
                raise RuntimeError(
                    "V3-05F descendant guard could not verify the "
                    "single-listener grant"
                )
            if not granted:
                _guard_deny(
                    "listen", bound_host, "second_listener"
                )
            return _real_listen(sock, *args, **kwargs)

        socket.socket.connect = _guard_connect
        socket.socket.connect_ex = _guard_connect_ex
        socket.socket.bind = _guard_bind
        socket.socket.listen = _guard_listen
        _guard_record(
            "start",
            argv=_guard_argv(),
            start_time_ticks=_guard_start_time_ticks(),
        )
    except BaseException as error:
        _guard_record("guard_error", error=type(error).__name__)

        def _guard_denied(*args, **kwargs):
            raise RuntimeError(
                "V3-05F descendant guard is unavailable; failing closed"
            )

        socket.socket.connect = _guard_denied
        socket.socket.connect_ex = _guard_denied
        socket.socket.bind = _guard_denied
        socket.socket.listen = _guard_denied
'''

_V3_05F_CHILD_RESULT_MARK = "V3-05F-CHILD "

#: The fixed allowlisted payload ``stage`` labels the executor child
#: may carry (mirrored verbatim inside the child program): one label
#: per major boundary, advanced only by the child's own fixed code and
#: retained verbatim on every caught-exception path, so a failed
#: child's payload identifies the boundary that raised with a fixed
#: allowlisted token — never a message, traceback, log, argv, raw
#: output, or data-derived text. The API-server boundary carries its
#: own fixed label — ``api-server-start`` (ADR review appendix item
#: 12): the test-owned ``127.0.0.1:0`` port probe, the one
#: ``SubprocessASGIServer(port=<probe port>)`` start, and the scoped
#: API URL observations all localize there — and the runner boundary
#: carries seven coarse individual labels — construction,
#: existing-deployment registration, start, the start cycle's three
#: actual boundaries (context entry, the scheduled poller's run_once,
#: context exit), and the run-once completion marker — with context
#: entry itself split one
#: level finer: it opens on the fixed ``runner-context-entry`` label,
#: each successful pinned ``Runner.__aenter__`` setup assignment
#: before the first actual context entry — the event loop, the client
#: (any ``get_client()`` construction included), the cancelling
#: observer, then the process manager — carries its own further fixed
#: milestone label, and each actual
#: ``self._exit_stack.enter_async_context(...)`` call carries one of
#: seven further fixed labels mapped by known call-order position only,
#: so any next failure at that boundary localizes to exactly one of
#: its calls — after the last completed setup milestone or named
#: context entry. The one additive V3-05G restart label
#: ``materialization-complete`` is the last boundary a fully
#: successful restart phase-A (``materialize``) executor enters: it
#: ends right after the scheduled-row observation, before the
#: API-server boundary a one-shot or restart phase-B run continues
#: into.
_V3_05F_PAYLOAD_STAGE_LABELS = (
    "imports-settings",
    "db-fixture-setup",
    "docket-scheduler",
    "scheduled-row-observation",
    "materialization-complete",
    "api-server-start",
    "runner-construction",
    "runner-deployment-registration",
    "runner-start",
    "runner-context-entry",
    "runner-context-entry-setup-loop",
    "runner-context-entry-setup-client",
    "runner-context-entry-setup-cancelling-observer",
    "runner-context-entry-setup-process-manager",
    "runner-context-entry-1",
    "runner-context-entry-2",
    "runner-context-entry-3",
    "runner-context-entry-4",
    "runner-context-entry-5",
    "runner-context-entry-6",
    "runner-context-entry-7",
    "runner-poller-run-once",
    "runner-context-exit",
    "runner-run-once-complete",
    "terminal-observation",
    "server-teardown",
)

#: The one stage a fully successful executor run must end on (the last
#: boundary it enters), for the success-path honesty assertion.
_V3_05F_FINAL_PAYLOAD_STAGE = "server-teardown"

#: The one 05F executor child program (plain string, no interpolation
#: — the 05B pattern), shared by the scenario rows through its mode
#: argument (the 05F success/failure rows plus the two additive 05G
#: ``retry``/``timeout`` rows, which only re-route the deployment
#: entrypoint): it
#: owns the scrubbed/pinned environment (ambient
#: credential-bearing names removed by NAME, never recorded by value)
#: and the isolated empty cwd before the first Prefect import, creates
#: ONLY the synthetic fixture rows through direct ORM (the permitted E3
#: path), runs the exact one-shot E3 Docket/Worker ``run_at_most``
#: scheduler contract once, starts the single test-owned ephemeral API
#: from one OS-assigned loopback port and scopes ``PREFECT_API_URL``
#: to that exact server for the runner cycle alone (ADR review
#: appendix item 12: with the API URL unset the pinned
#: ``Runner.__aenter__``'s ``get_client()`` would construct a
#: ``SubprocessASGIServer(port=find_available_port())`` whose
#: fixed-port 8000–8999 executor probes the guard correctly denies),
#: consumes the single scheduled run through
#: one bounded ``Runner.start(run_once=True)`` cycle, censuses the
#: exact owned process group while that cycle runs, and tears down
#: exactly its owned handles in the frozen order (engine, background
#: workers, owned ephemeral loopback API). Cross-process network
#: enforcement is NOT a monkeypatch of this one interpreter: the
#: parent launches this child with PYTHONPATH pinned to the
#: scenario's temporary guard directory, so this process AND every
#: Python process Prefect starts from it (the ephemeral uvicorn API
#: server and the single flow-run ``python -m prefect.engine``
#: process, the only thing that imports the tests/fixtures
#: entrypoint and calls the fixture port) import the inherited
#: sitecustomize guard at interpreter startup and deny every
#: non-loopback connect/connect_ex/bind/listen BEFORE the OS call —
#: and refuse, at call time, every listener but the single
#: test-owned API (uvicorn role plus one tree-wide grant), failing
#: the whole process closed (fixed exit code, no output) whenever a
#: guard event cannot be recorded — recording listener/violation
#: evidence next to the guard for the parent's exact assertions
#: (OS-internal socketpair use never reaches those methods). The one
#: documented non-API listener shape (ADR review appendix item 11)
#: is this executor's own pinned Runner control channel —
#: ``ControlChannel.__aenter__``'s
#: ``asyncio.start_server(host="127.0.0.1", port=0)`` — which the
#: guard refuses before the OS call as one fixed
#: ``expected_listener_refusal`` (pid and loopback host only) with an
#: ``OSError`` the pinned control channel explicitly catches into
#: its kill-only-cancellation fallback, so ``start(run_once=True)``
#: proceeds with NO second listener; a runner failure that survives
#: that fallback still surfaces as the fixed stage label plus class
#: name only, and the scenario stops for review rather than
#: broadening listeners. This
#: interpreter's own audit hook below observes only this interpreter.
#: The scheduled row and its execution are operational Prefect state
#: only — no DomainJob, candidate, checkpoint, approval, trade,
#: execution result, or semantic outcome is ever created or inferred
#: here, and failures surface only as fixed safe exception class
#: names, never tracebacks, messages, or logs: this program replaces
#: the interpreter excepthook with a class-only abnormal-exit line,
#: prints its one payload line only after its own secret-marker
#: check, and the parent surfaces no raw output on any failure. Every
#: caught exception additionally retains one fixed allowlisted
#: ``stage`` label marking the boundary that raised (the parent-side
#: literal ``_V3_05F_PAYLOAD_STAGE_LABELS`` mirrors it), so the safe
#: class-only payload status identifies the responsible boundary
#: without any new data-derived surface; the runner boundary carries
#: seven individual labels — Runner construction,
#: existing-deployment registration, start, the start cycle's
#: context entry, the scheduled poller's run_once, context exit, and
#: the run-once completion marker — with context entry itself split
#: into its fixed opening
#: label (the pinned ``Runner.__aenter__`` work before its first
#: successful setup milestone) plus one further fixed milestone label
#: per successful pinned setup assignment before the first actual
#: context entry — the event loop, the client (any ``get_client()``
#: construction included), the cancelling observer, then the process
#: manager — plus one further fixed label per actual
#: ``self._exit_stack.enter_async_context(...)`` call, mapped by
#: known call-order position only, so the next run locates a failure
#: after the last completed setup milestone or named context entry;
#: and the
#: existing synthetic deployment id/name is registered
#: through the pinned source's direct registry
#: sink (``_deployment_registry.register_deployment``), never through
#: ``add_deployment``, which would reapply a new deployment through
#: the API; the Runner is imported from
#: its canonical pinned module ``prefect.runner`` (the ADR's pinned
#: source path), never through an unverified top-level re-export.
_V3_05F_EXECUTOR_CHILD_SOURCE = """
import asyncio
import contextlib
import functools
import importlib
import inspect
import json
import os
import socket
import sqlite3
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit


def _abnormal_exit(exc_type, exc_value, exc_tb):
    # No-log/no-traceback boundary on EVERY abnormal exit path: an
    # unhandled exception prints only the fixed role line and the
    # exception class name — no message, traceback, argument, host,
    # log, or the secret marker can ever reach this child's output.
    sys.stderr.write(
        "V3-05F-CHILD abnormal-exit role=executor class="
        + exc_type.__name__
        + "\\n"
    )


sys.excepthook = _abnormal_exit

state_root, isolated_cwd, repo_root, db_path, secret, mode = (
    sys.argv[1:7]
)
# The one additive V3-05G restart-before-claim phase argument. Absent
# — every existing 05F success/failure and 05G retry/timeout
# invocation passes exactly six arguments — it means the frozen
# one-shot behavior (create the fixture rows, materialize the single
# scheduled run, and consume it in this one process, unchanged).
# ``materialize`` (restart phase A) creates the fixture rows and
# materializes the single future SCHEDULED run through the unchanged
# one-shot scheduler, then exits BEFORE any API server or Runner is
# ever constructed; ``consume`` (restart phase B) reopens the same
# store, recreates no row, invokes no scheduler, and runs the frozen
# single API + Runner cycle against the already-materialized run. Any
# other value fails closed before the first Prefect import.
phase = sys.argv[7] if len(sys.argv) > 7 else "one-shot"
if phase not in ("one-shot", "materialize", "consume"):
    sys.stderr.write(
        "V3-05F-CHILD abnormal-exit role=executor class=ValueError\\n"
    )
    raise SystemExit(2)

payload = {
    "role": "executor",
    "exit_code": 1,
    "mode": mode,
    "phase": phase,
}

# The fixed allowlisted stage locator (mirrored verbatim in the
# parent-side literal _V3_05F_PAYLOAD_STAGE_LABELS): one label per
# major boundary, advanced only by this program's own fixed code and
# published as one payload field at the end. On any caught exception
# the retained label plus the exception class name are the ONLY new
# error-identifying payload content — no message, traceback, log,
# argv, raw output, or data-derived text is ever recorded.
_STAGE_ALLOWLIST = (
    "imports-settings",
    "db-fixture-setup",
    "docket-scheduler",
    "scheduled-row-observation",
    # The one additive V3-05G restart phase-A completion marker: the
    # last boundary a successful ``materialize`` run enters, right
    # before it exits ahead of the API-server boundary below.
    "materialization-complete",
    "api-server-start",
    "runner-construction",
    "runner-deployment-registration",
    "runner-start",
    "runner-context-entry",
    "runner-context-entry-setup-loop",
    "runner-context-entry-setup-client",
    "runner-context-entry-setup-cancelling-observer",
    "runner-context-entry-setup-process-manager",
    "runner-context-entry-1",
    "runner-context-entry-2",
    "runner-context-entry-3",
    "runner-context-entry-4",
    "runner-context-entry-5",
    "runner-context-entry-6",
    "runner-context-entry-7",
    "runner-poller-run-once",
    "runner-context-exit",
    "runner-run-once-complete",
    "terminal-observation",
    "server-teardown",
)
_stage = "imports-settings"


def _enter_stage(stage):
    # A stage label outside the fixed allowlist is a program defect:
    # refuse it (fail closed, class-only surface) rather than let an
    # arbitrary string reach the payload.
    global _stage
    if stage not in _STAGE_ALLOWLIST:
        raise RuntimeError(
            "unallowlisted V3-05F executor stage marker"
        )
    _stage = stage


socket_destinations = []
repo_opens = []
repo_prefix = os.path.normcase(os.fsdecode(repo_root)) + os.sep


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            if normalized.startswith(repo_prefix):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

# Cross-process enforcement is inherited, not installed here: the
# parent pinned PYTHONPATH to the scenario's temporary guard
# directory, so the sitecustomize guard is already active in this
# interpreter AND in every Python process Prefect starts from it (the
# ephemeral uvicorn API server and the flow-run engine process),
# denying non-loopback connect/connect_ex/bind/listen before the OS
# call, refusing every listener but the one test-owned API at call
# time, failing the whole process closed when an event cannot be
# recorded, and appending listener/violation evidence beside the
# guard. The audit hook above observes only this one executor
# interpreter.

# Ambient credential-bearing names are removed before the first
# Prefect import; only the NAMES are ever reported (presence
# metadata), never a value. The parent pre-filters the same tokens,
# so this second layer must find nothing — its empty report is the
# assertion surface.
credential_name_tokens = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE",
    "CREDENTIAL",
    "API_KEY",
    "APIKEY",
    "WALLET",
    "MNEMONIC",
    "SEED",
)
credential_names = sorted(
    name
    for name in os.environ
    if any(token in name.upper() for token in credential_name_tokens)
)
for name in credential_names:
    del os.environ[name]
payload["credential_names_scrubbed"] = credential_names

# The 05A isolation protocol, owned by the child (the 05B/05E
# pattern): scrub every inherited PREFECT_* override, pin exactly the
# twelve E3 contract values (the temporary home and profiles path, the
# explicit temporary SQLite store, analytics/UI off, and the seven
# scheduler controls with the exact verified ISO-8601 timedelta
# strings) plus the 05F additions (loopback API host with an
# OS-assigned port, and Prefect client metrics off so Runner.start
# cannot open its optional Prometheus listener), and enter the
# isolated empty working directory BEFORE the first Prefect import.
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_API_DATABASE_CONNECTION_URL"] = (
    "sqlite+aiosqlite:///" + db_path
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_LOOP_SECONDS"] = "3600"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MIN_RUNS"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MAX_RUNS"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME"] = "PT0S"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME"] = "PT5M"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_DEPLOYMENT_BATCH_SIZE"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_INSERT_BATCH_SIZE"] = "1"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.environ["PREFECT_CLIENT_METRICS_ENABLED"] = "false"
os.chdir(isolated_cwd)


def _connect_read_only():
    return sqlite3.connect(
        "file:" + str(db_path) + "?mode=ro", uri=True
    )


def _counts():
    connection = _connect_read_only()
    try:
        return {
            table: connection.execute(
                "select count(*) from " + table
            ).fetchone()[0]
            for table in (
                "flow",
                "flow_run",
                "task_run",
                "deployment",
                "deployment_schedule",
            )
        }
    finally:
        connection.close()


def _flow_run_rows():
    connection = _connect_read_only()
    try:
        return connection.execute(
            "select id, state_type, expected_start_time from flow_run"
        ).fetchall()
    finally:
        connection.close()


def _single_state(table):
    connection = _connect_read_only()
    try:
        rows = connection.execute(
            "select state_type from " + table
        ).fetchall()
    finally:
        connection.close()
    if len(rows) != 1:
        raise RuntimeError(
            "expected exactly one " + table + " row"
        )
    return str(rows[0][0])


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def _run_worker_once(worker, key):
    # The exact E3 one-shot contract: run_at_most strikes the single
    # queued key once; the context exits only when that key has
    # executed and been struck, which is the recurrence bound.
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


owned_group_census = {}


def _scan_owned_group():
    # Read-only /proc census of exactly this process's own process
    # group (the parent started this child with start_new_session, so
    # the group holds this child plus every process it starts): role
    # and ownership evidence only, never a kill-target discovery
    # mechanism. Cmdlines are truncated to a 160-byte prefix so no
    # caller argument can ever reach the payload, and this process's
    # own entry (whose ``-c`` argv embeds every argument) is skipped
    # entirely.
    members = {}
    group_id = os.getpgrp()
    try:
        names = os.listdir("/proc")
    except OSError:
        return members
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open("/proc/" + name + "/stat", "rb") as handle:
                fields = (
                    handle.read()
                    .decode("utf-8", "replace")
                    .rpartition(")")[2]
                    .split()
                )
        except OSError:
            continue  # a process exiting mid-scan
        if len(fields) < 3 or int(fields[2]) != group_id:
            continue
        pid = int(name)
        if pid == os.getpid():
            continue
        argv = ""
        try:
            with open(
                "/proc/" + name + "/cmdline", "rb"
            ) as handle:
                argv = " ".join(
                    part
                    for part in handle.read()
                    .decode("utf-8", "replace")
                    .split("\\0")
                    if part
                )[:160]
        except OSError:
            argv = ""
        members[pid] = {
            "state": fields[0] if fields else "?",
            "cmdline": argv,
        }
    return members


async def _census_owned_group():
    # Poll the exact owned group for the whole bounded runner cycle:
    # the parent later proves every censused descendant activated the
    # inherited guard and that the guard-start set accounts for
    # nothing beyond the executor, the API server, the censused
    # members, and the single flow-run engine process.
    deadline = time.monotonic() + 235
    while time.monotonic() < deadline:
        for pid, member in _scan_owned_group().items():
            owned_group_census.setdefault(pid, member)
        await asyncio.sleep(0.25)


async def _main():
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from docket import Docket, Worker
    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker

    # The canonical pinned-source import: the frozen ADR pins
    # ``prefect/runner/runner.py`` (``Runner.start``) and
    # ``prefect/workers/process.py``, so the Runner class is imported
    # from its defining module ``prefect.runner`` — never through a
    # top-level ``prefect.Runner`` attribute lookup, the one new
    # unverified re-export at the boundary whose first isolated Linux
    # runs failed with the safe payload error class AttributeError.
    from prefect.runner import Runner
    from prefect.server.api.server import SubprocessASGIServer
    from prefect.server.database import orm_models as prefect_orm_models
    from prefect.server.database import provide_database_interface
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.services import scheduler as scheduler_module
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
        temporary_settings,
    )

    workers = (APILogWorker, EventsWorker)
    server_cls = SubprocessASGIServer
    held_server = None
    try:
        payload["api_url"] = str(PREFECT_API_URL.value())
        payload["database_url"] = str(
            PREFECT_API_DATABASE_CONNECTION_URL.value()
        )
        assert payload["api_url"] == "None", payload["api_url"]
        assert payload["database_url"] == (
            "sqlite+aiosqlite:///" + str(db_path)
        ), payload["database_url"]

        _enter_stage("db-fixture-setup")
        db = provide_database_interface()
        if phase != "consume":
            # The one-shot and restart-phase-A paths own the cold-store
            # bootstrap; restart phase B opens the store phase A
            # already created and must not run create_db at all.
            await db.create_db()
        engine = await db.engine()
        try:
            if phase == "consume":
                # Phase B of the V3-05G restart-before-claim scenario:
                # the fixture rows already exist — phase A created them
                # and materialized the single scheduled run — so this
                # process performs NO ORM write and no create_db. It
                # reads the one existing deployment row back through
                # the same read-only sqlite connection the observation
                # helpers use, for the exact id the pinned Runner
                # registry registration below needs, and proves the
                # store still holds exactly the phase-A shape: one
                # flow, one deployment, one schedule, one SCHEDULED
                # flow run, zero task runs.
                reuse_connection = _connect_read_only()
                try:
                    (deployment_row,) = reuse_connection.execute(
                        "select id, name from deployment"
                    ).fetchall()
                finally:
                    reuse_connection.close()
                deployment_id = uuid.UUID(str(deployment_row[0]))
                deployment_name = str(deployment_row[1])
                assert deployment_name == (
                    "bounded-scheduled-execution-poc-05f"
                ), deployment_name
                payload["reused_fixture"] = {
                    "deployment_id": str(deployment_id),
                    "deployment_name": deployment_name,
                }
                payload["counts_before_consume"] = _counts()
                assert payload["counts_before_consume"] == {
                    "flow": 1,
                    "flow_run": 1,
                    "task_run": 0,
                    "deployment": 1,
                    "deployment_schedule": 1,
                }, payload["counts_before_consume"]
            else:
                flow_id = uuid.uuid4()
                deployment_id = uuid.uuid4()
                schedule_id = uuid.uuid4()
                # The two additive V3-05G runner modes (``retry`` and
                # ``timeout``) only re-route the deployment entrypoint:
                # the 05G test-only fixture module's retry and
                # native-timeout flows carry the same frozen
                # ``daily-review-sidecar`` flow/task/task-run name, so
                # the synthetic scheduled sidecar itself is extended,
                # never duplicated. The two 05F rows keep their exact
                # existing routing.
                if mode == "retry":
                    fixture_module = os.path.join(
                        "tests",
                        "fixtures",
                        "v3_05g_prefect_operational_fixture.py",
                    )
                    entrypoint_attr = (
                        "v3_05g_operational_recovery_flow_retry"
                    )
                elif mode == "timeout":
                    fixture_module = os.path.join(
                        "tests",
                        "fixtures",
                        "v3_05g_prefect_operational_fixture.py",
                    )
                    entrypoint_attr = (
                        "v3_05g_operational_recovery_flow_timeout"
                    )
                else:
                    fixture_module = os.path.join(
                        "tests",
                        "fixtures",
                        "v3_05f_daily_review_sidecar_fixture.py",
                    )
                    entrypoint_attr = (
                        "daily_review_sidecar_flow_success"
                        if mode == "success"
                        else "daily_review_sidecar_flow_failure"
                    )
                entrypoint = (
                    os.path.join(repo_root, fixture_module)
                    + ":"
                    + entrypoint_attr
                )
                async with db.session_context(
                    begin_transaction=True
                ) as session:
                    # Direct SQLAlchemy ORM rows only (the permitted E3
                    # creation path): one synthetic flow, one unpaused
                    # deployment whose entrypoint is the test-only
                    # fixture module and whose ``path`` is the
                    # repository root that entrypoint lives under (ADR
                    # review appendix item 14: the pinned engine's
                    # flow-run loading resolves the deployment
                    # entrypoint from the deployment row's ``path``
                    # root — the baseline ORM row without it died in
                    # the single flow-run child before its first
                    # task-run row, while the disposable Linux
                    # diagnostic with exactly this added root
                    # progressed through the real engine path to the
                    # terminal-state/count assertions), and one active
                    # once-per-minute UTC schedule.
                    session.add(
                        prefect_orm_models.Flow(
                            id=flow_id, name="daily-review-sidecar"
                        )
                    )
                    session.add(
                        prefect_orm_models.Deployment(
                            id=deployment_id,
                            flow_id=flow_id,
                            name="bounded-scheduled-execution-poc-05f",
                            paused=False,
                            path=repo_root,
                            entrypoint=entrypoint,
                            work_queue_name=(
                                "v3-05f-bounded-runner-queue"
                            ),
                        )
                    )
                    session.add(
                        prefect_orm_models.DeploymentSchedule(
                            id=schedule_id,
                            deployment_id=deployment_id,
                            slug="v3-05f-sidecar-poc",
                            active=True,
                            schedule=CronSchedule(
                                cron="* * * * *",
                                timezone="UTC",
                                day_or=True,
                            ),
                        )
                    )
                    await session.commit()
                payload["fixture_ids"] = {
                    "flow_id": str(flow_id),
                    "deployment_id": str(deployment_id),
                    "schedule_id": str(schedule_id),
                }
                payload["counts_after_fixture"] = _counts()
                assert payload["counts_after_fixture"] == {
                    "flow": 1,
                    "flow_run": 0,
                    "task_run": 0,
                    "deployment": 1,
                    "deployment_schedule": 1,
                }, payload["counts_after_fixture"]

            # The one-shot E3 Docket scheduler contract, unchanged:
            # the raw pinned function is the only registered task, one
            # explicit enqueue, one Worker that runs it at most once
            # and strikes the key, then a bounded successor window.
            # Restart phase B (``consume``) never enters this block at
            # all: the single scheduled run already exists, and
            # re-invoking the scheduler — or constructing any Docket/
            # Worker — is exactly what the restart boundary forbids.
            if phase != "consume":
                _enter_stage("docket-scheduler")
                schedule_deployments = (
                    scheduler_module.schedule_deployments
                )
                snapshot = datetime.now(UTC)
                payload["snapshot_utc"] = snapshot.isoformat()
                async with Docket(url="memory://") as docket:
                    await _maybe_await(
                        docket.register(schedule_deployments)
                    )
                    enqueue = docket.add(schedule_deployments)
                    queued = await enqueue()
                    key = getattr(queued, "key", None)
                    if key is None:
                        raise RuntimeError(
                            "the queued execution carried no key for "
                            "the run_at_most bound"
                        )
                    payload["queued_key"] = str(key)
                    worker = Worker(
                        docket,
                        concurrency=1,
                        schedule_automatic_tasks=False,
                    )
                    async with worker:
                        payload["worker_concurrency"] = getattr(
                            worker, "concurrency", None
                        )
                        worker_task = asyncio.create_task(
                            _run_worker_once(worker, key)
                        )
                        done, pending = await asyncio.wait(
                            [worker_task], timeout=60
                        )
                        if pending:
                            worker_task.cancel()
                            with contextlib.suppress(BaseException):
                                await asyncio.wait(
                                    [worker_task], timeout=10
                                )
                            raise TimeoutError(
                                "the single run_at_most worker task "
                                "did not finish inside the bounded "
                                "60 s deadline"
                            )
                        assert worker_task.done()
                        worker_task.result()
                    payload["worker_closed"] = True
                    await asyncio.sleep(2)
                    payload["counts_after_successor_window"] = _counts()
                payload["docket_closed"] = True

            _enter_stage("scheduled-row-observation")
            scheduled_counts = _counts()
            assert scheduled_counts == {
                "flow": 1,
                "flow_run": 1,
                "task_run": 0,
                "deployment": 1,
                "deployment_schedule": 1,
            }, scheduled_counts
            if phase != "consume":
                payload["counts_after_scheduler"] = scheduled_counts
                assert payload["counts_after_successor_window"] == (
                    payload["counts_after_scheduler"]
                ), payload["counts_after_successor_window"]
            (scheduled_row,) = _flow_run_rows()
            run_id, state_type, scheduled_time = scheduled_row
            payload["scheduled_run"] = {
                "flow_run_id": str(run_id),
                "state_type": str(state_type),
                "scheduled_time_utc": str(scheduled_time),
            }
            assert payload["scheduled_run"]["state_type"] == (
                "SCHEDULED"
            ), payload["scheduled_run"]
            if phase != "consume":
                # Only a process that just ran the scheduler itself
                # asserts the still-future materialization window.
                # Restart phase B observes the SAME row only for its
                # identity and SCHEDULED state — the row may
                # legitimately be past-due by the time this fresh
                # process opens the store, and phase A's bounds
                # assertion already froze the materialization window.
                scheduled = datetime.fromisoformat(str(scheduled_time))
                if scheduled.tzinfo is None:
                    scheduled = scheduled.replace(tzinfo=UTC)
                payload["scheduled_time_bounds_ok"] = (
                    snapshot < scheduled
                    and scheduled <= snapshot + timedelta(seconds=120)
                )
                assert payload["scheduled_time_bounds_ok"] is True, (
                    snapshot.isoformat(),
                    scheduled.isoformat(),
                )
            if phase == "materialize":
                # Phase A of the V3-05G restart-before-claim scenario
                # ends HERE by design: the frozen fixture rows and the
                # single future SCHEDULED run are materialized and
                # observed, and this process exits BEFORE any API
                # server or Runner is ever constructed — no listener,
                # no claim, no engine child. The fixed completion
                # marker (mirrored in the parent-side label literal)
                # is the last stage a fully successful phase-A run
                # reports; the return unwinds through the same frozen
                # finally blocks (engine dispose, worker drain, and
                # the phase-aware no-server teardown below).
                _enter_stage("materialization-complete")
                payload["exit_code"] = 0
                return

            # The single test-owned API server, started BEFORE the
            # runner boundary from an OS-assigned loopback port (ADR
            # review appendix item 12). Exact pinned-source root cause:
            # with ``PREFECT_API_URL`` unset, the pinned 3.8.8
            # ``Runner.__aenter__`` assigns its client from
            # ``get_client()`` (``prefect/client/utilities.py``), which
            # — with no configured API URL and the ephemeral profile —
            # constructs ``SubprocessASGIServer(port=
            # find_available_port())``; that ``prefect/server/api/
            # server.py`` helper binds RANDOM FIXED loopback ports in
            # 8000–8999 inside the caller (this executor), which the
            # inherited guard correctly denies as fixed-port non-API
            # binds — so the client assignment fails before it
            # happens. The approved fix keeps every fixed-port non-API
            # bind denied: the executor itself only ever performs this
            # one OS-assigned-port probe (a test-owned ``bind`` of
            # ``127.0.0.1:0`` whose port is read and whose probe socket
            # is closed immediately — it never listens), and the one
            # ``SubprocessASGIServer(port=<probe port>)`` is started
            # here and retained so its uvicorn child is the single
            # tree-wide listener at that exact port. The pinned
            # ``start(timeout=...)`` returns no value, so it is called
            # as a statement and the server's exact URL is read from
            # its pinned ``api_url`` property — ``f"{address}/api"`` in
            # the 3.8.8 source. ``PREFECT_API_URL`` is then scoped to
            # that exact URL with Prefect's own ``temporary_settings``
            # for the runner cycle alone (below), so the pinned
            # ``get_client()`` connects to this already-started server
            # and constructs no second API process; a pinned ``start``
            # that does not accept the timeout kwarg, or an ``api_url``
            # other than that address plus ``/api`` at the exact probe
            # port, fails this exact fixed stage with its class name
            # and stops the POC for review.
            _enter_stage("api-server-start")
            port_probe = socket.socket(
                socket.AF_INET, socket.SOCK_STREAM
            )
            try:
                port_probe.bind(("127.0.0.1", 0))
                probe_port = int(port_probe.getsockname()[1])
            finally:
                port_probe.close()
            held_server = server_cls(port=probe_port)
            held_server.start(timeout=90.0)
            runner_api_url = held_server.api_url
            payload["server_probe_port"] = probe_port
            payload["server_address"] = held_server.api_url
            payload["server_running_before_stop"] = bool(
                held_server.running
            )
            payload["server_process_pid"] = (
                held_server.server_process.pid
                if held_server.server_process is not None
                else None
            )
            assert runner_api_url == payload["server_address"], (
                runner_api_url
            )
            probe_address = urlsplit(str(runner_api_url))
            assert probe_address.hostname == "127.0.0.1", runner_api_url
            assert probe_address.port == probe_port, runner_api_url
            assert payload["server_running_before_stop"] is True
            assert payload["server_process_pid"] is not None

            # The bounded 05F consumer, split across four fixed stage
            # labels — construction, existing-deployment registration,
            # start, and the run-once completion marker — so any next
            # failure at this boundary localizes to exactly one
            # call: one test-owned Runner,
            # concurrency one and finite prefetch (the pinned 3.8.8
            # constructor expresses concurrency one as the ``limit``
            # kwarg; its signature at that tag is ``(name=None,
            # query_seconds=None, prefetch_seconds=10,
            # heartbeat_seconds=None, limit=..., pause_on_shutdown=True,
            # webserver=False)``), exactly one start(run_once=True)
            # poll-submit cycle that claims the single scheduled run
            # and waits for its one flow-run process (which calls the
            # fixture port once) to finish. Inside this cycle the
            # pinned Runner.__aenter__ enters its ControlChannel,
            # whose asyncio.start_server(host="127.0.0.1", port=0)
            # listener attempt the inherited guard refuses BEFORE the
            # OS call as one fixed expected_listener_refusal with an
            # OSError — exactly what the pinned
            # ControlChannel.__aenter__ catches into its documented
            # kill-only-cancellation fallback (ADR review appendix
            # item 11), so the submit path merely skips control
            # registration and this no-cancellation POC proceeds with
            # no second listener; a failure surviving that fallback
            # still surfaces here as the fixed runner-start stage
            # label — or, once the cycle is inside one of its actual
            # boundaries, that finer fixed label — plus class name
            # only. Those boundaries carry their own fixed labels
            # through bounded stage instrumentation that changes no
            # behavior: a test-owned subclass of the pinned Runner
            # overrides ONLY __aenter__/__aexit__ (plus run_once when
            # the pinned class itself defines one, and one
            # __setattr__ whose only interceptions are the exit-stack
            # wrap described below and the setup-milestone advance
            # gated to its own ``__aenter__``) to advance the fixed
            # marker and then delegate unchanged to the pinned
            # implementations through super(), and the pinned
            # modules' own existing
            # run_once names — the module global of the module that
            # defines the pinned Runner (the exact globals its start
            # resolves) and every run_once name in the pinned
            # scheduled-run-poller module the ADR cites — are
            # rebound to plain delegating markers that return the
            # pinned callable's own result unchanged (awaitable or
            # not), so the normal start(run_once=True) call and every
            # pinned call observe identical behavior: no try/except,
            # no retry, no added call, only the label advance.
            # Context entry itself is split two levels finer,
            # because the latest isolated runs localized both
            # scenarios to it with the fixed class RuntimeError —
            # including the runs after all seven positional entry
            # labels were added, which still reported the plain
            # ``runner-context-entry`` label, before entry position
            # one. In pinned 3.8.8 the ``__aenter__`` performs its
            # temp-directory setup, then assigns the event loop, the
            # client (from its ``get_client()`` call, which Python
            # evaluates before the awaited entry call's body begins),
            # the cancelling observer, and the process manager — in
            # that order — before the first
            # ``enter_async_context``: the fixed
            # ``runner-context-entry`` label opens that setup, each
            # successful one of those four assignments then advances
            # its own fixed milestone label, and each actual
            # ``self._exit_stack.enter_async_context(...)`` call
            # advances its own fixed label from a fixed call-order
            # positional map, so the next run locates a failure after
            # the last completed milestone: one pinned setup
            # assignment or one named context entry. The
            # pinned ``__aenter__`` constructs and assigns its own
            # exit stack, so the wrap is installed on exactly this
            # one instance: the subclass's ``__setattr__`` replaces
            # every non-None ``_exit_stack`` assignment with a
            # delegation-only proxy — never the stack class, never a
            # pinned module — whose single intercepted method
            # advances one fixed label and returns the pinned stack's
            # own result unchanged while every other attribute, the
            # exit path the pinned ``__aexit__`` unwinds through
            # included, is the pinned stack itself. Labels are fixed
            # literals — entry labels mapped by call-order position
            # only, milestone labels keyed by pinned attribute name
            # only, the assigned value itself never inspected or
            # recorded — never a runtime type name or any data — and
            # an entry position beyond the fixed map is a boundary
            # stop (fixed-class RuntimeError, class-only surface),
            # never a silently reused label that would mislocalize
            # the next failure. Setup the pinned ``__aenter__``
            # performs after a successful entry keeps that entry's
            # label, and setup after the last milestone but before
            # the first entry (the exit-stack construction included)
            # keeps the last milestone's label: the stated limits of
            # this refinement.
            # The exit marker advances only on a clean exit
            # — the same conservative no-steal rule as the sequential
            # run-once completion advance below, reached only by the
            # fixed post-cycle code — so a failure propagating out of
            # entry or the poller keeps its own label through
            # __aexit__, a
            # clean-cycle failure inside __aexit__ keeps the exit
            # label, and one raised while handling a poller failure
            # keeps the poller label. A pinned installation exposing
            # no instrumentable run_once anywhere is a boundary stop
            # (fixed-class RuntimeError, class-only surface), never a
            # silent coarse label that would mislocalize the next
            # failure.
            _enter_stage("runner-construction")
            pinned_runner_module = sys.modules[Runner.__module__]

            def _mark_poller_run_once(original):
                # Advance the fixed poller label, then return the
                # pinned callable's own result unchanged — awaitable
                # or not — so every pinned caller observes the exact
                # object the pinned implementation returns; wraps
                # copies the original function's own fixed metadata
                # so attribute access through a rebound name still
                # reaches the pinned original.

                @functools.wraps(original)
                def marked(*args, **kwargs):
                    _enter_stage("runner-poller-run-once")
                    return original(*args, **kwargs)

                return marked

            poller_boundary_instrumented = hasattr(Runner, "run_once")

            # The fixed call-order positional map for the pinned
            # Runner's actual ``enter_async_context`` calls inside
            # ``__aenter__``: explicit fixed label literals only,
            # indexed by call order — never derived from a runtime
            # type name or any data. The pinned 3.8.8 ``__aenter__``
            # makes seven entries — in call order the client, the
            # process manager, the limit manager, the event emitter,
            # the control channel, the runs task group, and the
            # cancelling observer — so the map carries seven
            # positions: position one is the first actual context
            # entry, position seven the last; a position beyond this
            # map is refused fail closed below rather than
            # mislabeled.
            runner_context_entry_labels = (
                "runner-context-entry-1",
                "runner-context-entry-2",
                "runner-context-entry-3",
                "runner-context-entry-4",
                "runner-context-entry-5",
                "runner-context-entry-6",
                "runner-context-entry-7",
            )

            # The fixed milestone map for the pinned Runner's own
            # setup assignments inside ``__aenter__`` before the
            # first actual context entry: explicit fixed label
            # literals only, keyed by pinned attribute name — never
            # by a runtime type name or any data, and the assigned
            # value is never inspected or recorded. The pinned 3.8.8
            # ``__aenter__`` performs its temp-directory setup, then
            # assigns the event loop, the client from its
            # ``get_client()`` call, the cancelling observer, and
            # the process manager — in that order — before the first
            # ``enter_async_context``, so each successful assignment
            # advances its own milestone and a failure surfaces after
            # the last completed one; work before the loop
            # assignment, the temp-directory setup included, keeps
            # the opening ``runner-context-entry`` label.
            runner_setup_milestone_labels = {
                "_loop": "runner-context-entry-setup-loop",
                "_client": "runner-context-entry-setup-client",
                "_cancelling_observer": (
                    "runner-context-entry-setup-cancelling-observer"
                ),
                "_process_manager": (
                    "runner-context-entry-setup-process-manager"
                ),
            }

            class _StageMarkedExitStack:
                # A delegation-only proxy around exactly one pinned
                # exit stack assigned to the one instrumented Runner
                # instance: ``enter_async_context`` advances its fixed
                # label and returns the pinned stack's own result
                # unchanged (exceptions propagate unchanged too — no
                # try/except, no retry, no added call); every other
                # attribute, the unwinding path the pinned
                # ``__aexit__`` uses included, is the pinned stack's
                # own.

                def __init__(self, stack):
                    object.__setattr__(
                        self, "_stage_marked_stack", stack
                    )
                    object.__setattr__(self, "_stage_marked_entries", 0)

                async def enter_async_context(self, context_manager):
                    entries = self._stage_marked_entries
                    if entries >= len(runner_context_entry_labels):
                        # More actual entries than the fixed map
                        # covers: stop at this boundary with the
                        # fixed class and class-only surface rather
                        # than reuse a label and mislocalize the
                        # next failure.
                        raise RuntimeError(
                            "unmapped V3-05F runner context-entry "
                            "position"
                        )
                    _enter_stage(runner_context_entry_labels[entries])
                    object.__setattr__(
                        self, "_stage_marked_entries", entries + 1
                    )
                    return await (
                        self._stage_marked_stack.enter_async_context(
                            context_manager
                        )
                    )

                def __getattr__(self, name):
                    return getattr(self._stage_marked_stack, name)

            class _StageMarkedRunner(Runner):
                # Delegation-only overrides: each advances one fixed
                # allowlisted label and calls the pinned
                # implementation through super() with the pinned
                # arguments; nothing else is intercepted — the one
                # further override, __setattr__, wraps only this
                # instance's non-None ``_exit_stack`` assignment in
                # the delegating proxy above (the pinned
                # ``__aenter__`` constructs and assigns its own exit
                # stack, so the assignment itself is the one place
                # the wrap can be installed without touching any
                # pinned class or module) and, while this one
                # instance's explicit private setup-active gate flag
                # is set by its own ``__aenter__`` below, advances
                # one fixed milestone label after a successful
                # pinned setup-attribute assignment — keyed by
                # attribute name only, the assigned value never
                # inspected or recorded.

                def __setattr__(self, name, value):
                    if name == "_exit_stack" and value is not None:
                        value = _StageMarkedExitStack(value)
                    super().__setattr__(name, value)
                    if name in runner_setup_milestone_labels and getattr(
                        self, "_setup_milestones_active", False
                    ):
                        _enter_stage(
                            runner_setup_milestone_labels[name]
                        )

                async def __aenter__(self):
                    # This label opens the pinned setup; the
                    # milestones above then localize it further. The
                    # gate flag is written through
                    # ``object.__setattr__`` — never through the
                    # interception above — set before the pinned
                    # ``__aenter__`` call and cleared on every path
                    # (finally, no catch) after it, so only this one
                    # instance's own pinned setup assignments can
                    # advance a milestone label.
                    _enter_stage("runner-context-entry")
                    object.__setattr__(
                        self, "_setup_milestones_active", True
                    )
                    try:
                        return await super().__aenter__()
                    finally:
                        object.__setattr__(
                            self, "_setup_milestones_active", False
                        )

                async def __aexit__(self, exc_type, exc_value, exc_tb):
                    # Advance only on a clean exit so a propagating
                    # entry/poller failure keeps its own label.
                    if exc_type is None:
                        _enter_stage("runner-context-exit")
                    return await super().__aexit__(
                        exc_type, exc_value, exc_tb
                    )

                if hasattr(Runner, "run_once"):

                    def run_once(self, *args, **kwargs):
                        _enter_stage("runner-poller-run-once")
                        return super().run_once(*args, **kwargs)

            pinned_poller_modules = [pinned_runner_module]
            try:
                pinned_poller_modules.append(
                    importlib.import_module(
                        "prefect.runner._scheduled_run_poller"
                    )
                )
            except ImportError:
                pass
            for pinned_module in pinned_poller_modules:
                module_run_once = pinned_module.__dict__.get("run_once")
                if inspect.isfunction(module_run_once):
                    pinned_module.run_once = _mark_poller_run_once(
                        module_run_once
                    )
                    poller_boundary_instrumented = True
                for attribute in list(pinned_module.__dict__.values()):
                    if not inspect.isclass(attribute):
                        continue
                    class_run_once = vars(attribute).get("run_once")
                    if inspect.isfunction(class_run_once):
                        attribute.run_once = _mark_poller_run_once(
                            class_run_once
                        )
                        poller_boundary_instrumented = True
            if not poller_boundary_instrumented:
                raise RuntimeError(
                    "the pinned Prefect runner exposes no "
                    "instrumentable scheduled-poller run_once"
                )
            runner = _StageMarkedRunner(
                name="v3-05f-bounded-runner",
                limit=1,
                prefetch_seconds=300,
            )
            # The runner-temp isolation is proven, not assumed (ADR
            # review appendix item 17): the parent pinned this child's
            # TMPDIR to the scenario state root, and the pinned 3.8.8
            # Runner constructor has already resolved its storage
            # directory through tempfile.gettempdir() — the directory
            # whose mkdir is the FIRST operation inside the pinned
            # Runner.__aenter__ — so it must lie beneath the resolved
            # state root HERE, before that mkdir can ever run against
            # an unwritable shared temp location. Boolean-only
            # operand with fixed no-path failure text: neither the
            # runner's temp directory nor the state root is ever an
            # assertion operand or message, and a pinned installation
            # that stopped exposing the attribute fails here
            # class-only under the retained construction label.
            runner_tmp_under_state_root = os.path.realpath(
                os.fspath(runner._tmp_dir)
            ).startswith(
                os.path.realpath(os.fspath(state_root)) + os.sep
            )
            assert runner_tmp_under_state_root, (
                "the pinned Prefect Runner resolved its temporary "
                "storage directory outside the scenario state root"
            )
            _enter_stage("runner-deployment-registration")
            # Register ONLY the already-created synthetic
            # deployment row with the Runner — no second
            # deployment, no reapply, no API upsert. The pinned
            # 3.8.8 public ``Runner.add_deployment(deployment:
            # RunnerDeployment) -> UUID`` is deliberately NOT
            # used: its ``aadd_deployment`` dispatch first calls
            # ``deployment.aapply()`` — applying a NEW
            # RunnerDeployment through the API, an extra
            # API/database mutation that would break the frozen
            # one-deployment/one-schedule assertion — and only
            # then registers the applied id. The pinned source's
            # own registration sink in
            # ``prefect/runner/runner.py`` —
            # ``runner._deployment_registry.register_deployment(
            # deployment_id, name)``, the exact call
            # ``aadd_deployment`` itself ends with and the one the
            # normal start(run_once=True) poller's registry filter
            # reads — is the narrowest correct way to make the
            # existing row's id/name known to that poller, and no
            # public API registers an existing row without
            # reapplying it. A pinned installation without this
            # direct sink is a boundary stop, never a silent
            # fallback (fail closed, class-only surface).
            registry = getattr(
                runner, "_deployment_registry", None
            )
            register_existing = (
                getattr(registry, "register_deployment", None)
                if registry is not None
                else None
            )
            if not callable(register_existing):
                raise RuntimeError(
                    "the pinned Prefect Runner exposes no direct "
                    "existing-deployment registry registration"
                )
            register_existing(
                deployment_id,
                "bounded-scheduled-execution-poc-05f",
            )
            _enter_stage("runner-start")
            # ``PREFECT_API_URL`` scoped to the already-started
            # test-owned server for the Runner task alone (ADR
            # review appendix item 12). The pinned
            # ``prefect.settings.temporary_settings`` takes its
            # single argument as a mapping of setting to value —
            # the pinned ``Settings.copy_with_update`` it forwards
            # to reads ``updates.items()`` — so the scope is
            # entered with exactly one entry: ``PREFECT_API_URL``
            # mapped to the API URL of the server started at
            # ``api-server-start``, and nothing else. Inside the
            # scope the pinned
            # ``Runner.__aenter__``'s ``get_client()`` resolves a
            # CONFIGURED API URL and therefore constructs no
            # ``SubprocessASGIServer``/``find_available_port()``
            # second API process; ``asyncio.create_task`` copies
            # the current settings context into the runner task,
            # and the pinned process worker's flow-run subprocess
            # environment is built from the CURRENT settings
            # (``get_current_settings().to_environment_vars()``
            # beside the inherited ``PREFECT_*`` names), so the
            # single ``python -m prefect.engine`` process inherits
            # this exact loopback URL too. Outside the scope the
            # ambient API URL is still unset — asserted here after
            # the scope and by the parent against the run's
            # opening observation — and the isolated DB/settings
            # contract is untouched: the scope changes no other
            # setting and no environment variable.
            with temporary_settings(
                {PREFECT_API_URL: runner_api_url}
            ):
                payload["runner_scoped_api_url"] = str(
                    PREFECT_API_URL.value()
                )
                assert payload["runner_scoped_api_url"] == (
                    runner_api_url
                ), payload["runner_scoped_api_url"]
                runner_task = asyncio.create_task(
                    runner.start(run_once=True)
                )
                census_task = asyncio.create_task(
                    _census_owned_group()
                )
                try:
                    done, pending = await asyncio.wait(
                        [runner_task], timeout=240
                    )
                finally:
                    census_task.cancel()
                    with contextlib.suppress(BaseException):
                        await asyncio.wait(
                            [census_task], timeout=5
                        )
                if pending:
                    runner_task.cancel()
                    with contextlib.suppress(BaseException):
                        await asyncio.wait(
                            [runner_task], timeout=10
                        )
                    raise TimeoutError(
                        "Runner.start(run_once=True) did not "
                        "finish inside the bounded 240 s deadline"
                    )
                assert runner_task.done()
                runner_task.result()
            payload["descendant_census"] = {
                str(pid): member
                for pid, member in sorted(
                    owned_group_census.items()
                )
            }
            payload["api_url_after_scope"] = str(
                PREFECT_API_URL.value()
            )
            assert payload["api_url_after_scope"] == "None", (
                payload["api_url_after_scope"]
            )
            # No post-completion stop (ADR review appendix item 13):
            # the pinned 3.8.8 ``Runner.start(run_once=True)`` runs
            # ``async with self``, so its normal return has already
            # executed ``Runner.__aexit__`` — which unwinds the
            # runner's exit stack and sets ``self.started = False`` —
            # and the pinned ``Runner.astop()`` (what ``stop()``
            # dispatches to) raises
            # ``RuntimeError("Runner has not yet started")``
            # whenever ``started`` is false. An explicit ``stop()``
            # after the cycle has returned is therefore invalid and
            # redundant: the clean context exit inside the awaited
            # ``runner.start(run_once=True)`` call above IS the
            # lifecycle/cleanup boundary for this bounded consumer —
            # proved by the retained clean-exit stage label, the
            # process census, and the completion/state/store checks
            # below — and the API server keeps its own frozen
            # teardown at the end of the program.
            # The fixed completion marker after the awaited run-once
            # cycle (mirrored in the parent-side label literal),
            # advanced only by this sequential post-cycle code, so a
            # failure anywhere in the runner boundary — construction,
            # registration, start, context entry, the poller's
            # run_once, or context exit — keeps its own label and the
            # next run localizes to exactly one call; no ``stop()``
            # exists on any path.
            _enter_stage("runner-run-once-complete")
            payload["runner_completed"] = True
            payload["counts_after_runner"] = _counts()
            assert payload["counts_after_runner"] == {
                "flow": 1,
                "flow_run": 1,
                "task_run": 1,
                "deployment": 1,
                "deployment_schedule": 1,
            }, payload["counts_after_runner"]

            # Terminal operational observation, safe fields only: the
            # single flow run and its single task run reached exactly
            # the expected terminal state for this mode — COMPLETED
            # with the fixed synthetic port value in the success row,
            # FAILED with the one fixed controlled exception in the
            # failure row. No message, parameter, result, or log is
            # ever read.
            _enter_stage("terminal-observation")
            # The bounded-retry row (V3-05G) ends terminal COMPLETED as
            # well: its one allowed retry returns the fixed synthetic
            # value, so both the flow and its sole retried task settle
            # COMPLETED. The native-task-timeout row (V3-05G) ends
            # terminal FAILED alongside the 05F failure row — from
            # Prefect's own enforcement of the timeout flow's declared
            # short task timeout interrupting the finite blocking port
            # call, never from an exception the port itself raises (the
            # timeout port only blocks finitely and then returns).
            expected_terminal = (
                "COMPLETED"
                if mode in ("success", "retry")
                else "FAILED"
            )
            payload["expected_terminal_state_type"] = expected_terminal
            payload["terminal_states"] = {
                "flow_run": _single_state("flow_run"),
                "task_run": _single_state("task_run"),
            }
            assert payload["terminal_states"]["flow_run"] == (
                expected_terminal
            ), payload["terminal_states"]
            assert payload["terminal_states"]["task_run"] == (
                expected_terminal
            ), payload["terminal_states"]

            # Exact API ownership made observable: the one retained
            # ephemeral-server handle — started at ``api-server-start``
            # from the test-owned OS-assigned probe port, the single
            # listener the inherited guard's evidence must show for
            # the whole owned tree, and the exact handle the teardown
            # below stops and reaps — is STILL the one running server
            # after the whole runner cycle, with no second server
            # having been constructed anywhere: the URL, pid, and
            # alive-before-stop observations were recorded when it
            # started, and this boundary only proves it survived the
            # runner cycle unchanged before the frozen teardown order
            # drains the workers against it and stops it by that exact
            # retained handle.
            _enter_stage("server-teardown")
            assert held_server is not None
            payload["server_running_through_runner"] = bool(
                held_server.running
            )
            assert payload["server_running_through_runner"] is True
            payload["exit_code"] = 0
        finally:
            await engine.dispose()
            payload["engine_disposed"] = True
    finally:
        # The frozen 05E teardown order, owned by the child: drain the
        # background workers while the ephemeral service still serves
        # them, then stop and reap that one retained service handle —
        # proving no second server survived — before this process
        # exits. Only fixed safe exception class names are recorded.
        if workers is not None and server_cls is not None:
            try:
                for worker in workers:
                    worker.drain_all(timeout=10)
                if phase == "materialize":
                    # Phase A of the V3-05G restart scenario never
                    # constructed or started an API server (that is
                    # the phase boundary itself), so no server object
                    # is created here, no address is read, and the
                    # fixed boolean is the whole record: the inherited
                    # guard's zero-listener evidence and the parent's
                    # owned-group verification prove the no-listener
                    # claim independently.
                    payload["server_never_started"] = True
                else:
                    server = (
                        held_server
                        if held_server is not None
                        else server_cls()
                    )
                    if payload.get("server_address") is None:
                        payload["server_address"] = server.api_url
                    server.stop()
                    payload["server_reaped"] = (
                        server.server_process is None
                        and server.running is False
                    )
                    payload["post_stop_server_running"] = bool(
                        server_cls().running
                    )
            except BaseException as error:
                payload["server_reaped"] = False
                payload.setdefault("error", type(error).__name__)
                payload["exit_code"] = 1


try:
    asyncio.run(_main())
except BaseException as error:
    payload["error"] = type(error).__name__
    payload["exit_code"] = 1

payload["cwd_isolated"] = (
    os.path.normcase(os.getcwd()) == os.path.normcase(isolated_cwd)
)
# The retained fixed allowlisted stage marker: on success the last
# boundary entered; on any caught exception the boundary that raised
# (the exception handlers above never touch it).
payload["stage"] = _stage
payload["socket_destinations"] = sorted(set(socket_destinations))
payload["repo_opens"] = sorted(set(repo_opens))
text = json.dumps(payload, default=str)
if secret in text:
    print("V3-05F-EXECUTOR-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-05F-CHILD executor " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""

#: The one 05F reader child program (plain string, no interpolation):
#: a fresh process started only after the executor child — and with it
#: the ephemeral API, in-memory Docket worker, runner, and flow-run
#: process — has fully exited. It imports no Prefect code at all and
#: opens only the temporary Prefect SQLite file in read-only mode,
#: returning exactly the safe flow/task identifiers, names, state
#: types, the schedule timestamp, the one additive safe integer
#: ``run_count`` per row (V3-05G), and the one additive safe
#: provenance field of the V3-05G review — the persisted terminal
#: state name, allowlisted fail-closed against the fixed
#: ``Completed``/``Failed``/``TimedOut`` set (extended only by the
#: one additive fixed ``Scheduled`` name for the V3-05G
#: restart-before-claim phase-A observation of the not-yet-claimed
#: scheduler-materialized row) — with counts and
#: selected rows proven identical across a repeated read. It is an
#: observation
#: surface only — never a Prefect API client, never a recovery
#: mechanism — and reads no parameters, results, state payloads,
#: logs, or task inputs. Its audit hook observes that one store read
#: through CPython's ``sqlite3.connect`` audit event (the pinned
#: Python 3.12 read-only connection emits no Python ``open`` event):
#: only the database argument of a strictly read-only ``file:`` URI
#: is recognized, percent-decoded, and normalized — malformed or
#: writable SQLite URIs fail closed and are never counted as state
#: reads — so the unchanged state-open assertion covers the
#: connection itself while no URI, query text, connection object, or
#: SQLite content is ever retained. Like the executor program it
#: replaces the interpreter excepthook with a class-only
#: abnormal-exit line and
#: prints its one payload line only after its own secret-marker
#: check, so no traceback, message, or the secret marker itself can
#: ever reach its output, even on an abnormal exit.
_V3_05F_READER_CHILD_SOURCE = """
import json
import os
import sqlite3
import sys
from urllib.parse import parse_qsl, unquote, urlsplit


def _abnormal_exit(exc_type, exc_value, exc_tb):
    # No-log/no-traceback boundary on EVERY abnormal exit path: an
    # unhandled exception prints only the fixed role line and the
    # exception class name — no message, traceback, argument, host,
    # log, or the secret marker can ever reach this child's output.
    sys.stderr.write(
        "V3-05F-CHILD abnormal-exit role=reader class="
        + exc_type.__name__
        + "\\n"
    )


sys.excepthook = _abnormal_exit

db_path, state_root, isolated_cwd, repo_root, secret = sys.argv[1:6]

state_prefix = os.path.normcase(os.fsdecode(state_root)) + os.sep
repo_prefix = os.path.normcase(os.fsdecode(repo_root)) + os.sep

state_opens = []
repo_opens = []
socket_events = []


def _readonly_sqlite_path(target):
    # Fail-closed gate for the sqlite3.connect audit event: pinned
    # Python 3.12's read-only SQLite connection is NOT a Python
    # ``open`` — an isolated ``sqlite3.connect(uri=True)`` with the
    # read-only URI emits the ``sqlite3.connect`` audit event with
    # exactly that URI as args[0] and then ``sqlite3.connect/handle``,
    # and no ``open`` event at all — so an ``open``-only hook cannot
    # see this reader's own store read. Given only the database
    # argument, return the normalized filesystem path of a strictly
    # read-only ``file:`` URI or None: anything malformed, non-file,
    # non-local-host, or writable (a missing mode, a second mode, or
    # any mode other than SQLite's sole read-only ``ro``) is ignored,
    # never counted as a state read. Parsing and percent-decoding use
    # the standard-library URI parser/decoder only, and only the
    # decoded, normalized path is ever returned — never the URI, its
    # query text, a connection object, or any SQLite content.
    if not isinstance(target, str):
        return None
    try:
        split = urlsplit(target)
        params = parse_qsl(split.query, keep_blank_values=True)
        modes = [value for key, value in params if key == "mode"]
        if (
            split.scheme != "file"
            or split.netloc not in ("", "localhost")
            or modes != ["ro"]
            or not split.path
        ):
            return None
        return os.path.normcase(os.fsdecode(unquote(split.path)))
    except (TypeError, ValueError):
        return None


def _audit(event, args):
    if event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            if normalized.startswith(state_prefix):
                state_opens.append(normalized)
            elif normalized.startswith(repo_prefix):
                repo_opens.append(normalized)
    elif event == "sqlite3.connect":
        # Observe only the database argument of the connection event —
        # never the sqlite3.connect/handle connection object — and only
        # through the read-only URI gate above; every other target is
        # simply not a state read (fail closed).
        target = args[0] if args else None
        normalized = _readonly_sqlite_path(target)
        if normalized is not None:
            if normalized.startswith(state_prefix):
                state_opens.append(normalized)
            elif normalized.startswith(repo_prefix):
                repo_opens.append(normalized)
    elif event in (
        "socket.connect",
        "socket.bind",
        "socket.listen",
    ):
        socket_events.append(event)


sys.addaudithook(_audit)

# No network and no credential-bearing name ever reaches the fresh
# reader: PREFECT_* overrides and credential-like names are removed
# before any use, with only NAMES (presence metadata) reported, never
# values — the parent pre-filters the same tokens, so this second
# layer must find nothing and its empty report is the assertion
# surface.
payload = {"role": "reader", "exit_code": 1}
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
credential_name_tokens = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE",
    "CREDENTIAL",
    "API_KEY",
    "APIKEY",
    "WALLET",
    "MNEMONIC",
    "SEED",
)
credential_names = sorted(
    name
    for name in os.environ
    if any(token in name.upper() for token in credential_name_tokens)
)
for name in credential_names:
    del os.environ[name]
payload["credential_names_scrubbed"] = credential_names
os.chdir(isolated_cwd)


# The fixed allowlist of persisted state names this safe reader may
# ever return (V3-05G review): the pinned engine writes exactly these
# names on the terminal rows this reader exists to observe —
# "Completed" on a completed run, "Failed" on a failed one, and the
# fixed "TimedOut" name the pinned task engine settles a
# declared-timeout-interrupted task run into — so a row carrying any
# other persisted state name fails the whole read closed instead of
# being surfaced. The one additive V3-05G restart-before-claim name
# is the fixed "Scheduled" the pinned scheduler writes on the
# not-yet-claimed SCHEDULED row restart phase A observes through this
# same reader; that row's nonterminality is proven separately by the
# asserted SCHEDULED state type and zero task-run rows, never by this
# name, and no other nonterminal name is admitted.
_STATE_NAME_ALLOWLIST = frozenset(
    ("Completed", "Failed", "Scheduled", "TimedOut")
)


def _safe_state_name(value):
    name = str(value or "")
    if name not in _STATE_NAME_ALLOWLIST:
        raise ValueError(
            "a persisted run row carries a state name outside the "
            "fixed reader allowlist; the read fails closed"
        )
    return name


def _snapshot():
    connection = sqlite3.connect(
        "file:" + str(db_path) + "?mode=ro", uri=True
    )
    try:
        counts = {
            table: connection.execute(
                "select count(*) from " + table
            ).fetchone()[0]
            for table in (
                "flow",
                "flow_run",
                "task_run",
                "deployment",
                "deployment_schedule",
            )
        }
        flow_names = [
            str(row[0])
            for row in connection.execute(
                "select name from flow"
            ).fetchall()
        ]
        flow_runs = [
            {
                "flow_run_id": str(row[0]),
                "name": str(row[1]),
                "state_type": str(row[2]),
                # The one additive safe provenance field (V3-05G
                # review): the persisted terminal state NAME of this
                # run, copied from the same row and allowlisted
                # fail-closed above — never a message, state payload,
                # result, or log.
                "state_name": _safe_state_name(row[3]),
                "expected_start_time_utc": str(row[4]),
                # The one additive safe integer (V3-05G): the
                # engine-recorded attempt count of this run, copied
                # from the same row this query already returns.
                "run_count": int(row[5]),
            }
            for row in connection.execute(
                "select id, name, state_type, state_name,"
                " expected_start_time, run_count from flow_run"
            ).fetchall()
        ]
        task_runs = [
            {
                "task_run_id": str(row[0]),
                "name": str(row[1]),
                "state_type": str(row[2]),
                # The same one additive safe provenance field (V3-05G
                # review): the persisted terminal task state NAME —
                # the one datum that distinguishes the pinned engine's
                # fixed "TimedOut" name of a declared-timeout
                # interruption from an ordinary "Failed" — copied from
                # the same row and allowlisted fail-closed above,
                # never a message, state payload, result, or log.
                "state_name": _safe_state_name(row[3]),
                "flow_run_id": str(row[4]),
                # The same one additive safe integer (V3-05G): exactly
                # the recorded task attempt count — never a state
                # history, parameter, result, message, or log.
                "run_count": int(row[5]),
            }
            for row in connection.execute(
                "select id, name, state_type, state_name, flow_run_id,"
                " run_count from task_run"
            ).fetchall()
        ]
    finally:
        connection.close()
    return {
        "counts": counts,
        "flow_names": flow_names,
        "flow_runs": flow_runs,
        "task_runs": task_runs,
    }


try:
    first = _snapshot()
    second = _snapshot()
    payload["counts_before"] = first["counts"]
    payload["counts_after"] = second["counts"]
    payload["records"] = {
        "flow_names": first["flow_names"],
        "flow_runs": first["flow_runs"],
        "task_runs": first["task_runs"],
    }
    payload["second_read_identical"] = first == second
    payload["exit_code"] = 0
except BaseException as error:
    payload["error"] = type(error).__name__
    payload["exit_code"] = 1

payload["cwd"] = os.getcwd()
payload["state_opens"] = sorted(set(state_opens))
payload["repo_opens"] = sorted(set(repo_opens))
payload["socket_events"] = sorted(set(socket_events))
text = json.dumps(payload, default=str)
if secret in text:
    print("V3-05F-READER-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-05F-CHILD reader " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""


#: Ambient credential-bearing environment names never reach a 05F
#: child; presence metadata (names only) may be asserted, never
#: values. PREFECT_* overrides are removed by the same parent-side
#: filter (each child re-scrubs defensively before its first import
#: and reports the names it found — which must be none).
_V3_05F_CREDENTIAL_NAME_TOKENS = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE",
    "CREDENTIAL",
    "API_KEY",
    "APIKEY",
    "WALLET",
    "MNEMONIC",
    "SEED",
)


def _v3_05f_unsafe_env_name(name: str) -> bool:
    if name.startswith("PREFECT_"):
        return True
    upper = name.upper()
    return any(token in upper for token in _V3_05F_CREDENTIAL_NAME_TOKENS)


def _v3_05f_child_status(
    role: str,
    returncode: int,
    payload: object,
    allowed_stages: tuple = _V3_05F_PAYLOAD_STAGE_LABELS,
) -> str:
    """One bounded, secret-free status line for a failed 05F child.

    Takes the child's return code as a cached plain integer — never
    the ``Popen``/``CompletedProcess`` object — and never raw child
    output: the no-log/no-traceback boundary holds on failure
    surfaces too. A surfaced failure carries only the fixed role
    label, the integer return code, whether the fixed child result
    marker parsed, and — when the child reported them — its fixed
    allowlisted payload stage (exactly one parent-side literal
    label, else the fixed ``unknown`` token) and its fixed safe
    payload error class, length-bounded and secret-redacted. No log,
    traceback, message, argv, or host from a child can reach a test
    failure through this path, and the callers assert only those
    cached integers so pytest's assertion rewriting can never render
    a process-object chain (whose ``args`` embed the fixture secret).
    """

    # ``allowed_stages`` (see the signature default) is an optional,
    # default-preserving sanitation allowlist: every 05F/05G caller
    # keeps the frozen default — the exact
    # ``_V3_05F_PAYLOAD_STAGE_LABELS`` tuple — so its behavior is
    # byte-for-byte identical to before the parameter existed, while a
    # later section reusing this shared formatter (V3-06A) passes its
    # OWN exact mirrored stage-allowlist tuple so its own fixed labels
    # render by name instead of the ``unknown`` token. The frozen 05F
    # tuple itself is never extended, and the fixed ``unknown`` token
    # still replaces any stage outside whichever exact tuple the
    # caller supplied.
    parts = [
        "role=" + role,
        "returncode=" + repr(int(returncode)),
        "payload=" + ("present" if payload is not None else "absent"),
    ]
    if isinstance(payload, dict):
        stage = payload.get("stage")
        parts.append(
            "payload_stage="
            + (
                stage
                if stage in allowed_stages
                else "unknown"
            )
        )
        if payload.get("error") is not None:
            error_class = str(payload["error"])[:120].replace(
                FIXTURE_SECRET, "<redacted>"
            )
            parts.append("payload_error_class=" + error_class)
    return "V3-05F child status: " + "; ".join(parts)


def _v3_05f_is_loopback_host(host: object) -> bool:
    """One recorded guard host is a loopback host (IPv4/IPv6)."""

    text = str(host)
    return (
        text in _LOOPBACK_CHILD_HOSTS
        or text == "::ffff:127.0.0.1"
        or text.startswith("127.")
    )


def _read_v3_05f_guard_records(guard_root: Path) -> tuple[list, str]:
    """Parse the inherited guard's JSONL evidence under one temp root.

    Returns the parsed records plus the raw evidence text (the caller
    scans that text for the secret marker once, instead of
    re-reading). Reads only the sibling evidence file beside the
    test-owned guard module inside the scenario's temporary state
    root — never the repository tree.
    """

    evidence_path = guard_root / _V3_05F_GUARD_EVIDENCE_FILE_NAME
    assert evidence_path.is_relative_to(guard_root), evidence_path
    assert evidence_path.is_file(), sorted(
        entry.name for entry in guard_root.iterdir()
    )
    text = evidence_path.read_text(encoding="utf-8", errors="replace")
    records = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            records.append(json.loads(line))
    return records, text


def _v3_05f_guard_start_records(guard_root: Path) -> list | None:
    """The guard's per-process ``start`` records, for cleanup ownership.

    A lenient sibling of ``_read_v3_05f_guard_records`` used only on
    cleanup paths, where an unreadable or unparsable evidence file must
    fail the cleanup proof CLOSED instead of raising: it returns the
    parsed ``start`` records, or ``None`` when the fixed evidence file
    beside the test-owned guard module cannot be read or any of its
    lines cannot be parsed. Reads only inside the scenario's temporary
    state root, never the repository tree.
    """

    evidence_path = guard_root / _V3_05F_GUARD_EVIDENCE_FILE_NAME
    try:
        text = evidence_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    records = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        if record.get("event") == "start":
            records.append(record)
    return records


def _v3_05f_proc_pid_facts(pid: int) -> dict:
    """Exact-PID ``/proc`` facts: state, group, start-time ticks.

    One process only — never an enumeration of other processes.
    ``start_time_ticks`` is field 22 of ``/proc/<pid>/stat`` — the
    kernel start-time ticks the guard records at interpreter startup
    and the reuse-proof identity datum every ownership decision
    compares. Command text is deliberately NOT collected here: it is
    not a termination identity (an unrelated reused pid can reproduce
    it) and the guard's own recorded 160-byte argv prefix is the only
    command-text datum the scenario ever reads, for the role
    assertions alone.

    Fail-closed observation states: ``state`` is ``"gone"`` ONLY on
    confirmed absence — the open raised ``FileNotFoundError``
    (``ENOENT``), so no ``/proc`` entry exists for the pid — and a
    confirmed zombie is reported by its own state letter ``Z`` for
    the caller to decide. Every other failure to observe the exact
    pid — a permission denial, a transient I/O error, or any other
    ``OSError`` on the open or the read, or a malformed or truncated
    ``stat`` payload whose state letter, process group, or start-time
    ticks cannot be parsed — keeps the fixed sentinel state
    ``"unverifiable"``: the process was not observed reaped, so no
    caller may classify it gone, signal it, or count it toward a
    cleanup proof.
    """

    facts = {
        "pid": int(pid),
        "state": "unverifiable",
        "pgrp": None,
        "start_time_ticks": None,
    }
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            payload = handle.read()
    except OSError as error:
        # Confirmed absence only: ENOENT from the open proves no
        # /proc entry exists for this pid. A permission denial, a
        # transient I/O error, or any other OSError proves nothing
        # about liveness — the exact pid stays "unverifiable",
        # never "gone".
        if (
            isinstance(error, FileNotFoundError)
            or error.errno == errno.ENOENT
        ):
            facts["state"] = "gone"
        return facts
    fields = payload.decode("utf-8", "replace").rpartition(")")[2].split()
    if not fields:
        # A malformed or empty stat payload for an extant pid: no
        # state letter was observed, so nothing about it is provable.
        return facts
    facts["state"] = fields[0]
    if len(fields) > 2:
        try:
            facts["pgrp"] = int(fields[2])
        except ValueError:
            facts["pgrp"] = None
    if len(fields) > 19:
        try:
            facts["start_time_ticks"] = int(fields[19])
        except ValueError:
            facts["start_time_ticks"] = None
    return facts


def _v3_05f_owned_pid_classification(
    record: dict, direct_pid: int
) -> tuple:
    """Classify one guard-recorded pid against the exact owned tree.

    The termination-safety identity is pid + Linux ``/proc``
    start-time ticks (field 22), recorded by the guard at interpreter
    startup from ``/proc/self`` — never command text: an unrelated
    process that reuses a pid cannot reproduce the original start
    time, while it could trivially reproduce an argv prefix. The
    recorded 160-byte argv prefix stays in the guard evidence for the
    role assertions only (uvicorn / ``prefect.engine``); it is not a
    signal-safety proof and this classification never reads it.

    Returns ``(status, facts)`` where status is one fixed value:

    - ``"gone"`` — confirmed absence only: the ``/proc`` stat open
      raised ``ENOENT``, or the stat's own state letter is ``Z`` (a
      zombie holds no file handle and cannot keep a state root in
      use);
    - ``"in-group"`` — alive inside the direct child's own process
      group, the one group this parent created through
      ``start_new_session``, so the single group SIGKILL owns it;
    - ``"reused-unrelated"`` — alive outside the group and the live
      ``/proc`` start-time ticks differ from the recorded ones, so
      the pid provably belongs to some other process now (PID reuse)
      and must never be signalled or counted as an owned leak;
    - ``"detached-verified"`` — alive outside the group and the live
      start-time ticks equal the recorded ones (one pid cannot carry
      the same start time twice within a boot), so the recorded
      process itself is still live at that pid: the ONLY shape that
      may ever be considered for exact-handle termination;
    - ``"unverifiable"`` — the exact pid could not be proven gone,
      group-owned, reused, or verified: a guard record carrying no
      integer start-time ticks, or a live ``/proc`` stat that could
      not be read or fully parsed (permission denial, transient I/O
      error, malformed or truncated fields, a missing or unparseable
      start-time for an extant pid). Never signalled and never
      counted toward a cleanup proof; the proof fails closed
      instead.
    """

    facts = _v3_05f_proc_pid_facts(record["pid"])
    if facts["state"] in ("gone", "Z"):
        return "gone", facts
    if (
        facts["state"] == "unverifiable"
        or facts["pgrp"] is None
        or facts["start_time_ticks"] is None
    ):
        # The stat was unreadable (any OSError other than confirmed
        # ENOENT absence) or partially unparseable: no group-membership
        # or start-time identity proof is possible, so this pid can
        # never be classified gone, in-group, reused, or verified —
        # fail closed.
        return "unverifiable", facts
    if facts["pgrp"] == direct_pid:
        return "in-group", facts
    recorded_start = record.get("start_time_ticks")
    if isinstance(recorded_start, bool) or not isinstance(
        recorded_start, int
    ):
        return "unverifiable", facts
    if facts["start_time_ticks"] is None:
        return "unverifiable", facts
    if facts["start_time_ticks"] != recorded_start:
        return "reused-unrelated", facts
    return "detached-verified", facts


def _v3_05f_verified_pidfd(record: dict) -> int | None:
    """Open a pidfd pinned to the exact recorded process identity.

    The exact-handle sequence that makes exact-pid termination safe
    against the PID-reuse race a bare ``os.kill(pid, SIGKILL)`` after
    a ``/proc`` comparison cannot close: open the pidfd FIRST — from
    that moment the handle refers to one exact kernel process object
    and no later pid reuse can retarget it — then, while holding the
    handle, verify that the live ``/proc`` start-time ticks of the pid
    still equal the ticks the guard recorded at interpreter startup.
    Only a handle opened and verified this way is ever signalled, and
    only through ``signal.pidfd_send_signal`` on the handle itself.
    Returns the open pidfd for the caller to close, or ``None`` —
    fail closed, never signal — when pidfd support is unavailable on
    this runtime/kernel, the open fails for any reason (including the
    candidate exiting first), or the start-time identity cannot be
    verified against the record: an unreadable, malformed, or
    truncated live ``/proc`` stat yields no live ticks, so it can
    never verify.
    """

    pid = record.get("pid")
    recorded_start = record.get("start_time_ticks")
    if (
        not isinstance(pid, int)
        or isinstance(recorded_start, bool)
        or not isinstance(recorded_start, int)
    ):
        return None
    try:
        pidfd = os.pidfd_open(pid)
    except (AttributeError, OSError):
        return None
    try:
        if (
            _v3_05f_proc_pid_facts(pid)["start_time_ticks"]
            != recorded_start
        ):
            os.close(pidfd)
            return None
        return pidfd
    except BaseException:
        os.close(pidfd)
        raise


def _v3_05f_cleanup_fact(pid: int, status: str, facts: dict) -> str:
    """One fixed PID/state/verification fact for a cleanup failure.

    Only the integer pid, the fixed classification, the ``/proc``
    state letter, and the process group id — never a cmdline, argv
    prefix, start-time value, host, output, or any secret-bearing
    surface.
    """

    return (
        "pid="
        + str(pid)
        + " identity="
        + status
        + " state="
        + str(facts["state"])
        + " pgrp="
        + ("unknown" if facts["pgrp"] is None else str(facts["pgrp"]))
    )


def _v3_05f_wait_owned_identity_settled(
    record: dict, direct_pid: int, timeout: float
) -> tuple:
    """Bounded identity-aware wait for one recorded owned process.

    Polls the start-time classification of one guard ``start`` record
    until it settles: ``"gone"`` (confirmed absence only — the stat
    open raised ``ENOENT``, or a zombie's own state letter, since a
    zombie holds no handle), ``"reused-unrelated"`` (the pid provably
    belongs to another process now — not ours, not an owned leak —
    with the reuse proven by ``/proc`` start-time ticks, never
    inferred from command text), or ``"in-group"`` (the exact-group
    drain gate owns it). An ``"unverifiable"`` classification (an
    unreadable, malformed, or partially unparseable ``/proc`` stat)
    never settles: the wait runs to its bounded deadline and returns
    it as unsettled, so the caller's cleanup proof fails closed
    instead of mistaking an unobservable process for a reaped one.
    Returns ``(settled, status, facts)`` with the last classification
    on timeout. Verification only: never signals anything.
    """

    deadline = time.monotonic() + timeout
    while True:
        status, facts = _v3_05f_owned_pid_classification(
            record, direct_pid
        )
        if status in ("gone", "reused-unrelated", "in-group"):
            return True, status, facts
        if time.monotonic() >= deadline:
            return False, status, facts
        time.sleep(0.2)


def _v3_05f_guarded_descendants_gone_after_natural_exit(
    guard_root: Path, direct_pid: int
) -> tuple:
    """Bounded verification that every guarded descendant is gone.

    For each guard ``start`` record other than the direct child, a
    finite monotonic bounded wait until the recorded identity settles
    — ``"gone"``, or ``"reused-unrelated"`` with the reuse proven by
    comparing the guard's recorded Linux ``/proc`` start-time ticks
    against the live value (never inferred from command text) —
    skipping ``"in-group"`` members, which the caller's exact-group
    drain gate owns. Returns ``(ok, facts)``; ``facts`` carries only
    fixed PID/state lines for identities that stayed live or
    unverifiable. This is verification only: it never signals
    anything.
    """

    records = _v3_05f_guard_start_records(guard_root)
    if records is None:
        return False, [
            "guard start evidence unreadable after the natural exit; "
            "detached descendant ownership unprovable"
        ]
    problems: list = []
    for record in records:
        pid = record.get("pid")
        if not isinstance(pid, int) or pid == direct_pid:
            continue
        settled, status, facts = _v3_05f_wait_owned_identity_settled(
            record, direct_pid, _V3_05F_OWNED_GROUP_DRAIN_SECONDS
        )
        if not settled:
            problems.append(_v3_05f_cleanup_fact(pid, status, facts))
    return (not problems), problems


class _V3_05FCleanupProof:
    """Per-scenario proof that every exact owned process was reaped.

    The spawn helpers keep this ``True`` and flip it to ``False``
    exactly when a timeout or natural-exit cleanup path cannot prove
    every exact owned process reaped. The owning test then deliberately
    leaves the temporary state root in place — evidence for the
    retained process — instead of removing a root that may still be in
    use, while the already-failed scenario explains why with fixed
    PID/state facts only.
    """

    def __init__(self) -> None:
        self.root_released = True


def _spawn_v3_05f_child(
    *,
    source: str,
    role: str,
    arguments: list,
    spawn_cwd: Path,
    temp_root: Path,
    deadline_seconds: int,
    cleanup_proof: _V3_05FCleanupProof,
    guard_root: Path | None = None,
    result_mark: str = _V3_05F_CHILD_RESULT_MARK,
) -> tuple:
    """Run one 05F child under the isolation protocol and parse it.

    The child starts in its own session, so the exact owned process
    group — the child plus every descendant it keeps in that group
    (the ephemeral API server, per the 05D-probed membership) — can be
    terminated with ONE group SIGKILL on timeout. Because this test
    tolerates only one detached descendant shape (Prefect may start
    the flow-run engine in its own session), the timeout branch also
    terminates every guard-recorded descendant sitting OUTSIDE that
    group strictly through an exact pidfd handle: the guard recorded
    each guarded process's Linux ``/proc`` start-time ticks at
    interpreter startup, the parent opens ``os.pidfd_open`` for the
    candidate (a handle pinned to one exact kernel process object
    that no later PID reuse can retarget), re-verifies the live
    start-time identity while holding that handle, and delivers the
    SIGKILL only through ``signal.pidfd_send_signal`` on the handle
    itself — never a bare ``os.kill`` by pid, never an unverified
    identity, an unrelated group, or anything else. When pidfd support
    or the identity evidence is unavailable, the candidate is NOT
    signalled: the cleanup proof fails closed and the temporary root
    is preserved. The direct child is then reaped through its
    retained handle with a bounded monotonic ``wait`` independent of
    pipe EOF, and every signalled identity is bounded-waited settled
    gone-or-provably-reused by the same start-time identity. No
    unrelated process or port is ever swept.

    After a NATURAL exit the same exact group is verified empty plus
    every guard-recorded detached identity verified gone or provably
    reused — the reuse proven by comparing the recorded start-time
    ticks against the live ``/proc`` value, never by command text
    (bounded monotonic waits, fixed PID/state facts, never a signal)
    — before the caller reads the store or removes the temporary
    root. Any cleanup proof failure — timeout or natural exit — flips
    ``cleanup_proof.root_released`` so the owning test preserves the
    temporary state root instead of removing one possibly still in
    use.

    ``guard_root`` pins the child's PYTHONPATH to exactly one
    test-owned temporary guard directory (replacing, never extending,
    any ambient PYTHONPATH), so the child and every Python process it
    starts import the inherited sitecustomize guard at interpreter
    startup; ``None`` leaves the environment unmodified (the reader
    child never starts Prefect or any process of its own and needs no
    guard — for it the single group kill plus direct-child reap is the
    complete ownership proof).

    ``temp_root`` pins the copied environment's ``TMPDIR`` to exactly
    one test-owned temporary root (replacing, never extending, any
    ambient ``TMPDIR`` value): the pinned Prefect 3.8.8
    ``Runner.__init__`` resolves its storage directory through
    ``Path(tempfile.gettempdir()) / "runner_storage" / str(uuid4())``
    at construction, and that directory's ``mkdir`` is the FIRST
    operation inside the pinned ``Runner.__aenter__`` — before the
    loop, client, or any other setup milestone — so without the pin
    the executor (and, through inheritance, the ephemeral API and
    flow-run engine descendants) would create runner temp storage
    under the runner environment's shared temp location, which need
    not be writable (ADR review appendix item 17). With the pin every
    ``tempfile``-resolved temporary path of the owned tree stays
    inside the scenario's isolated state root, the executor proves
    the pinned Runner's resolved temp directory beneath that root
    immediately after construction, and the scenario's existing
    state-root removal covers the created directory too. Only this
    scenario's children are created by this function, so the pin
    affects no other process.

    Failure surfaces carry no raw child output: the timeout branch
    reports only fixed facts — the role, the bounded deadline, the
    signal kinds and counts, the direct child's integer return code,
    and, when the proof fails, fixed PID/state/verification facts. If
    the output a bounded post-kill drain recovers contains the fixture
    secret marker, the test fails explicitly with a fixed message
    instead of surfacing or silently discarding it; and a drain that
    times out or fails is itself an unproven owned-tree cleanup — a
    surviving stdout/stderr pipe holder may be a non-Python descendant
    no guard record covers, so the proof fails closed with a fixed
    diagnostic (no raw output), the secret-marker check applies only
    to output actually recovered, the temporary state root is
    preserved, and the unknown holder is never discovered or
    signalled.
    """

    environment = {
        name: value
        for name, value in os.environ.items()
        if not _v3_05f_unsafe_env_name(name)
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    # The runner-temp isolation pin (ADR review appendix item 17): the
    # copied environment's TMPDIR is REPLACED — never extended — with
    # the scenario's explicit temporary root, because the pinned
    # Prefect 3.8.8 Runner constructor resolves its storage directory
    # through tempfile.gettempdir() and that directory's mkdir is the
    # first operation inside Runner.__aenter__, so every executor,
    # API-server, and flow-run-engine temporary path resolved through
    # the tempfile machinery stays inside the isolated state root
    # instead of a runner-environment shared temp location that need
    # not be writable.
    environment["TMPDIR"] = str(temp_root)
    if guard_root is not None:
        environment["PYTHONPATH"] = str(guard_root)
    process = subprocess.Popen(
        [sys.executable, "-c", source, *arguments],
        cwd=spawn_cwd,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=deadline_seconds)
    except subprocess.TimeoutExpired:
        # Exact timeout ownership (ADR appendix): one SIGKILL to the
        # direct child's own group (the group id IS this child's pid,
        # created by this parent's start_new_session and still
        # reserved by the un-reaped child), then one SIGKILL per
        # VERIFIED detached guard-recorded identity delivered through
        # an exact pidfd handle pinned to that identity, then an
        # explicit bounded reaping of the direct child through its
        # retained handle — never a communicate-only wait, so a
        # surviving pipe holder cannot fake a reaped child.
        # Unverified or unpinnable identities are never signalled; the
        # cleanup proof fails closed instead.
        import signal as signal_module

        proof = True
        facts_lines: list = []
        group_signal = "group-sigkill"
        try:
            os.killpg(process.pid, signal_module.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # The owned group is unreachable: signal the retained
            # direct-child handle alone, never any other group, and
            # let the bounded drain waits below prove what survived.
            try:
                process.kill()
                group_signal = "direct-child-sigkill-fallback"
            except (ProcessLookupError, PermissionError):
                group_signal = "already-exited"
        # Guard start records (not bare pids) whose recorded identity
        # was SIGKILLed through a verified pidfd handle.
        signalled_detached: list = []
        if guard_root is not None:
            records = _v3_05f_guard_start_records(guard_root)
            if records is None:
                proof = False
                facts_lines.append(
                    "guard start evidence unreadable at timeout; "
                    "detached descendant ownership unprovable"
                )
            else:
                for record in records:
                    pid = record.get("pid")
                    if not isinstance(pid, int) or pid == process.pid:
                        continue
                    status, facts = _v3_05f_owned_pid_classification(
                        record, process.pid
                    )
                    if status in ("gone", "reused-unrelated"):
                        # Already exited, or provably no longer the
                        # recorded identity (start-time mismatch —
                        # PID reuse): never signalled, never an owned
                        # leak.
                        continue
                    if status == "in-group":
                        # Owned by the single group SIGKILL above.
                        continue
                    if status == "unverifiable":
                        proof = False
                        facts_lines.append(
                            _v3_05f_cleanup_fact(pid, status, facts)
                        )
                        continue
                    # status == "detached-verified": the one allowed
                    # detached shape — terminate through an exact
                    # pinned handle, never a bare os.kill(pid, ...):
                    # between the classification above and a bare
                    # signal the pid could be reused by an unrelated
                    # process, while a pidfd stays pinned to the one
                    # exact kernel process object it was opened for
                    # and is re-verified against the recorded
                    # start-time ticks before any signal.
                    pidfd = _v3_05f_verified_pidfd(record)
                    if pidfd is None:
                        # No pidfd support, an unopenable handle, or
                        # an unverifiable start-time identity: fail
                        # closed — do not signal — unless the
                        # candidate has since exited, been provably
                        # reused, or proven to sit in the already
                        # killed group (no signal is needed then).
                        recheck_status, recheck_facts = (
                            _v3_05f_owned_pid_classification(
                                record, process.pid
                            )
                        )
                        if recheck_status in (
                            "gone",
                            "reused-unrelated",
                            "in-group",
                        ):
                            continue
                        proof = False
                        facts_lines.append(
                            _v3_05f_cleanup_fact(
                                pid,
                                "detached-handle-unavailable",
                                recheck_facts,
                            )
                        )
                        continue
                    delivered = False
                    try:
                        signal_module.pidfd_send_signal(
                            pidfd, signal_module.SIGKILL
                        )
                        delivered = True
                    except ProcessLookupError:
                        # The pinned process exited between the
                        # verification and the signal; the handle
                        # guaranteed the target was never an
                        # unrelated reused pid.
                        pass
                    except (AttributeError, OSError):
                        # pidfd signal delivery unavailable at call
                        # time: fail closed — the candidate was never
                        # signalled, and a bare-pid signal is never
                        # the fallback.
                        proof = False
                        facts_lines.append(
                            _v3_05f_cleanup_fact(
                                pid,
                                "detached-signal-unavailable",
                                _v3_05f_proc_pid_facts(pid),
                            )
                        )
                    finally:
                        os.close(pidfd)
                    if delivered:
                        signalled_detached.append(record)
        direct_child_reaped = True
        try:
            process.wait(timeout=_V3_05F_TIMEOUT_REAP_SECONDS)
        except subprocess.TimeoutExpired:
            direct_child_reaped = False
            proof = False
        # Bounded output drain for the fixed secret-marker check only;
        # the output itself is never surfaced. A timed-out or failed
        # drain means some process STILL holds the stdout/stderr pipes
        # open after the kills above — and a non-Python detached
        # holder would never be guard-recorded, so neither the group
        # settle wait nor the tracked detached waits could prove it
        # gone, and removing the root under it would be unsafe. Treat
        # an unproven pipe EOF as an unproven owned-tree cleanup: fail
        # the proof closed with one fixed diagnostic (never raw
        # output), run the secret-marker check only on output
        # actually recovered, and never discover or signal the
        # unknown holder.
        stdout, stderr = "", ""
        try:
            stdout, stderr = process.communicate(
                timeout=_V3_05F_TIMEOUT_DRAIN_SECONDS
            )
        except (subprocess.TimeoutExpired, ValueError, OSError):
            stdout, stderr = "", ""
            proof = False
            facts_lines.append(
                "bounded output drain did not prove stdout/stderr pipe "
                "EOF within "
                + str(_V3_05F_TIMEOUT_DRAIN_SECONDS)
                + " s; a surviving pipe holder may be unrecorded"
            )
        output_secret_present = FIXTURE_SECRET in (
            (stdout or "") + (stderr or "")
        )
        group_drained = _wait_interruption_group_reaped(
            process.pid, _V3_05F_OWNED_GROUP_DRAIN_SECONDS
        )
        if not group_drained:
            proof = False
            facts_lines.append(
                "owned group still held live members: "
                + json.dumps(
                    _interruption_group_members(process.pid)
                )
            )
        for record in signalled_detached:
            # Identity-aware settle wait: the recorded process is
            # proven gone, or its pid is provably reused by another
            # process (start-time mismatch). A plain pid-liveness
            # wait could misread a reused unrelated pid as a
            # surviving owned process; reuse here is not an owned
            # leak, and the start-time comparison is what
            # distinguishes the two.
            settled, status, facts = _v3_05f_wait_owned_identity_settled(
                record, process.pid, _V3_05F_OWNED_GROUP_DRAIN_SECONDS
            )
            if not settled:
                proof = False
                facts_lines.append(
                    _v3_05f_cleanup_fact(
                        record["pid"],
                        "detached-verified-signalled",
                        facts,
                    )
                )
        # Set the root-preservation flag BEFORE either failure fires, so
        # the explicit secret-marker failure below can never bypass it
        # and let the caller remove a root an owned process still holds.
        if not proof:
            cleanup_proof.root_released = False
        if output_secret_present:
            pytest.fail(
                "the V3-05F "
                + role
                + " child's captured output contained the fixture "
                "secret marker at timeout; nothing is surfaced"
            )
        if not proof:
            pytest.fail(
                "the V3-05F "
                + role
                + " child exceeded the bounded "
                + str(deadline_seconds)
                + " s monotonic deadline and its exact owned tree "
                "could not be proven reaped (direct child reaped: "
                + str(direct_child_reaped)
                + "; group signal: "
                + group_signal
                + "; fixed PID/state facts: "
                + "; ".join(facts_lines)
                + "); the temporary state root is preserved; no "
                "child output is surfaced"
            )
        pytest.fail(
            "the V3-05F "
            + role
            + " child exceeded the bounded "
            + str(deadline_seconds)
            + " s monotonic deadline; its exact owned process group "
            "was terminated with one SIGKILL, "
            + str(len(signalled_detached))
            + " verified detached descendant(s) were terminated "
            "through an exact pidfd handle, and its direct child was "
            "reaped through its retained handle (direct-child "
            "returncode after kill: "
            + repr(process.returncode)
            + "); no child output is surfaced"
        )
    # Natural-exit owned-process gates: the child was made its own
    # group leader by start_new_session, so after it returns naturally
    # the parent bounded-waits — a finite monotonic deadline through
    # this module's existing exact-group /proc helpers — until that
    # one group holds no live member, and, when the child ran under
    # the inherited guard, bounded-waits every guard-recorded detached
    # identity (the census tolerates only Prefect starting the
    # flow-run engine in its own session) until each is gone or
    # provably no longer the recorded identity (a start-time mismatch
    # — PID reuse, never inferred from command text). A
    # remaining live owned process is a test failure carrying fixed
    # PID/state facts only, and it preserves the temporary state root;
    # this path never signals anything (the group SIGKILL and the
    # pidfd-delivered kills stay confined to the timeout branch
    # above), so an unverified process can never be swept.
    group_drained = _wait_interruption_group_reaped(
        process.pid, _V3_05F_OWNED_GROUP_DRAIN_SECONDS
    )
    detached_gone, detached_facts = True, []
    if guard_root is not None:
        detached_gone, detached_facts = (
            _v3_05f_guarded_descendants_gone_after_natural_exit(
                guard_root, process.pid
            )
        )
    if not group_drained or not detached_gone:
        cleanup_proof.root_released = False
        pytest.fail(
            "the V3-05F "
            + role
            + " child exited naturally but its exact owned processes "
            "could not all be proven gone after "
            + str(_V3_05F_OWNED_GROUP_DRAIN_SECONDS)
            + " s (no signal was sent); fixed PID/state facts: "
            + "; ".join(
                [
                    "owned group members: "
                    + json.dumps(
                        _interruption_group_members(process.pid)
                    )
                ]
                + detached_facts
            )
            + "; the temporary state root is preserved"
        )
    result = subprocess.CompletedProcess(
        process.args, process.returncode, stdout, stderr
    )
    # ``result_mark`` lets a later section that reuses this exact spawn,
    # guard, timeout-ownership, and natural-exit machinery (V3-06A)
    # carry its own fixed child result-marker prefix; every 05F/05G
    # caller keeps the frozen default.
    marker = result_mark + role + " "
    payload = None
    for line in result.stdout.splitlines():
        if line.startswith(marker):
            payload = json.loads(line[len(marker):])
    return result, payload, process.pid


def _v3_05f_prepare_scenario_guard(state_root: Path) -> Path:
    """Write the inherited descendant guard and prove its literals.

    The exact preparation the 05F bounded scheduled-execution body
    froze, verbatim in one helper so the V3-05G restart scenario — two
    executor phases sharing one temporary root — prepares the SAME
    guard under the SAME literal-honesty assertions instead of a
    drifting copy: create the scenario's temporary guard directory,
    write the guard module, and prove the parent-side literals its
    assertions rely on — the evidence file name, the fixed
    fail-closed exit code, the fixed expected-refusal event name whose
    recorded span must raise OSError, and every fixed executor stage
    label — stay present in the frozen sources. Returns the guard
    directory.
    """

    guard_root = state_root / _V3_05F_GUARD_DIR_NAME
    guard_root.mkdir()
    (guard_root / _V3_05F_GUARD_MODULE_FILE_NAME).write_text(
        _V3_05F_DESCENDANT_GUARD_SOURCE, encoding="utf-8"
    )
    # The guard records into a file name fixed inside its own source
    # and fails closed through a fixed exit code; keep both literals
    # honest against the parent-side assertions that rely on them.
    assert _V3_05F_GUARD_EVIDENCE_FILE_NAME in (
        _V3_05F_DESCENDANT_GUARD_SOURCE
    )
    assert (
        "_GUARD_EVIDENCE_FAILURE_EXIT_CODE = "
        + str(_V3_05F_GUARD_EVIDENCE_EXIT_CODE)
        in _V3_05F_DESCENDANT_GUARD_SOURCE
    )
    # The pinned Runner control channel's expected-refusal event name
    # (ADR review appendix item 11) stays honest the same way: the
    # parent assertions below rely on this exact fixed literal being
    # the one the guard records for that listener attempt.
    assert (
        '"expected_listener_refusal"'
        in _V3_05F_DESCENDANT_GUARD_SOURCE
    )
    # And the refusal path must raise OSError — never the guard's
    # generic RuntimeError — or the pinned ControlChannel fallback
    # cannot take it and the runner boundary fails as an unexpected
    # RuntimeError. Structural check only (no indentation coupling):
    # the span from the fixed refusal record to the next denial call
    # must contain the OSError raise. Boolean-only assertion operand,
    # per the no-evidence-text-in-assertions rule.
    refusal_record_index = _V3_05F_DESCENDANT_GUARD_SOURCE.index(
        '"expected_listener_refusal"'
    )
    refusal_branch_raises_oserror = "raise OSError(" in (
        _V3_05F_DESCENDANT_GUARD_SOURCE[refusal_record_index:].split(
            "_guard_deny"
        )[0]
    )
    assert refusal_branch_raises_oserror, (
        "the V3-05F guard's expected_listener_refusal path must raise "
        "OSError so the pinned Prefect ControlChannel takes its "
        "documented fallback"
    )
    # The stage locator stays honest against the parent-side
    # allowlist: every fixed label must appear in the executor
    # program, and the program must publish the retained marker in
    # its payload. Boolean/string-literal operands only — no child
    # data is ever rendered by these assertions.
    for stage_label in _V3_05F_PAYLOAD_STAGE_LABELS:
        assert stage_label in _V3_05F_EXECUTOR_CHILD_SOURCE
    assert (
        'payload["stage"] = _stage' in _V3_05F_EXECUTOR_CHILD_SOURCE
    )
    return guard_root


def _run_v3_05f_bounded_execution_scenario(
    *,
    state_root: Path,
    isolated_cwd: Path,
    reader_cwd: Path,
    executor_start: Path,
    db_path: Path,
    cleanup_proof: _V3_05FCleanupProof,
    mode: str,
    expected_terminal_state_type: str,
) -> dict:
    """The complete shared 05F scenario body; the caller owns cleanup.

    Pinned order: the executor child first — fresh-root setup, the
    exact seven scheduler-control env pins before the scheduler
    import, the direct-ORM synthetic fixture, the one-shot E3
    Docket/Worker ``run_at_most`` scheduler step, the single
    test-owned ephemeral API started from one test-owned
    OS-assigned-port ``127.0.0.1:0`` probe with ``PREFECT_API_URL``
    scoped to that exact server for the runner cycle alone (ADR
    review appendix item 12 — the pinned ``get_client()`` would
    otherwise construct a second API process from fixed-port
    8000–8999 executor probes the guard rightly denies), then the
    bounded
    ``Runner.start(run_once=True)`` consumer whose single flow-run
    process calls the fixture port exactly once (the fixed synthetic
    value in the success row, the one fixed controlled exception in
    the failure row) — and only after that whole owned process tree
    has exited and the parent verified its exact owned processes gone
    (the owned process group plus every guard-recorded detached
    identity, through ``cleanup_proof``-aware spawn gates), the fresh
    reader child plus the two independent parent-side read-only store
    observations. The executor is launched with PYTHONPATH pinned to
    the scenario's temporary guard directory, so the inherited
    sitecustomize guard enforces the network boundary in every Python
    process of the tree (executor, ephemeral uvicorn API server,
    flow-run engine) and its JSONL evidence is asserted exactly below:
    exactly one actual listener (the reported API pid/port), zero
    violations and guard errors, and exactly one fixed
    ``expected_listener_refusal`` — the pinned Prefect Runner control
    channel's bind-port-0 loopback listener attempt (ADR review
    appendix item 11), refused before the OS call with an ``OSError``
    the pinned ``ControlChannel.__aenter__`` catches into its
    documented kill-only-cancellation fallback, so the bounded
    ``start(run_once=True)`` cycle proceeds with no second listener.
    That refusal is the control channel's own listener attempt and
    nothing else: the pinned ``get_client()`` executor probes that
    precede it stay ordinary fixed-port denials (never permitted,
    never relabeled), because the one test-owned server plus the
    scoped API URL removes the need for any of them.

    The body is shared unchanged by the 05F success/failure rows and
    the additive 05G retry/timeout rows (the two additive runner
    modes, which only re-route the deployment entrypoint). It returns
    its already-parsed reader payload — whose rows now carry the one
    additive safe integer ``run_count`` (V3-05G) — so a caller may
    assert recorded attempt counts through this same existing safe
    reader; the 05F callers ignore the return value.
    """

    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    semantic_before = (_digest(occurrence), _digest(projection))

    guard_root = _v3_05f_prepare_scenario_guard(state_root)
    executor, executor_payload, executor_pid = _spawn_v3_05f_child(
        source=_V3_05F_EXECUTOR_CHILD_SOURCE,
        role="executor",
        arguments=[
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            str(db_path),
            FIXTURE_SECRET,
            mode,
        ],
        spawn_cwd=executor_start,
        temp_root=state_root,
        deadline_seconds=_V3_05F_EXECUTOR_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
        guard_root=guard_root,
    )
    counts_after_executor = _read_only_schedule_store_counts(state_root)
    reader, reader_payload, _reader_pid = _spawn_v3_05f_child(
        source=_V3_05F_READER_CHILD_SOURCE,
        role="reader",
        arguments=[
            str(db_path),
            str(state_root),
            str(reader_cwd),
            str(PROJECT_ROOT),
            FIXTURE_SECRET,
        ],
        spawn_cwd=reader_cwd,
        temp_root=state_root,
        deadline_seconds=_V3_05F_READER_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
    )
    counts_after_reader = _read_only_schedule_store_counts(state_root)

    # No raw child output and no process object on any failure
    # surface (the no-log/no-traceback boundary): both children's
    # return codes are cached as plain integers FIRST, and every
    # child-status assertion below asserts only those integers with
    # fixed bounded metadata messages — role, integer return code,
    # payload-marker presence, and at most the child's fixed
    # allowlisted payload stage and fixed safe payload error class,
    # secret-redacted. Asserting ``executor.returncode`` (or the
    # reader's) directly would let pytest's assertion rewriting
    # render the whole ``CompletedProcess`` chain — ``args`` embeds
    # the fixture secret — so that operand shape is banned here. The
    # first assertion rejects the guard's fail-closed exit code
    # explicitly, so an unrecordable guard ``start`` or denial event
    # in the executor or ANY of its guarded descendants (the API
    # server dying before health, the flow-run engine becoming
    # CRASHED) fails here unambiguously instead of passing as a
    # normal child exit.
    executor_returncode = executor.returncode
    reader_returncode = reader.returncode
    assert executor_returncode != _V3_05F_GUARD_EVIDENCE_EXIT_CODE, (
        _v3_05f_child_status(
            "executor", executor_returncode, executor_payload
        )
        + "; the inherited descendant guard failed closed because a "
        "guard event could not be recorded"
    )
    assert executor_returncode == 0, _v3_05f_child_status(
        "executor", executor_returncode, executor_payload
    )
    assert reader_returncode == 0, _v3_05f_child_status(
        "reader", reader_returncode, reader_payload
    )
    assert executor_payload is not None, _v3_05f_child_status(
        "executor", executor_returncode, executor_payload
    )
    assert reader_payload is not None, _v3_05f_child_status(
        "reader", reader_returncode, reader_payload
    )
    assert "error" not in executor_payload, executor_payload.get("error")
    assert "error" not in reader_payload, reader_payload.get("error")
    # A successful executor must have traversed every boundary and
    # ended on the final one. Boolean-only operand (the guard-text
    # pattern): the child-controlled stage value itself is never an
    # assertion operand — the fixed status message carries it, as one
    # allowlisted label or the fixed ``unknown`` token.
    executor_final_stage_ok = (
        executor_payload.get("stage") == _V3_05F_FINAL_PAYLOAD_STAGE
    )
    assert executor_final_stage_ok, _v3_05f_child_status(
        "executor", executor_returncode, executor_payload
    )

    # Store-level one-shot shape, proven independently by the parent
    # across the fresh reader: one flow row, one deployment, one
    # schedule, exactly one executed flow-run row with exactly one
    # task-run row (no retry rows), and no reader mutation of any
    # table.
    expected_counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 1,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert counts_after_executor == expected_counts, counts_after_executor
    assert counts_after_reader == counts_after_executor

    # Executor isolation, boundedness, and teardown: no API target
    # configured outside the runner scope, the settings-resolved
    # sqlite store at the exact explicit path, no credential-bearing
    # name reaching the child, one Docket run_at_most strike, the one
    # test-owned ephemeral API started from the test-owned
    # OS-assigned-port loopback probe with the runner cycle's
    # ``PREFECT_API_URL`` scoped to exactly that server and unset
    # again after it, one bounded Runner cycle, every socket
    # destination this executor interpreter touched being loopback,
    # the one owned ephemeral API alive across the whole runner cycle
    # then reaped by its exact retained handle with no second server,
    # the engine disposed, the isolated cwd held, no repository file
    # opened by the executor itself, the owned process group verified
    # empty by the spawn helper after the natural exit, and the single
    # scheduled run materialized inside the bounded window with no
    # successor.
    assert executor_payload["mode"] == mode
    assert executor_payload["api_url"] == "None"
    assert executor_payload["database_url"] == (
        "sqlite+aiosqlite:///" + str(db_path)
    )
    address = urlsplit(executor_payload["server_address"])
    assert address.hostname == "127.0.0.1", address
    assert address.port is not None and address.port > 0
    server_port = address.port
    # The single API listener is bound to exactly the port the
    # test-owned ``127.0.0.1:0`` probe obtained (ADR review appendix
    # item 12), and the runner cycle's scoped API URL is exactly that
    # one server's URL — so the pinned ``get_client()`` connected to
    # the already-started test-owned server rather than constructing
    # a second API process from executor-side fixed-port probes.
    assert executor_payload["server_probe_port"] == server_port, (
        executor_payload["server_probe_port"],
        server_port,
    )
    scoped_url = executor_payload["runner_scoped_api_url"]
    assert scoped_url == executor_payload["server_address"], (
        executor_payload["server_address"]
    )
    scoped_address = urlsplit(scoped_url)
    assert scoped_address.hostname == "127.0.0.1", scoped_url
    assert scoped_address.port == server_port, (
        scoped_url,
        server_port,
    )
    assert executor_payload["credential_names_scrubbed"] == []
    for host in executor_payload["socket_destinations"]:
        # Executor-interpreter observation only (the audit hook lives
        # in that one interpreter); the cross-process boundary is the
        # inherited-guard evidence asserted below.
        assert (
            host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
        ), host
    assert executor_payload["server_running_before_stop"] is True
    assert isinstance(executor_payload["server_process_pid"], int)
    assert executor_payload["server_process_pid"] > 0
    server_pid = executor_payload["server_process_pid"]
    assert executor_payload["post_stop_server_running"] is False
    assert executor_payload["server_reaped"] is True
    assert executor_payload["cwd_isolated"] is True
    assert executor_payload["repo_opens"] == []
    assert executor_payload["worker_concurrency"] == 1
    assert executor_payload["run_at_most_form"] in {
        "async-context-manager",
        "coroutine",
    }
    assert executor_payload["run_at_most_exited"] is True
    assert executor_payload["worker_closed"] is True
    assert executor_payload["docket_closed"] is True
    assert executor_payload["engine_disposed"] is True
    assert executor_payload["queued_key"]
    assert executor_payload["scheduled_time_bounds_ok"] is True
    assert executor_payload["scheduled_run"]["state_type"] == "SCHEDULED"
    assert executor_payload["counts_after_fixture"] == {
        "flow": 1,
        "flow_run": 0,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert executor_payload["counts_after_scheduler"] == {
        "flow": 1,
        "flow_run": 1,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert executor_payload["counts_after_successor_window"] == (
        executor_payload["counts_after_scheduler"]
    )
    assert executor_payload["runner_completed"] is True
    assert executor_payload["counts_after_runner"] == expected_counts
    # The runner scope restored the ambient API URL when it exited,
    # and the one retained server handle was still the single running
    # server after the whole runner cycle.
    assert executor_payload["api_url_after_scope"] == "None", (
        executor_payload["api_url_after_scope"]
    )
    assert executor_payload["server_running_through_runner"] is True

    # Terminal operational observation for this row, safe fields
    # only: in the success row the flow and its sole task are terminal
    # COMPLETED; in the failure row they are terminal FAILED from the
    # one fixed controlled exception, observable without any secret,
    # message, parameter, or result read. The at-most-one port-call
    # bound is enforced fail-closed INSIDE the flow-run process by the
    # fixture module's own invocation guard (a second call raises), it
    # is not an independently counted observation here: the one
    # task-run row with the frozen task name plus the terminal states
    # above are its observable consequences, and a violation would
    # flip the flow/task away from the expected terminal type.
    assert executor_payload["expected_terminal_state_type"] == (
        expected_terminal_state_type
    )
    assert executor_payload["terminal_states"] == {
        "flow_run": expected_terminal_state_type,
        "task_run": expected_terminal_state_type,
    }

    # Exact descendant ownership, two independent surfaces. The
    # guard's per-process start records (written at interpreter
    # startup by the inherited sitecustomize, each carrying the
    # process's Linux /proc start-time ticks — the reuse-proof
    # identity the cleanup paths verify against /proc and through a
    # pidfd before any signal) are session-independent identity: they
    # must include the executor pid, one uvicorn-role
    # process at the exact pid the executor reported, and EXACTLY ONE
    # ``python -m prefect.engine`` flow-run process — so a second
    # flow-run process anywhere in the tree fails here. The executor's
    # /proc census of its exact owned group supplements this with
    # group-membership evidence for the API server (the 05D-probed
    # membership: the ephemeral service lives in the writer's group),
    # tolerating only that Prefect may start the engine in its own
    # session; every censused pid must have activated the guard and
    # no other guard-active Python process may exist.
    census = executor_payload["descendant_census"]
    assert census, census
    server_member = census.get(str(server_pid))
    assert server_member is not None, census
    assert "uvicorn" in server_member["cmdline"], server_member
    guard_records, guard_text = _read_v3_05f_guard_records(guard_root)
    # Secret-safe assertion shape: the full evidence text is never an
    # assertion operand or message — pytest's assertion rewriting
    # would print it (secret marker, hosts, argv prefixes and all) on
    # failure. The boolean is computed first and only the boolean is
    # asserted, with a fixed non-sensitive message.
    guard_text_secret_leak = FIXTURE_SECRET in guard_text
    assert not guard_text_secret_leak, (
        "the V3-05F guard evidence text contained a forbidden secret "
        "marker; the evidence surface is suppressed"
    )
    guard_starts = {
        record["pid"]: record.get("argv")
        for record in guard_records
        if record.get("event") == "start"
    }
    # The reuse-proof identity datum: every guard start record must
    # carry integer Linux /proc start-time ticks recorded at guarded
    # interpreter startup, or the cleanup paths above could never
    # verify a detached candidate and would fail every cleanup proof
    # closed. This assertion is boolean-only by construction (no
    # evidence text is ever an assertion operand or message).
    guard_start_times = {
        record["pid"]: record.get("start_time_ticks")
        for record in guard_records
        if record.get("event") == "start"
    }
    assert set(guard_start_times) == set(guard_starts)
    assert all(
        isinstance(ticks, int) and not isinstance(ticks, bool)
        for ticks in guard_start_times.values()
    )
    engine_guard_pids = [
        pid
        for pid, argv in guard_starts.items()
        if argv and "prefect.engine" in argv
    ]
    assert len(engine_guard_pids) == 1, sorted(guard_starts.items())
    assert executor_pid in guard_starts, sorted(guard_starts.items())
    server_argv = guard_starts.get(server_pid)
    assert server_argv is not None and "uvicorn" in server_argv, (
        sorted(guard_starts.items())
    )

    # Inherited-guard evidence, the R2 cross-process mechanism: the
    # temp-root sitecustomize guard was imported at interpreter
    # startup by every Python process of the owned tree, so its
    # records prove — across processes, not just the executor
    # interpreter — that no non-loopback connect/connect_ex/bind/
    # listen was attempted (each denied before the OS call), that no
    # non-API-role listener or second listener could even reach the
    # OS call (refused at call time through the uvicorn-role check
    # and the single tree-wide listen grant, whose one granted record
    # is exactly the listen row asserted below), that the guard never
    # failed to install or to record (its fail-closed exit code was
    # already rejected above), that every bind was loopback (and came
    # only from the executor itself or the API server, non-API-role
    # callers being limited to OS-assigned port-0 probes at call
    # time — never a fixed-port probe, which stays an ordinary
    # denial per ADR review appendix item 12), and that exactly one
    # listener exists in the whole tree:
    # the single test-owned ephemeral API at the exact reported pid
    # and port. The one documented non-API listener attempt (ADR
    # review appendix item 11) — the pinned Prefect Runner control
    # channel's ControlChannel.__aenter__
    # asyncio.start_server(host="127.0.0.1", port=0) inside the
    # executor — never reaches the OS either: it is refused at call
    # time as exactly one fixed expected_listener_refusal answered
    # with OSError into the pinned control channel's documented
    # kill-only-cancellation fallback, so no listener is created and
    # the single listen grant stays untouched for the API server.
    guard_violations = [
        record
        for record in guard_records
        if record.get("event") == "network_violation"
    ]
    guard_errors = [
        record
        for record in guard_records
        if record.get("event") == "guard_error"
    ]
    guard_expected_refusals = [
        record
        for record in guard_records
        if record.get("event") == "expected_listener_refusal"
    ]
    guard_binds = [
        record
        for record in guard_records
        if record.get("event") == "bind"
    ]
    guard_listens = [
        record
        for record in guard_records
        if record.get("event") == "listen"
    ]
    assert guard_violations == [], guard_violations
    assert guard_errors == [], guard_errors
    # The pinned control-channel refusal, exactly and only once: one
    # fixed-shape record (event/pid/ppid/host — the loopback host and
    # never a port, argv, or message), from the executor pid itself
    # (the process whose Runner.__aenter__ enters the control
    # channel), on a loopback host. A second refusal of any shape, a
    # refusal by any other process (the API server or the flow-run
    # engine), a refusal with any other field shape, or any refusal
    # off loopback fails here — the guard never permits the listener,
    # it only classifies this one attempt as expected.
    assert len(guard_expected_refusals) == 1, guard_expected_refusals
    (expected_listener_refusal,) = guard_expected_refusals
    assert set(expected_listener_refusal) == {
        "event",
        "pid",
        "ppid",
        "host",
    }, expected_listener_refusal
    assert expected_listener_refusal["pid"] == executor_pid, (
        expected_listener_refusal
    )
    assert _v3_05f_is_loopback_host(
        expected_listener_refusal["host"]
    ), expected_listener_refusal
    assert len(guard_listens) == 1, guard_listens
    (api_listener,) = guard_listens
    assert api_listener["pid"] == server_pid, api_listener
    assert api_listener["host"] == "127.0.0.1", api_listener
    assert api_listener["port"] == server_port, (
        api_listener,
        server_port,
    )
    for record in guard_binds:
        assert record["pid"] in guard_starts, record
        assert _v3_05f_is_loopback_host(record["host"]), record
        assert record["pid"] in {executor_pid, server_pid}, record
    assert any(
        record["pid"] == server_pid and record["port"] == server_port
        for record in guard_binds
    ), guard_binds
    # The executor's loopback OS-assigned-port bind records above are
    # exactly two shapes by design (ADR review appendix item 12): the
    # test-owned probe whose OS-assigned port the single API server
    # then binds, and the pinned Runner control channel's own
    # bind-port-0 attempt — and the assertions already prove neither
    # became a listener: no other listener exists in the tree than
    # the single API listen row above, and the pinned
    # ``find_available_port`` fixed-port 8000–8999 executor probes
    # never even reach the OS (they stay ordinary fixed-port denials;
    # the scoped runner API URL leaves ``get_client()`` no reason to
    # construct a second API process at all).
    expected_guard_processes = (
        {executor_pid, server_pid}
        | {int(pid) for pid in census}
        | set(engine_guard_pids)
    )
    assert set(guard_starts) == expected_guard_processes, (
        sorted(guard_starts.items()),
        sorted(expected_guard_processes),
    )

    # The fresh post-exit reader: exactly the safe fields, both reads
    # identical, the store unchanged across them, no network event at
    # all, no credential-bearing name reaching it, the only state file
    # opened being the exact temporary Prefect SQLite store, no
    # repository file opened, terminal states for the flow and its
    # sole frozen-named task matching this row, and the run being the
    # very one the scheduler materialized (same id and schedule
    # timestamp as the executor's observation).
    records = reader_payload["records"]
    assert reader_payload["counts_before"] == expected_counts
    assert reader_payload["counts_after"] == expected_counts
    assert reader_payload["second_read_identical"] is True
    assert reader_payload["socket_events"] == []
    assert reader_payload["credential_names_scrubbed"] == []
    assert records["flow_names"] == [_V3_05F_FLOW_NAME]
    (reader_flow_run,) = records["flow_runs"]
    (reader_task_run,) = records["task_runs"]
    assert set(reader_flow_run) == {
        "flow_run_id",
        "name",
        "state_type",
        # The one additive safe provenance field (V3-05G review): the
        # persisted terminal state name, allowlisted fail-closed in
        # the reader child.
        "state_name",
        "expected_start_time_utc",
        # The one additive safe integer field (V3-05G).
        "run_count",
    }
    assert set(reader_task_run) == {
        "task_run_id",
        "name",
        "state_type",
        "flow_run_id",
        # The same one additive safe provenance field (V3-05G review).
        "state_name",
        # The same one additive safe integer field (V3-05G).
        "run_count",
    }
    assert reader_flow_run["flow_run_id"]
    assert reader_flow_run["name"]
    assert reader_task_run["task_run_id"]
    assert reader_flow_run["state_type"] == expected_terminal_state_type
    assert reader_task_run["name"] == _V3_05F_TASK_NAME
    assert reader_task_run["state_type"] == expected_terminal_state_type
    assert reader_task_run["flow_run_id"] == reader_flow_run["flow_run_id"]
    scheduled_run = executor_payload["scheduled_run"]
    assert reader_flow_run["flow_run_id"] == scheduled_run["flow_run_id"]
    assert reader_flow_run["expected_start_time_utc"] == (
        scheduled_run["scheduled_time_utc"]
    )
    assert Path(reader_payload["cwd"]).resolve() == reader_cwd.resolve()
    assert reader_payload["repo_opens"] == []
    assert reader_payload["state_opens"], reader_payload
    unexpected_opens = [
        path
        for path in reader_payload["state_opens"]
        if not path.startswith(os.path.normcase(str(db_path)))
    ]
    assert unexpected_opens == [], unexpected_opens

    # Cross-layer invariance: the fixture DomainJob and checkpoint
    # prefix are value-equal, the whole fixture occurrence and its
    # continuation projection are digest-equal, and no surface
    # carries a secret or a semantic claim.
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert semantic_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    scenario_surfaces = (
        executor.stdout
        + executor.stderr
        + reader.stdout
        + reader.stderr
        + json.dumps(executor_payload)
        + json.dumps(reader_payload)
    )
    # Secret-safe assertion shape, exactly as for the guard evidence
    # above: the concatenated raw child output and payload surface is
    # never an assertion operand or message — a failing rewrite would
    # print the whole surface, secret marker and raw child logs
    # included. Both forbidden-marker checks compute a boolean first
    # and assert only the boolean, with fixed non-sensitive messages.
    green_claim_present = "GREEN" in scenario_surfaces
    assert not green_claim_present, (
        "a V3-05F scenario surface carried the forbidden GREEN "
        "semantic token; the full surface is suppressed"
    )
    scenario_secret_leak = FIXTURE_SECRET in scenario_surfaces
    assert not scenario_secret_leak, (
        "a V3-05F scenario surface carried the forbidden secret "
        "marker; the full surface is suppressed"
    )

    # The one additive 05G surface: the caller receives the parsed
    # reader payload — whose rows now carry the one additive safe
    # integer ``run_count`` — so a bounded-retry caller asserts the
    # recorded attempt counts through this same existing safe reader.
    return reader_payload


@requires_prefect_poc
def test_scheduled_execution_controlled_failure_consumes_one_scheduled_run(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The 05F controlled-failure row, complete: the identical bounded
    # scheduled-execution path in its own fresh temporary Prefect
    # root, with the deployment entrypoint pointing at the same
    # test-only fixture module's failure flow. The single flow-run
    # process invokes the read-only fixture port exactly once and the
    # port raises the one fixed, non-sensitive controlled exception,
    # so the flow and its sole task become terminal FAILED with no
    # retry (exactly one task-run row), no second schedule occurrence,
    # and no recovery. The failure is observable only as terminal
    # state types through safe-field surfaces — no exception message,
    # parameters, results, state payloads, logs, or task inputs are
    # ever read — and the fresh post-exit reader, unchanged business
    # and semantic snapshots, the one test-owned ephemeral API started
    # from the test-owned OS-assigned-port loopback probe with the
    # runner cycle's PREFECT_API_URL scoped to exactly that server
    # and unset again after it (ADR review appendix item 12: the
    # pinned get_client() never constructs a second API process, and
    # every fixed-port executor probe stays an ordinary denial), the
    # inherited descendant guard with its
    # call-time single-listener enforcement and fail-closed evidence
    # (its fixed exit code is rejected first, so an unrecordable
    # denial in the flow-run process is CRASHED here — never the
    # expected FAILED row) plus its one fixed expected_listener_refusal
    # for the pinned Runner control channel's bind-port-0 attempt
    # (ADR review appendix item 11: refused before the OS call with an
    # OSError into the pinned ControlChannel's documented fallback, no
    # second listener), the natural-exit owned-process gates (the
    # exact owned process group plus every guard-recorded detached
    # identity proven gone, with the temporary root preserved whenever
    # that proof fails), and the no-GREEN/no-secret rules with no raw
    # child output on any failure surface are identical to the success
    # row.
    # Nothing here creates, validates, promotes, or infers a
    # DailyReviewSidecarSemanticOutcome.
    if sys.platform != "linux":
        # 05F isolation boundary (ADR): Linux-only, skipped as a
        # genuine skip before any Prefect import, environment
        # mutation, file/process creation, or socket activity.
        pytest.skip(
            "V3-05F bounded Prefect scheduled execution is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    state_root = tmp_path / "scheduled-execution-failure-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    db_path = state_root / _V3_05F_DB_FILE_NAME
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    executor_start = tmp_path / "failure-executor-start"
    executor_start.mkdir()
    fixture_path = PROJECT_ROOT / _V3_05F_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path

    cleanup_proof = _V3_05FCleanupProof()
    try:
        _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            cleanup_proof=cleanup_proof,
            mode="failure",
            expected_terminal_state_type=(
                _V3_05F_TERMINAL_FAILURE_STATE_TYPE
            ),
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.


@requires_prefect_poc
def test_scheduled_execution_success_consumes_one_scheduled_run(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The 05F success row, complete. The scenario: one fresh temporary
    # Prefect home/SQLite/profile and empty cwd; one synthetic
    # `daily-review-sidecar` flow and deployment with exactly one
    # active schedule; at most one `schedule_deployments` execution
    # creating exactly one scheduled run inside the runner's bounded
    # prefetch horizon; exactly one test-owned
    # `prefect.runner.Runner.start(run_once=True)` poll-submit cycle
    # (concurrency one, finite prefetch) whose single flow-run process
    # calls an injected read-only fixture port exactly once and gets
    # its fixed synthetic value back; flow and sole task end terminal
    # COMPLETED; then — only after the executor, ephemeral API,
    # in-memory Docket worker, runner, and flow-run process have all
    # exited — a fresh reader process opens only the temporary Prefect
    # SQLite file read-only and returns only safe flow/task
    # identifiers, names, state types, and the schedule timestamp,
    # with row counts and selected rows proven unchanged across the
    # read. Never a direct flow call, a manually-created RUNNING
    # state, the indefinite start() loop, a generic background worker,
    # or a second schedule occurrence. The executor starts the one
    # test-owned ephemeral API from a test-owned OS-assigned-port
    # `127.0.0.1:0` probe (closed immediately, never a listener) and
    # scopes `PREFECT_API_URL` to that exact server for the runner
    # cycle alone with Prefect's `temporary_settings`, so the pinned
    # `get_client()` connects to the already-started server and never
    # constructs a second API process — its fixed-port 8000–8999
    # `find_available_port` executor probes stay ordinary guard
    # denials (ADR review appendix item 12) — while the flow-run
    # subprocess inherits the scoped URL through the current settings
    # and the ambient API URL is unset before and after the scope.
    # The executor runs under a
    # temporary-root sitecustomize guard inherited by every Python
    # process of its owned tree (uvicorn API server and flow-run
    # engine included): every non-loopback connect/connect_ex/bind/
    # listen is refused before the OS call, every listener but the
    # one test-owned API is refused at call time (uvicorn role plus
    # the single tree-wide grant), the one documented non-API listener
    # attempt — the pinned Runner control channel's
    # bind-port-0 loopback listener (ADR review appendix item 11) —
    # is refused before the OS call as exactly one fixed
    # expected_listener_refusal from the executor pid with an OSError
    # into the pinned ControlChannel's kill-only-cancellation
    # fallback, so no second listener ever exists, an unrecordable
    # guard event fails
    # the whole guarded process closed with a fixed exit code the
    # scenario rejects, the guard's evidence must show exactly one
    # listener — the one test-owned loopback API at the exact
    # reported pid/port, the exact port the test's own probe obtained
    # — and the exact owned processes are proven
    # gone after the natural exit before any store read or
    # temporary-root removal (the owned process group plus every
    # guard-recorded detached identity, with the temporary root
    # preserved whenever that cleanup proof fails); on timeout the
    # same exact ownership is enforced terminally — one group SIGKILL,
    # pidfd-delivered SIGKILLs only for detached identities whose
    # recorded start-time ticks are re-verified live through the
    # pinned handle, and a bounded reaping of the direct child
    # independent of pipe EOF; no
    # failure surface carries raw child
    # output. The port fake has no network
    # client, credential, repository/store handle, filesystem path, or
    # business writer, and the DomainJob, checkpoint prefix, and
    # semantic sentinel must compare equal before and after — nothing
    # here creates, validates, promotes, or infers a
    # DailyReviewSidecarSemanticOutcome or GREEN claim.
    if sys.platform != "linux":
        # 05F isolation boundary (ADR): Linux-only, skipped as a
        # genuine skip before any Prefect import, environment
        # mutation, file/process creation, or socket activity — never
        # an inert return that would pass silently on other platforms.
        pytest.skip(
            "V3-05F bounded Prefect scheduled execution is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    state_root = tmp_path / "scheduled-execution-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    db_path = state_root / _V3_05F_DB_FILE_NAME
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    executor_start = tmp_path / "executor-start"
    executor_start.mkdir()
    fixture_path = PROJECT_ROOT / _V3_05F_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path

    cleanup_proof = _V3_05FCleanupProof()
    try:
        # The complete shared scenario body (see the helper docstring
        # for the pinned execution order and every assertion); this
        # test owns only the fresh-root setup above and the exact
        # cleanup in the retained finally below.
        _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            cleanup_proof=cleanup_proof,
            mode="success",
            expected_terminal_state_type=_V3_05F_TERMINAL_STATE_TYPE,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.


# ---------------------------------------------------------------------------
# V3-05G stage 2 — the bounded scheduled Prefect retry scenario, the
# one additive retry row on the 05F bounded scheduled Runner harness.
# ADR: docs/architecture/
# 2026-11-02-v3-05g-prefect-operational-recovery-poc-adr.md
# (fixture-only operational characterization: no production behavior
# change, no production caller, no change to
# trader/runtime/sidecar_prefect_poc.py). The 05G slice extends the
# existing synthetic ``daily-review-sidecar`` scheduled sidecar — the
# one additive ``retry`` runner mode only re-routes the deployment
# entrypoint at the 05G test-only fixture module's retry flow, which
# reuses the exact frozen flow/task/task-run name.
_V3_05G_FIXTURE_RELATIVE_PATH = (
    "tests/fixtures/v3_05g_prefect_operational_fixture.py"
)
_V3_05G_FLOW_RETRY_ENTRYPOINT_ATTR = (
    "v3_05g_operational_recovery_flow_retry"
)
#: The frozen recorded attempt counts, read through the existing safe
#: reader's one additive integer field only: the retried task run
#: records exactly two attempts — the initial controlled failure plus
#: its one allowed retry, never a third — and the flow run records
#: exactly one attempt (the bound retries the task, never the flow).
_V3_05G_TASK_RUN_COUNT_AFTER_RETRY = 2
_V3_05G_FLOW_RUN_COUNT = 1


@requires_prefect_poc
def test_scheduled_execution_bounded_retry_consumes_one_scheduled_run(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-05G bounded-retry row, complete: the identical bounded
    # scheduled-execution path in its own fresh temporary Prefect
    # root/SQLite/empty cwd, with the one additive ``retry`` runner
    # mode routing the deployment entrypoint at the 05G test-only
    # fixture module's retry flow. The single flow-run process invokes
    # the read-only fixture port exactly twice: the first call raises
    # the one fixed, non-sensitive controlled exception, the task's
    # one declared Prefect retry calls it again and receives the fixed
    # synthetic value, and a third call would fail closed inside the
    # flow-run process — so the flow and its sole task end terminal
    # COMPLETED, the store holds exactly one flow-run row and exactly
    # one task-run row (a retry re-runs the same task run, never a
    # second row), the persisted task run_count is exactly 2 and the
    # flow run_count exactly 1, and no third attempt exists. The run
    # counts are read through the existing safe reader's one additive
    # integer field only — no parameters, results, state payloads,
    # messages, logs, or task inputs are ever read — and the shared
    # body's unchanged DomainJob/checkpoint/semantic-snapshot
    # assertions cover the domain invariance. Every 05F guard,
    # assertion, isolation boundary, and cleanup path runs unchanged
    # through the same harness; the native-task-timeout and restart
    # scenarios of the 05G ADR are deliberately NOT implemented in
    # this stage, and no PASS claim is appended here. Nothing in this
    # row creates, validates, promotes, or infers a
    # DailyReviewSidecarSemanticOutcome or GREEN claim.
    if sys.platform != "linux":
        # 05G isolation boundary (ADR): Linux-only, skipped as a
        # genuine skip before any Prefect import, environment
        # mutation, file/process creation, or socket activity — never
        # an inert return that would pass silently on other platforms.
        pytest.skip(
            "V3-05G bounded Prefect scheduled retry execution is "
            "Linux-only (requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    state_root = tmp_path / "scheduled-execution-retry-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    db_path = state_root / _V3_05F_DB_FILE_NAME
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    executor_start = tmp_path / "retry-executor-start"
    executor_start.mkdir()
    fixture_path = PROJECT_ROOT / _V3_05G_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path
    # Literal honesty for the inlined child routing (the executor
    # program is a plain string, so the parent proves its one additive
    # retry routing constant-by-constant, boolean-only operands with a
    # fixed message): the 05G fixture module name and retry-flow
    # entrypoint attribute must both appear in the shared program.
    retry_routing_literals_present = (
        _V3_05G_FIXTURE_RELATIVE_PATH.rsplit("/", 1)[-1]
        in _V3_05F_EXECUTOR_CHILD_SOURCE
        and _V3_05G_FLOW_RETRY_ENTRYPOINT_ATTR
        in _V3_05F_EXECUTOR_CHILD_SOURCE
    )
    assert retry_routing_literals_present, (
        "the shared V3-05F executor child program lost the V3-05G "
        "retry entrypoint routing literals"
    )

    cleanup_proof = _V3_05FCleanupProof()
    reader_payload = None
    try:
        reader_payload = _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            cleanup_proof=cleanup_proof,
            mode="retry",
            expected_terminal_state_type=_V3_05F_TERMINAL_STATE_TYPE,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.

    assert reader_payload is not None
    (retry_flow_run,) = reader_payload["records"]["flow_runs"]
    (retry_task_run,) = reader_payload["records"]["task_runs"]
    # The bounded-retry evidence itself, through the existing safe
    # reader's one additive integer field only: Prefect recorded
    # exactly two attempts on the one task-run row — the initial
    # controlled failure plus the one allowed retry, so no third
    # attempt exists — and exactly one attempt on the flow run,
    # because the bound retries the task attempt, never the flow.
    assert retry_task_run["run_count"] == (
        _V3_05G_TASK_RUN_COUNT_AFTER_RETRY
    )
    assert retry_flow_run["run_count"] == _V3_05G_FLOW_RUN_COUNT


# ---------------------------------------------------------------------------
# V3-05G stage 3 — the native Prefect task-timeout scenario, the one
# additive timeout row on the 05F bounded scheduled Runner harness.
# ADR: docs/architecture/
# 2026-11-02-v3-05g-prefect-operational-recovery-poc-adr.md
# (fixture-only operational characterization: no production behavior
# change, no production caller, no change to
# trader/runtime/sidecar_prefect_poc.py). The row extends the existing
# synthetic ``daily-review-sidecar`` scheduled sidecar — the one
# additive ``timeout`` runner mode only re-routes the deployment
# entrypoint at the 05G test-only fixture module's native-timeout flow,
# which reuses the exact frozen flow/task/task-run name and pins the
# short, finite, explicit Prefect task timeout
# (``timeout_seconds=1.0``) with retries disabled (``retries=0``)
# while its sole fake read-only port blocks for the fixed finite 10 s
# duration strictly longer than that timeout and then returns, never
# raising a timeout of its own.
_V3_05G_FLOW_TIMEOUT_ENTRYPOINT_ATTR = (
    "v3_05g_operational_recovery_flow_timeout"
)
#: The frozen recorded attempt counts for the timeout row, read
#: through the existing safe reader's one additive integer field only:
#: the interrupted task run records exactly one attempt (retries are
#: disabled, so no second attempt can exist) and the flow run records
#: exactly one attempt.
_V3_05G_TASK_RUN_COUNT_AFTER_TIMEOUT = 1

#: The frozen persisted terminal state names for the timeout row, read
#: through the existing safe reader's one additive state-name field: a
#: bare FAILED state type is not unique to a declared timeout (Prefect
#: produces it for unrelated task errors too), but the pinned engine's
#: task-timeout handler settles the interrupted task run into its
#: fixed FAILED state name ``TimedOut`` while the flow run likewise
#: settles into the ``TimedOut`` name — so exactly these two names,
#: alongside the retained FAILED state types and the one-attempt run
#: counts, are what attribute the terminal failure to Prefect's
#: declared task timeout alone.
_V3_05G_TASK_STATE_NAME_AFTER_TIMEOUT = "TimedOut"
_V3_05G_FLOW_STATE_NAME_AFTER_TIMEOUT = "TimedOut"


@requires_prefect_poc
def test_scheduled_execution_native_task_timeout_consumes_one_scheduled_run(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-05G native-task-timeout row, complete: the identical
    # bounded scheduled-execution path in its own fresh temporary
    # Prefect root/SQLite/empty cwd, with the one additive ``timeout``
    # runner mode routing the deployment entrypoint at the 05G
    # test-only fixture module's native-timeout flow. The single
    # flow-run process invokes the read-only fixture port exactly once:
    # the port only blocks for its fixed finite 10 s duration and then
    # returns the fixed synthetic value — it never raises a timeout of
    # its own — so the sole task's declared short Prefect task timeout
    # (1 s, retries disabled) is the only possible source of terminal
    # failure. On the verified Linux path Prefect's own timeout
    # enforcement interrupts the blocking call, the one task run and
    # its flow both settle terminal FAILED with exactly one task-run
    # row, the persisted task run_count exactly 1 (no retry), and the
    # flow run_count exactly 1 — terminal FAILED evidence attributable
    # to Prefect's declared task timeout alone, never to a
    # fixture-raised ``TimeoutError``. If the pinned path fails to
    # enforce the timeout, the finite blocking call simply returns, the
    # task and flow complete COMPLETED, the executor child's own
    # terminal-state assertion fails inside the child, and the test
    # fails: an unsupported or unenforced timeout is never converted
    # into a PASS. The run counts and the persisted terminal state
    # names are read through the existing safe reader's additive
    # integer and state-name fields only — no parameters, results,
    # state payloads, messages, logs, or task inputs are ever read —
    # and the shared body's unchanged
    # DomainJob/checkpoint/semantic-snapshot assertions cover the
    # domain invariance. Every 05F guard, assertion, isolation
    # boundary, and cleanup path runs unchanged through the same
    # harness; the restart scenario of the 05G ADR is deliberately NOT
    # implemented in this stage, and no PASS claim is appended here.
    # Nothing in this row creates, validates, promotes, or infers a
    # DailyReviewSidecarSemanticOutcome or GREEN claim.
    if sys.platform != "linux":
        # 05G isolation boundary (ADR): Linux-only, skipped as a
        # genuine skip before any Prefect import, environment
        # mutation, file/process creation, or socket activity — never
        # an inert return that would pass silently on other platforms.
        pytest.skip(
            "V3-05G bounded Prefect scheduled native task timeout "
            "execution is Linux-only (requires sys.platform == "
            "'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    state_root = tmp_path / "scheduled-execution-timeout-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    db_path = state_root / _V3_05F_DB_FILE_NAME
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    executor_start = tmp_path / "timeout-executor-start"
    executor_start.mkdir()
    fixture_path = PROJECT_ROOT / _V3_05G_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path
    # Literal honesty for the inlined child routing (the executor
    # program is a plain string, so the parent proves its one additive
    # timeout routing constant-by-constant, boolean-only operands with
    # a fixed message): the 05G fixture module name and timeout-flow
    # entrypoint attribute must both appear in the shared program.
    timeout_routing_literals_present = (
        _V3_05G_FIXTURE_RELATIVE_PATH.rsplit("/", 1)[-1]
        in _V3_05F_EXECUTOR_CHILD_SOURCE
        and _V3_05G_FLOW_TIMEOUT_ENTRYPOINT_ATTR
        in _V3_05F_EXECUTOR_CHILD_SOURCE
    )
    assert timeout_routing_literals_present, (
        "the shared V3-05F executor child program lost the V3-05G "
        "timeout entrypoint routing literals"
    )

    cleanup_proof = _V3_05FCleanupProof()
    reader_payload = None
    try:
        reader_payload = _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            cleanup_proof=cleanup_proof,
            mode="timeout",
            expected_terminal_state_type=(
                _V3_05F_TERMINAL_FAILURE_STATE_TYPE
            ),
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.

    assert reader_payload is not None
    (timeout_flow_run,) = reader_payload["records"]["flow_runs"]
    (timeout_task_run,) = reader_payload["records"]["task_runs"]
    # The one-attempt evidence itself, through the existing safe
    # reader's one additive integer field: the one interrupted task
    # run recorded exactly one attempt — the declared timeout disabled
    # retries, so no second attempt can exist — and the flow run
    # recorded exactly one attempt.
    assert timeout_task_run["run_count"] == (
        _V3_05G_TASK_RUN_COUNT_AFTER_TIMEOUT
    )
    assert timeout_flow_run["run_count"] == _V3_05G_FLOW_RUN_COUNT
    # The declared-timeout provenance itself, through the existing
    # safe reader's one additive state-name field: a bare FAILED state
    # type (asserted in the shared body above) is not unique to a
    # timeout — Prefect produces it for unrelated task errors too —
    # but the pinned engine's task-timeout handler settles the
    # interrupted task run into its fixed ``TimedOut`` name while the
    # flow run likewise settles into the ``TimedOut`` name, so exactly
    # these two persisted names attribute the terminal failure to
    # Prefect's declared task timeout — never to a fixture-raised
    # exception or an unrelated task error.
    assert timeout_task_run["state_name"] == (
        _V3_05G_TASK_STATE_NAME_AFTER_TIMEOUT
    )
    assert timeout_flow_run["state_name"] == (
        _V3_05G_FLOW_STATE_NAME_AFTER_TIMEOUT
    )


# ---------------------------------------------------------------------------
# V3-05G stage 4 — the restart-before-claim scenario: one persisted
# future SCHEDULED run survives a full executor-process restart and is
# consumed exactly once by a fresh runtime process against the SAME
# isolated Prefect SQLite store. ADR: docs/architecture/
# 2026-11-02-v3-05g-prefect-operational-recovery-poc-adr.md
# (fixture-only operational characterization: no production behavior
# change, no production caller, no change to
# trader/runtime/sidecar_prefect_poc.py). The scenario reuses the
# existing synthetic ``daily-review-sidecar`` fixture (the frozen 05F
# success entrypoint) and the frozen 05F bounded Runner harness
# unchanged: phase A (executor phase ``materialize``) and phase B
# (executor phase ``consume``) are two FRESH executor processes, each
# in its own session/owned group, against the SAME one temporary
# Prefect root/SQLite/empty cwd — separated by phase A's own fresh
# reader and by both spawn gates' full natural-exit owned-process
# proofs, so phase B provably starts only after phase A and its
# reader have fully exited.
_V3_05G_RESTART_PHASE_A = "materialize"
_V3_05G_RESTART_PHASE_B = "consume"
#: The last fixed stage a fully successful phase-A executor enters
#: (mirrored in ``_V3_05F_PAYLOAD_STAGE_LABELS`` and the executor
#: child's own allowlist): right after the scheduled-row observation,
#: before the API-server boundary a one-shot or phase-B run continues
#: into.
_V3_05G_MATERIALIZE_FINAL_STAGE = "materialization-complete"
#: The fixed persisted state NAME of the scheduler-materialized,
#: not-yet-claimed SCHEDULED row (the one additive reader-allowlisted
#: name), observed by the phase-A reader only.
_V3_05G_SCHEDULED_STATE_NAME = "Scheduled"
#: The frozen persisted terminal state names after phase B consumed
#: the one run through the 05F success entrypoint (no retry).
_V3_05G_COMPLETED_STATE_NAME = "Completed"
#: The frozen recorded attempt counts on the final reader rows: the
#: run was claimed and executed exactly once across both phases — one
#: flow attempt, one task attempt — so any replayed claim, duplicate
#: run, or second task row fails here.
_V3_05G_RESTART_FLOW_RUN_COUNT = 1
_V3_05G_RESTART_TASK_RUN_COUNT = 1


def _run_v3_05g_restart_before_claim_scenario(
    *,
    state_root: Path,
    isolated_cwd: Path,
    reader_cwd: Path,
    phase_a_start: Path,
    phase_b_start: Path,
    db_path: Path,
    cleanup_proof: _V3_05FCleanupProof,
) -> None:
    """The complete V3-05G restart-before-claim body; caller owns cleanup.

    Phase A (executor phase ``materialize``) is a fresh executor
    process in its own session against the scenario's one temporary
    Prefect root/SQLite/empty cwd: it creates the same frozen
    synthetic fixture rows (one flow, one deployment, one active
    schedule — the existing ``success`` entrypoint routing) and
    materializes exactly one future SCHEDULED run through the
    unchanged one-shot E3 Docket/Worker ``run_at_most`` scheduler,
    then exits BEFORE starting any API server or Runner — no
    listener, no engine child, no claim (the phase-A guard snapshot
    below proves exactly that). After phase A AND its fresh read-only
    reader have fully exited — each spawn gate bounded-waits its exact
    owned group and every guard-recorded detached identity gone first
    — phase B (executor phase ``consume``) is a second fresh executor
    process against the SAME root/SQLite/empty cwd: it performs no
    ``create_db``, no ORM write, and no scheduler invocation (no
    Docket/Worker construction at all), reads the one existing
    deployment row back through the read-only sqlite connection for
    the pinned Runner registry registration through the established
    direct sink, observes the SAME single SCHEDULED row, then starts
    the one test-owned loopback API and runs exactly one
    ``Runner.start(run_once=True)`` cycle that consumes that existing
    run once. The final fresh reader shows the SAME flow_run_id
    transitioned from SCHEDULED (phase A) to terminal COMPLETED with
    exactly one task row, run_count 1 on both rows, and no duplicate
    or successor run. No flow direct-call, no manually-set RUNNING
    state, and no post-claim crash/replay claim exists anywhere in
    the scenario. The domain/checkpoint/semantic snapshots are taken
    once before phase A and compared once after the final reader, so
    they are proven unchanged across BOTH process phases.
    """

    occurrence = _occurrence()
    projection = project_daily_review_sidecar_continuation(occurrence)
    before = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    semantic_before = (_digest(occurrence), _digest(projection))

    # The SAME inherited guard (one guard directory, one evidence
    # file, one single tree-wide listen grant) covers BOTH executor
    # phases and every descendant phase B starts; the two readers are
    # unguarded exactly as in the frozen 05F body.
    guard_root = _v3_05f_prepare_scenario_guard(state_root)

    # ------------------------- phase A ---------------------------------
    phase_a, phase_a_payload, phase_a_pid = _spawn_v3_05f_child(
        source=_V3_05F_EXECUTOR_CHILD_SOURCE,
        role="executor",
        arguments=[
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            str(db_path),
            FIXTURE_SECRET,
            "success",
            _V3_05G_RESTART_PHASE_A,
        ],
        spawn_cwd=phase_a_start,
        temp_root=state_root,
        deadline_seconds=_V3_05F_EXECUTOR_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
        guard_root=guard_root,
    )
    counts_after_phase_a = _read_only_schedule_store_counts(state_root)
    phase_a_reader, phase_a_reader_payload, _phase_a_reader_pid = (
        _spawn_v3_05f_child(
            source=_V3_05F_READER_CHILD_SOURCE,
            role="reader",
            arguments=[
                str(db_path),
                str(state_root),
                str(reader_cwd),
                str(PROJECT_ROOT),
                FIXTURE_SECRET,
            ],
            spawn_cwd=reader_cwd,
            temp_root=state_root,
            deadline_seconds=_V3_05F_READER_DEADLINE_SECONDS,
            cleanup_proof=cleanup_proof,
        )
    )
    counts_after_phase_a_reader = _read_only_schedule_store_counts(
        state_root
    )

    scheduled_counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    final_counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 1,
        "deployment": 1,
        "deployment_schedule": 1,
    }

    # No raw child output or process object on any failure surface (the
    # frozen 05F rule): both phases' and both readers' return codes are
    # cached as plain integers first, and every child-status assertion
    # carries only fixed bounded metadata.
    phase_a_returncode = phase_a.returncode
    phase_a_reader_returncode = phase_a_reader.returncode
    assert phase_a_returncode != _V3_05F_GUARD_EVIDENCE_EXIT_CODE, (
        _v3_05f_child_status(
            "executor", phase_a_returncode, phase_a_payload
        )
        + "; the inherited descendant guard failed closed because a "
        "guard event could not be recorded"
    )
    assert phase_a_returncode == 0, _v3_05f_child_status(
        "executor", phase_a_returncode, phase_a_payload
    )
    assert phase_a_reader_returncode == 0, _v3_05f_child_status(
        "reader", phase_a_reader_returncode, phase_a_reader_payload
    )
    assert phase_a_payload is not None, _v3_05f_child_status(
        "executor", phase_a_returncode, phase_a_payload
    )
    assert phase_a_reader_payload is not None, _v3_05f_child_status(
        "reader", phase_a_reader_returncode, phase_a_reader_payload
    )
    assert "error" not in phase_a_payload, phase_a_payload.get("error")
    assert "error" not in phase_a_reader_payload, (
        phase_a_reader_payload.get("error")
    )
    # A successful phase A ended on its OWN fixed final boundary —
    # before the API-server stage any one-shot or phase-B run enters.
    phase_a_final_stage_ok = (
        phase_a_payload.get("stage") == _V3_05G_MATERIALIZE_FINAL_STAGE
    )
    assert phase_a_final_stage_ok, _v3_05f_child_status(
        "executor", phase_a_returncode, phase_a_payload
    )

    # The phase-A store shape, proven independently by the parent and
    # unchanged across the phase-A reader: one flow, one deployment,
    # one schedule, exactly one SCHEDULED flow-run row, zero task
    # rows, and no reader mutation of any table.
    assert counts_after_phase_a == scheduled_counts, counts_after_phase_a
    assert counts_after_phase_a_reader == counts_after_phase_a

    assert phase_a_payload["phase"] == _V3_05G_RESTART_PHASE_A
    assert phase_a_payload["mode"] == "success"
    assert phase_a_payload["api_url"] == "None"
    assert phase_a_payload["database_url"] == (
        "sqlite+aiosqlite:///" + str(db_path)
    )
    assert phase_a_payload["credential_names_scrubbed"] == []
    for host in phase_a_payload["socket_destinations"]:
        assert (
            host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
        ), host
    assert phase_a_payload["cwd_isolated"] is True
    assert phase_a_payload["repo_opens"] == []
    # The frozen one-shot fixture/scheduler path ran to completion in
    # phase A: the direct-ORM fixture shape, the single Docket
    # run_at_most strike, and the bounded future materialization.
    phase_a_deployment_id = phase_a_payload["fixture_ids"]["deployment_id"]
    assert phase_a_deployment_id
    assert phase_a_payload["counts_after_fixture"] == {
        "flow": 1,
        "flow_run": 0,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert phase_a_payload["worker_concurrency"] == 1
    assert phase_a_payload["run_at_most_form"] in {
        "async-context-manager",
        "coroutine",
    }
    assert phase_a_payload["run_at_most_exited"] is True
    assert phase_a_payload["worker_closed"] is True
    assert phase_a_payload["docket_closed"] is True
    assert phase_a_payload["queued_key"]
    assert phase_a_payload["counts_after_scheduler"] == scheduled_counts
    assert phase_a_payload["counts_after_successor_window"] == (
        scheduled_counts
    )
    assert phase_a_payload["scheduled_time_bounds_ok"] is True
    scheduled_run = phase_a_payload["scheduled_run"]
    assert scheduled_run["state_type"] == "SCHEDULED", scheduled_run
    scheduled_run_id = scheduled_run["flow_run_id"]
    assert phase_a_payload["engine_disposed"] is True
    # Phase A exited BEFORE the API/Runner boundary: no server, no
    # runner, no terminal observation, and no descendant census exist
    # on its payload at all — the fixed boolean is the whole record.
    assert phase_a_payload["server_never_started"] is True
    phase_a_absent_keys = {
        "server_address",
        "server_probe_port",
        "server_process_pid",
        "server_running_before_stop",
        "server_running_through_runner",
        "runner_scoped_api_url",
        "runner_completed",
        "counts_after_runner",
        "terminal_states",
        "expected_terminal_state_type",
        "descendant_census",
        "api_url_after_scope",
    }
    phase_a_boundary_keys_absent = not (
        phase_a_absent_keys & set(phase_a_payload)
    )
    assert phase_a_boundary_keys_absent, sorted(
        phase_a_absent_keys & set(phase_a_payload)
    )

    # The phase-A fresh reader: exactly the safe fields, both reads
    # identical, the store unchanged across them, no network event, no
    # credential-bearing name, only the exact temporary store opened,
    # no repository file opened, and the persisted scheduler row —
    # the not-yet-claimed SCHEDULED run with the fixed "Scheduled"
    # state name and ZERO task rows.
    phase_a_records = phase_a_reader_payload["records"]
    assert phase_a_reader_payload["counts_before"] == scheduled_counts
    assert phase_a_reader_payload["counts_after"] == scheduled_counts
    assert phase_a_reader_payload["second_read_identical"] is True
    assert phase_a_reader_payload["socket_events"] == []
    assert phase_a_reader_payload["credential_names_scrubbed"] == []
    assert phase_a_records["flow_names"] == [_V3_05F_FLOW_NAME]
    assert phase_a_records["task_runs"] == []
    (phase_a_flow_run,) = phase_a_records["flow_runs"]
    assert set(phase_a_flow_run) == {
        "flow_run_id",
        "name",
        "state_type",
        "state_name",
        "expected_start_time_utc",
        "run_count",
    }
    assert phase_a_flow_run["flow_run_id"] == scheduled_run_id
    assert phase_a_flow_run["state_type"] == "SCHEDULED", phase_a_flow_run
    assert phase_a_flow_run["state_name"] == (
        _V3_05G_SCHEDULED_STATE_NAME
    ), phase_a_flow_run
    assert phase_a_flow_run["expected_start_time_utc"] == (
        scheduled_run["scheduled_time_utc"]
    )
    assert Path(phase_a_reader_payload["cwd"]).resolve() == (
        reader_cwd.resolve()
    )
    assert phase_a_reader_payload["repo_opens"] == []
    assert phase_a_reader_payload["state_opens"], phase_a_reader_payload
    phase_a_unexpected_opens = [
        path
        for path in phase_a_reader_payload["state_opens"]
        if not path.startswith(os.path.normcase(str(db_path)))
    ]
    assert phase_a_unexpected_opens == [], phase_a_unexpected_opens

    # The phase-A guard snapshot, read only now — after phase A AND
    # its unguarded reader have fully exited through their spawn
    # gates' natural-exit owned-process proofs: at this point the
    # shared evidence file may hold records from the phase-A executor
    # alone, and must show exactly that ONE guarded process with zero
    # listeners, zero refusals, zero violations, and zero guard
    # errors — phase A exited before any API/Runner/engine boundary,
    # and any bind it made stayed loopback from its own pid.
    phase_a_guard_records, phase_a_guard_text = (
        _read_v3_05f_guard_records(guard_root)
    )
    phase_a_guard_secret_leak = FIXTURE_SECRET in phase_a_guard_text
    assert not phase_a_guard_secret_leak, (
        "the V3-05F guard evidence text contained a forbidden secret "
        "marker; the evidence surface is suppressed"
    )
    phase_a_guard_starts = {
        record["pid"]: record.get("argv")
        for record in phase_a_guard_records
        if record.get("event") == "start"
    }
    assert set(phase_a_guard_starts) == {phase_a_pid}, sorted(
        phase_a_guard_starts
    )
    for record in phase_a_guard_records:
        event = record.get("event")
        assert event not in (
            "listen",
            "network_violation",
            "guard_error",
            "expected_listener_refusal",
        ), record
        if event == "bind":
            assert record["pid"] == phase_a_pid, record
            assert _v3_05f_is_loopback_host(record["host"]), record

    # ------------------------- phase B ---------------------------------
    # Only now — with phase A's whole owned tree proven gone — does
    # the second FRESH executor process open the SAME store.
    phase_b, phase_b_payload, phase_b_pid = _spawn_v3_05f_child(
        source=_V3_05F_EXECUTOR_CHILD_SOURCE,
        role="executor",
        arguments=[
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            str(db_path),
            FIXTURE_SECRET,
            "success",
            _V3_05G_RESTART_PHASE_B,
        ],
        spawn_cwd=phase_b_start,
        temp_root=state_root,
        deadline_seconds=_V3_05F_EXECUTOR_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
        guard_root=guard_root,
    )
    counts_after_phase_b = _read_only_schedule_store_counts(state_root)
    final_reader, final_reader_payload, _final_reader_pid = (
        _spawn_v3_05f_child(
            source=_V3_05F_READER_CHILD_SOURCE,
            role="reader",
            arguments=[
                str(db_path),
                str(state_root),
                str(reader_cwd),
                str(PROJECT_ROOT),
                FIXTURE_SECRET,
            ],
            spawn_cwd=reader_cwd,
            temp_root=state_root,
            deadline_seconds=_V3_05F_READER_DEADLINE_SECONDS,
            cleanup_proof=cleanup_proof,
        )
    )
    counts_after_final_reader = _read_only_schedule_store_counts(
        state_root
    )

    phase_b_returncode = phase_b.returncode
    final_reader_returncode = final_reader.returncode
    assert phase_b_returncode != _V3_05F_GUARD_EVIDENCE_EXIT_CODE, (
        _v3_05f_child_status(
            "executor", phase_b_returncode, phase_b_payload
        )
        + "; the inherited descendant guard failed closed because a "
        "guard event could not be recorded"
    )
    assert phase_b_returncode == 0, _v3_05f_child_status(
        "executor", phase_b_returncode, phase_b_payload
    )
    assert final_reader_returncode == 0, _v3_05f_child_status(
        "reader", final_reader_returncode, final_reader_payload
    )
    assert phase_b_payload is not None, _v3_05f_child_status(
        "executor", phase_b_returncode, phase_b_payload
    )
    assert final_reader_payload is not None, _v3_05f_child_status(
        "reader", final_reader_returncode, final_reader_payload
    )
    assert "error" not in phase_b_payload, phase_b_payload.get("error")
    assert "error" not in final_reader_payload, (
        final_reader_payload.get("error")
    )
    # A successful phase B traversed every remaining boundary of the
    # frozen one-shot path and ended on its final stage.
    phase_b_final_stage_ok = (
        phase_b_payload.get("stage") == _V3_05F_FINAL_PAYLOAD_STAGE
    )
    assert phase_b_final_stage_ok, _v3_05f_child_status(
        "executor", phase_b_returncode, phase_b_payload
    )

    # The restart finality: the SAME single run, now consumed once —
    # one flow-run row, exactly one task-run row, no duplicate or
    # successor run, and no final-reader mutation of any table.
    assert counts_after_phase_b == final_counts, counts_after_phase_b
    assert counts_after_final_reader == counts_after_phase_b

    assert phase_b_payload["phase"] == _V3_05G_RESTART_PHASE_B
    assert phase_b_payload["mode"] == "success"
    assert phase_b_payload["api_url"] == "None"
    assert phase_b_payload["database_url"] == (
        "sqlite+aiosqlite:///" + str(db_path)
    )
    assert phase_b_payload["credential_names_scrubbed"] == []
    for host in phase_b_payload["socket_destinations"]:
        assert (
            host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
        ), host
    assert phase_b_payload["cwd_isolated"] is True
    assert phase_b_payload["repo_opens"] == []
    # The reuse proofs: phase B registered the SAME existing
    # deployment row (no second deployment, no reapply, no new ids),
    # opened the store still holding exactly the phase-A shape, and
    # created no fixture/scheduler surface at all — every creation and
    # scheduler payload key of the one-shot path is simply absent.
    assert phase_b_payload["reused_fixture"]["deployment_id"] == (
        phase_a_deployment_id
    )
    assert phase_b_payload["reused_fixture"]["deployment_name"] == (
        _V3_05F_DEPLOYMENT_NAME
    )
    assert phase_b_payload["counts_before_consume"] == scheduled_counts
    phase_b_absent_keys = {
        "fixture_ids",
        "counts_after_fixture",
        "snapshot_utc",
        "queued_key",
        "worker_concurrency",
        "run_at_most_form",
        "run_at_most_exited",
        "worker_closed",
        "counts_after_successor_window",
        "docket_closed",
        "counts_after_scheduler",
        "scheduled_time_bounds_ok",
        "server_never_started",
    }
    phase_b_creation_keys_absent = not (
        phase_b_absent_keys & set(phase_b_payload)
    )
    assert phase_b_creation_keys_absent, sorted(
        phase_b_absent_keys & set(phase_b_payload)
    )
    # The SAME persisted run, observed SCHEDULED by the fresh phase-B
    # process before the runner cycle claimed it.
    assert phase_b_payload["scheduled_run"]["flow_run_id"] == (
        scheduled_run_id
    )
    assert phase_b_payload["scheduled_run"]["state_type"] == "SCHEDULED"
    assert phase_b_payload["scheduled_run"]["scheduled_time_utc"] == (
        scheduled_run["scheduled_time_utc"]
    )
    # The frozen single-server/single-cycle consumer path, unchanged
    # from the one-shot rows: the one test-owned API started from the
    # OS-assigned-port loopback probe, the scoped API URL, one bounded
    # Runner cycle, the exact terminal states, and the retained
    # server handle reaped by the frozen teardown.
    address = urlsplit(phase_b_payload["server_address"])
    assert address.hostname == "127.0.0.1", address
    assert address.port is not None and address.port > 0
    server_port = address.port
    assert phase_b_payload["server_probe_port"] == server_port, (
        phase_b_payload["server_probe_port"],
        server_port,
    )
    scoped_url = phase_b_payload["runner_scoped_api_url"]
    assert scoped_url == phase_b_payload["server_address"], (
        phase_b_payload["server_address"]
    )
    scoped_address = urlsplit(scoped_url)
    assert scoped_address.hostname == "127.0.0.1", scoped_url
    assert scoped_address.port == server_port, (scoped_url, server_port)
    assert phase_b_payload["server_running_before_stop"] is True
    assert isinstance(phase_b_payload["server_process_pid"], int)
    assert phase_b_payload["server_process_pid"] > 0
    server_pid = phase_b_payload["server_process_pid"]
    assert phase_b_payload["post_stop_server_running"] is False
    assert phase_b_payload["server_reaped"] is True
    assert phase_b_payload["engine_disposed"] is True
    assert phase_b_payload["runner_completed"] is True
    assert phase_b_payload["counts_after_runner"] == final_counts
    assert phase_b_payload["api_url_after_scope"] == "None", (
        phase_b_payload["api_url_after_scope"]
    )
    assert phase_b_payload["server_running_through_runner"] is True
    assert phase_b_payload["expected_terminal_state_type"] == (
        _V3_05F_TERMINAL_STATE_TYPE
    )
    assert phase_b_payload["terminal_states"] == {
        "flow_run": _V3_05F_TERMINAL_STATE_TYPE,
        "task_run": _V3_05F_TERMINAL_STATE_TYPE,
    }

    # Exact descendant ownership across BOTH phases, on the ONE
    # shared evidence file: phase B's census shows the uvicorn API
    # member; the combined guard starts are exactly the two executor
    # pids, the one API server, the censused members, and EXACTLY ONE
    # flow-run engine process (phase A contributed none).
    census = phase_b_payload["descendant_census"]
    assert census, census
    server_member = census.get(str(server_pid))
    assert server_member is not None, census
    assert "uvicorn" in server_member["cmdline"], server_member
    guard_records, guard_text = _read_v3_05f_guard_records(guard_root)
    # Secret-safe assertion shape: the evidence text is never an
    # assertion operand or message — the boolean is computed first and
    # only the boolean is asserted, with a fixed non-sensitive message.
    guard_text_secret_leak = FIXTURE_SECRET in guard_text
    assert not guard_text_secret_leak, (
        "the V3-05F guard evidence text contained a forbidden secret "
        "marker; the evidence surface is suppressed"
    )
    guard_starts = {
        record["pid"]: record.get("argv")
        for record in guard_records
        if record.get("event") == "start"
    }
    guard_start_times = {
        record["pid"]: record.get("start_time_ticks")
        for record in guard_records
        if record.get("event") == "start"
    }
    assert set(guard_start_times) == set(guard_starts)
    assert all(
        isinstance(ticks, int) and not isinstance(ticks, bool)
        for ticks in guard_start_times.values()
    )
    engine_guard_pids = [
        pid
        for pid, argv in guard_starts.items()
        if argv and "prefect.engine" in argv
    ]
    assert len(engine_guard_pids) == 1, sorted(guard_starts.items())
    assert phase_a_pid in guard_starts, sorted(guard_starts.items())
    assert phase_b_pid in guard_starts, sorted(guard_starts.items())
    server_argv = guard_starts.get(server_pid)
    assert server_argv is not None and "uvicorn" in server_argv, (
        sorted(guard_starts.items())
    )
    guard_violations = [
        record
        for record in guard_records
        if record.get("event") == "network_violation"
    ]
    guard_errors = [
        record
        for record in guard_records
        if record.get("event") == "guard_error"
    ]
    guard_expected_refusals = [
        record
        for record in guard_records
        if record.get("event") == "expected_listener_refusal"
    ]
    guard_binds = [
        record
        for record in guard_records
        if record.get("event") == "bind"
    ]
    guard_listens = [
        record
        for record in guard_records
        if record.get("event") == "listen"
    ]
    assert guard_violations == [], guard_violations
    assert guard_errors == [], guard_errors
    # Exactly ONE expected refusal across both phases, from the
    # phase-B executor alone: only phase B enters a Runner context,
    # so only its pinned control-channel listener attempt exists.
    assert len(guard_expected_refusals) == 1, guard_expected_refusals
    (expected_listener_refusal,) = guard_expected_refusals
    assert set(expected_listener_refusal) == {
        "event",
        "pid",
        "ppid",
        "host",
    }, expected_listener_refusal
    assert expected_listener_refusal["pid"] == phase_b_pid, (
        expected_listener_refusal
    )
    assert _v3_05f_is_loopback_host(
        expected_listener_refusal["host"]
    ), expected_listener_refusal
    # Exactly ONE listener across both phases: phase B's single
    # test-owned API server at the exact reported pid/port, granted by
    # the one tree-wide grant phase A never consumed.
    assert len(guard_listens) == 1, guard_listens
    (api_listener,) = guard_listens
    assert api_listener["pid"] == server_pid, api_listener
    assert api_listener["host"] == "127.0.0.1", api_listener
    assert api_listener["port"] == server_port, (
        api_listener,
        server_port,
    )
    for record in guard_binds:
        assert record["pid"] in guard_starts, record
        assert _v3_05f_is_loopback_host(record["host"]), record
        assert record["pid"] in {
            phase_a_pid,
            phase_b_pid,
            server_pid,
        }, record
    assert any(
        record["pid"] == server_pid and record["port"] == server_port
        for record in guard_binds
    ), guard_binds
    expected_guard_processes = (
        {phase_a_pid, phase_b_pid, server_pid}
        | {int(pid) for pid in census}
        | set(engine_guard_pids)
    )
    assert set(guard_starts) == expected_guard_processes, (
        sorted(guard_starts.items()),
        sorted(expected_guard_processes),
    )

    # The final fresh reader: the SAME flow_run_id, terminal
    # COMPLETED with its ONE task row, run_count 1 on both rows — the
    # restart continuity itself — plus the frozen reader-boundary
    # assertions (identical repeated read, no network, no credential,
    # only the exact store opened, no repository file).
    final_records = final_reader_payload["records"]
    assert final_reader_payload["counts_before"] == final_counts
    assert final_reader_payload["counts_after"] == final_counts
    assert final_reader_payload["second_read_identical"] is True
    assert final_reader_payload["socket_events"] == []
    assert final_reader_payload["credential_names_scrubbed"] == []
    assert final_records["flow_names"] == [_V3_05F_FLOW_NAME]
    (final_flow_run,) = final_records["flow_runs"]
    (final_task_run,) = final_records["task_runs"]
    assert set(final_flow_run) == {
        "flow_run_id",
        "name",
        "state_type",
        "state_name",
        "expected_start_time_utc",
        "run_count",
    }
    assert set(final_task_run) == {
        "task_run_id",
        "name",
        "state_type",
        "flow_run_id",
        "state_name",
        "run_count",
    }
    assert final_flow_run["flow_run_id"] == scheduled_run_id
    assert final_flow_run["state_type"] == (
        _V3_05F_TERMINAL_STATE_TYPE
    ), final_flow_run
    assert final_flow_run["state_name"] == (
        _V3_05G_COMPLETED_STATE_NAME
    ), final_flow_run
    assert final_flow_run["run_count"] == (
        _V3_05G_RESTART_FLOW_RUN_COUNT
    ), final_flow_run
    assert final_flow_run["expected_start_time_utc"] == (
        scheduled_run["scheduled_time_utc"]
    )
    assert final_task_run["task_run_id"]
    assert final_task_run["name"] == _V3_05F_TASK_NAME
    assert final_task_run["state_type"] == (
        _V3_05F_TERMINAL_STATE_TYPE
    ), final_task_run
    assert final_task_run["state_name"] == (
        _V3_05G_COMPLETED_STATE_NAME
    ), final_task_run
    assert final_task_run["run_count"] == (
        _V3_05G_RESTART_TASK_RUN_COUNT
    ), final_task_run
    assert final_task_run["flow_run_id"] == scheduled_run_id
    assert Path(final_reader_payload["cwd"]).resolve() == (
        reader_cwd.resolve()
    )
    assert final_reader_payload["repo_opens"] == []
    assert final_reader_payload["state_opens"], final_reader_payload
    final_unexpected_opens = [
        path
        for path in final_reader_payload["state_opens"]
        if not path.startswith(os.path.normcase(str(db_path)))
    ]
    assert final_unexpected_opens == [], final_unexpected_opens

    # Cross-layer invariance across BOTH process phases: the fixture
    # DomainJob and checkpoint prefix are value-equal, the whole
    # fixture occurrence and its continuation projection are
    # digest-equal, and no surface carries a secret or a semantic
    # claim.
    after = _business_snapshot(occurrence.parent_job, occurrence.checkpoints)
    assert after == before
    assert semantic_before == (
        _digest(occurrence),
        _digest(project_daily_review_sidecar_continuation(occurrence)),
    )
    scenario_surfaces = (
        phase_a.stdout
        + phase_a.stderr
        + phase_a_reader.stdout
        + phase_a_reader.stderr
        + phase_b.stdout
        + phase_b.stderr
        + final_reader.stdout
        + final_reader.stderr
        + json.dumps(phase_a_payload)
        + json.dumps(phase_a_reader_payload)
        + json.dumps(phase_b_payload)
        + json.dumps(final_reader_payload)
    )
    # Secret-safe assertion shape (the frozen 05F rule): both
    # forbidden-marker checks compute a boolean first and assert only
    # the boolean, with fixed non-sensitive messages.
    green_claim_present = "GREEN" in scenario_surfaces
    assert not green_claim_present, (
        "a V3-05G restart scenario surface carried the forbidden "
        "GREEN semantic token; the full surface is suppressed"
    )
    scenario_secret_leak = FIXTURE_SECRET in scenario_surfaces
    assert not scenario_secret_leak, (
        "a V3-05G restart scenario surface carried the forbidden "
        "secret marker; the full surface is suppressed"
    )


@requires_prefect_poc
def test_scheduled_execution_restart_before_claim_consumes_one_persisted_run(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-05G restart-before-claim row, complete: TWO fresh
    # executor processes against the SAME one temporary Prefect
    # root/SQLite/empty cwd. Phase A creates the frozen synthetic
    # ``daily-review-sidecar`` flow/deployment/schedule, materializes
    # exactly one future SCHEDULED run through the unchanged one-shot
    # scheduler, and exits before any API server or Runner exists
    # (zero listeners, zero engine children — proven by the phase-A
    # guard snapshot). After phase A and its own fresh reader have
    # fully exited through the spawn gates' natural-exit
    # owned-process proofs, phase B reopens the same store, recreates
    # no row, invokes no scheduler, registers the SAME existing
    # deployment row with the pinned Runner registry through the
    # established direct sink, and runs the one test-owned loopback
    # API plus exactly one ``Runner.start(run_once=True)`` cycle that
    # consumes the already-materialized run once. The final fresh
    # reader shows the SAME flow_run_id transitioned from SCHEDULED
    # (phase A) to terminal COMPLETED with exactly one task row,
    # run_count 1, final counts one flow/flow-run/deployment/schedule/
    # task-run, and no duplicate or successor run. No direct flow
    # call, no manually-set RUNNING state, and no post-claim crash or
    # replay claim exists anywhere in the scenario — this is
    # restart-before-claim operational evidence only, never claimed/
    # RUNNING crash recovery. Every 05F ownership, guard, isolation,
    # and cleanup guarantee runs unchanged (both executors run under
    # the SAME inherited guard with the same frozen teardown, single
    # tree-wide listen grant, one engine child in phase B alone, and
    # the cleanup-proof-preserved root on any proof failure); the
    # safe reader gained exactly the one additive fixed ``Scheduled``
    # state name for the phase-A observation, and no message,
    # payload, log, parameter, or result surface was added anywhere.
    # Nothing here creates, validates, promotes, or infers a
    # DailyReviewSidecarSemanticOutcome or GREEN claim.
    if sys.platform != "linux":
        # 05G isolation boundary (ADR): Linux-only, skipped as a
        # genuine skip before any Prefect import, environment
        # mutation, file/process creation, or socket activity — never
        # an inert return that would pass silently on other platforms.
        pytest.skip(
            "V3-05G bounded Prefect scheduled restart execution is "
            "Linux-only (requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    state_root = tmp_path / "scheduled-execution-restart-state-root"
    state_root.mkdir()
    # Physical store separation, proven pre-launch on resolved paths
    # only (the 05B rule): inside the OS temp directory, outside the
    # checkout — disjoint from the repo data/ tree and the domain DB
    # without enumerating, statting, or opening anything inside them.
    # ONE root serves BOTH process phases.
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    db_path = state_root / _V3_05F_DB_FILE_NAME
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    phase_a_start = tmp_path / "restart-phase-a-executor-start"
    phase_a_start.mkdir()
    phase_b_start = tmp_path / "restart-phase-b-executor-start"
    phase_b_start.mkdir()
    # The deployment entrypoint phase A routes is the frozen 05F
    # success fixture (the phase-B flow-run process loads this exact
    # file); the 05G fixture module is not used by the restart row.
    fixture_path = PROJECT_ROOT / _V3_05F_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path
    # Literal honesty for the shared child programs (plain strings, so
    # the parent proves its one additive restart routing
    # constant-by-constant, boolean-only operands with a fixed
    # message): the two phase labels, the new fixed phase-A completion
    # stage, and the one additive reader-allowlisted state name must
    # all appear in the shared sources.
    restart_literals_present = (
        _V3_05G_RESTART_PHASE_A in _V3_05F_EXECUTOR_CHILD_SOURCE
        and _V3_05G_RESTART_PHASE_B in _V3_05F_EXECUTOR_CHILD_SOURCE
        and _V3_05G_MATERIALIZE_FINAL_STAGE
        in _V3_05F_EXECUTOR_CHILD_SOURCE
        and _V3_05G_SCHEDULED_STATE_NAME in _V3_05F_READER_CHILD_SOURCE
    )
    assert restart_literals_present, (
        "the shared V3-05F executor/reader child programs lost the "
        "V3-05G restart phase literals"
    )

    cleanup_proof = _V3_05FCleanupProof()
    try:
        _run_v3_05g_restart_before_claim_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            phase_a_start=phase_a_start,
            phase_b_start=phase_b_start,
            db_path=db_path,
            cleanup_proof=cleanup_proof,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.


# ---------------------------------------------------------------------------
# V3-06A — the Prefect typed sidecar application-port vertical slice: one
# bounded scheduled ``daily-review-sidecar`` run whose sole flow-run
# process calls, through one explicitly injected typed test-owned
# application port, the existing
# ``SidecarNextIntentIssuanceService.issue_next_intent`` application
# service over the strict ``DailyReviewSidecarRepository`` port of one
# freshly initialized isolated V3 ``CandidateStore`` — exactly one
# ``prepare`` ``INTENT`` issuance, its exact replay, one fixed
# controlled application failure, and one test-controlled
# missing/unavailable Prefect runtime reported as a fixed fail-closed
# blocker before any application-port invocation. ADR:
# docs/architecture/2026-11-02-v3-06a-prefect-typed-sidecar-port-adr.md
# (isolated test-only vertical slice: no production behavior change, no
# production caller, no change to trader/runtime/sidecar_prefect_poc.py,
# no execution of PREPARE, no manifest publication, no Agent, no
# ``completed`` checkpoint, and no semantic outcome is created,
# validated, promoted, inferred, or claimed anywhere in this section).
_V3_06A_FIXTURE_RELATIVE_PATH = (
    "tests/fixtures/v3_06a_typed_sidecar_port_fixture.py"
)
_V3_06A_FLOW_ENTRYPOINT_ATTR = "v3_06a_typed_sidecar_flow"
#: The frozen synthetic flow and sole-task name (the existing
#: ``daily-review-sidecar`` literal this boundary extends, so the typed
#: port slice shares one synthetic flow identity with the 05F/05G
#: scheduled sidecar instead of introducing a new name).
_V3_06A_FLOW_AND_TASK_NAME = "daily-review-sidecar"
_V3_06A_DEPLOYMENT_NAME = "typed-sidecar-application-port-poc-06a"
_V3_06A_DEPLOYMENT_SCHEDULE_SLUG = "v3-06a-sidecar-poc"
_V3_06A_RUNNER_NAME = "v3-06a-bounded-runner"
_V3_06A_WORK_QUEUE_NAME = "v3-06a-bounded-runner-queue"
#: The frozen one-minute UTC cron of the one test-owned deployment
#: schedule (deterministic in scope: every occurrence falls inside the
#: pinned scheduler's PT5M scheduled-time horizon, and the first
#: scheduled time stays bounded by the unchanged 120 s
#: materialization-window check).
_V3_06A_CRON = "* * * * *"
_V3_06A_TIMEZONE = "UTC"
_V3_06A_REQUEST_ENVIRONMENT_NAME = "V3_06A_TYPED_PORT_REQUEST"
_V3_06A_REQUEST_FILE_NAME = "v3-06a-request.json"
_V3_06A_V3_DB_FILE_NAME = "v3-store.db"
_V3_06A_TERMINAL_STATE_TYPE = "COMPLETED"
_V3_06A_TERMINAL_FAILURE_STATE_TYPE = "FAILED"
_V3_06A_COMPLETED_STATE_NAME = "Completed"
_V3_06A_FAILED_STATE_NAME = "Failed"
_V3_06A_EXECUTOR_DEADLINE_SECONDS = 600

#: The frozen synthetic flow and sole-task name of the additive V3-06C
#: prepare-effect-proof boundary — a distinct literal (never the
#: 05F/05G or 06B names), mirroring the fixture module's own constant,
#: so the 06A/06B reader assertions stay exact.
_V3_06C_FLOW_AND_TASK_NAME = "daily-review-sidecar-prepare-effect-proof"

#: The one importable V3-06C deployment entrypoint of the same single
#: fixture module (the dedicated read-only verify-prepare-effect flow).
_V3_06C_FLOW_ENTRYPOINT_ATTR = "v3_06c_verify_prepare_effect_flow"

#: The additive V3-06C typed-port mode token of the test-owned request.
_V3_06C_PORT_MODE = "verify_prepare_effect"

#: The fixed opaque prefix of every derived prepare effect-proof id
#: (the frozen c3b module's own literal, mirrored here because this
#: module's V3-06A section holds no parent-process application import).
_V3_06C_PROOF_ID_PREFIX = "drspepp_"

#: The additive V3-06C controlled missing-evidence typed-port mode
#: token of the test-owned request (the rejection row).
_V3_06C_MISSING_EVIDENCE_PORT_MODE = (
    "verify_prepare_effect_missing_evidence"
)

#: The fixed exception class name of the one observed rejection
#: classification (the frozen c3b module's own public exception class,
#: mirrored as a literal because no parent process imports it).
_V3_06C_REJECTION_EXCEPTION_CLASS = "SidecarPrepareEffectProofRejection"

#: The frozen synthetic flow and sole-task name of the additive V3-06D
#: prepare-completion boundary — a distinct literal (never the
#: 05F/05G, 06B, or 06C names), mirroring the fixture module's own
#: constant, so the 06A/06B/06C reader assertions stay exact.
_V3_06D_FLOW_AND_TASK_NAME = "daily-review-sidecar-prepare-completion"

#: The one importable V3-06D deployment entrypoint of the same single
#: fixture module (the dedicated proof-gated prepare-completion flow).
_V3_06D_FLOW_ENTRYPOINT_ATTR = "v3_06d_complete_prepare_flow"

#: The additive V3-06D typed-port mode token of the test-owned request
#: (the proof-gated completion success row).
_V3_06D_PORT_MODE = "complete_prepare"

#: The additive V3-06D lease-fence typed-port mode token of the
#: test-owned request (the zero-write fence rejection row; the port
#: derives this row's occurrence time from the durable lease_until).
_V3_06D_FENCE_PORT_MODE = "complete_prepare_lease_fence"

#: The fixed committed disposition literal of the frozen c3c closed
#: classification vocabulary (mirrored as a literal because no parent
#: process imports the c3c module).
_V3_06D_COMMITTED_DISPOSITION = "committed"

#: The fixed zero-write fence disposition literal of the frozen c3c
#: closed classification vocabulary (equality at the lease boundary, no
#: grace window), mirrored as a literal for the same reason.
_V3_06D_FENCE_DISPOSITION = "ownership_or_time_fence_rejected"

#: The fixed absent-identifier literal of the 06D safe tuple for every
#: zero-write disposition (mirroring the fixture module's own
#: constant; no checkpoint exists to name).
_V3_06D_ABSENT_IDENTIFIER = ""

#: The fixed opaque prefix of every service-minted completion
#: idempotency key (the frozen c3c module's own literal, mirrored for
#: the children's in-child key-shape boolean; the key value itself
#: stays unexposed).
_V3_06D_COMPLETION_KEY_PREFIX = "drspcik_"

#: The frozen continuation-projection values of the durable prefix-2
#: prepare-completed shape the 06D success row observes: the phase is
#: complete, the next deterministic boundary is the spawn intent, and
#: no sequence-3 row ever exists in this slice.
_V3_06D_PROJECTION_AFTER_COMPLETION = {
    "action": "append_exact_next_phase_intent",
    "phase": "spawn",
    "progress": "prepare_completed",
    "prerequisite": "none",
    "checkpoint_count": 2,
}

#: The frozen synthetic flow and sole-task name of the additive V3-06E
#: spawn-intent boundary — a distinct literal (never the 05F/05G, 06B,
#: 06C, or 06D names), mirroring the fixture module's own constant, so
#: every earlier reader assertion stays exact.
_V3_06E_FLOW_AND_TASK_NAME = "daily-review-sidecar-spawn-intent"

#: The one importable V3-06E deployment entrypoint of the same single
#: fixture module (the dedicated proof-gated spawn-intent flow).
_V3_06E_FLOW_ENTRYPOINT_ATTR = "v3_06e_issue_spawn_intent_flow"

#: The additive V3-06E typed-port mode token of the test-owned request
#: (the spawn-intent success row).
_V3_06E_PORT_MODE = "issue_spawn_intent"

#: The additive V3-06E lease-fence typed-port mode token of the
#: test-owned request (the C4A zero-write fence rejection row; the port
#: derives this row's C4A occurrence time from the durable lease_until
#: while the preceding real C3C call keeps the request's valid leased
#: instant).
_V3_06E_FENCE_PORT_MODE = "issue_spawn_intent_lease_fence"

#: The fixed committed disposition literal of the frozen c4a closed
#: classification vocabulary (mirrored as a literal because no parent
#: process imports the c4a module).
_V3_06E_COMMITTED_DISPOSITION = "committed"

#: The fixed zero-write fence disposition literal of the frozen c4a
#: closed classification vocabulary (equality at the lease boundary, no
#: grace window), mirrored as a literal for the same reason.
_V3_06E_FENCE_DISPOSITION = "ownership_or_time_fence_rejected"

#: The fixed absent-identifier literal of the 06E safe tuple for every
#: zero-write C4A disposition (mirroring the fixture module's own
#: constant; no sequence-3 checkpoint exists to name).
_V3_06E_ABSENT_IDENTIFIER = ""

#: The fixed opaque prefix of every service-minted spawn-intent
#: idempotency key (the frozen c4a module's own literal, mirrored for
#: the children's in-child key-shape boolean; the key value itself
#: stays unexposed).
_V3_06E_SPAWN_KEY_PREFIX = "drssik_"

#: The fixed opaque prefix of every service-minted spawn-intent
#: operation key (the frozen c4a module's own operation-key literal:
#: the c4a service mints a distinct operation key for the one
#: sequence-3 SPAWN INTENT row, where the c3c completion service
#: reused the persisted prepare operation key; mirrored for the
#: children's in-child row-aware key-shape boolean; the key value
#: itself stays unexposed).
_V3_06E_SPAWN_OPERATION_KEY_PREFIX = "drssop_"

#: The fixed opaque prefix of every derived spawn-descriptor id (the
#: frozen c4a module's own literal, mirrored for the 06E success row's
#: evidence-shape assertion; the descriptor value itself stays
#: unexposed).
_V3_06E_DESCRIPTOR_ID_PREFIX = "drssd_"

#: The frozen continuation-projection values of the durable prefix-3
#: spawn-intent shape the 06E success row observes: the durable
#: progress is spawn_intent_committed, the only projectable action
#: reconciles or proves the current phase effect, and no sequence-4 or
#: later row ever exists in this slice.
_V3_06E_PROJECTION_AFTER_SPAWN_INTENT = {
    "action": "reconcile_or_prove_current_phase_effect",
    "phase": "spawn",
    "progress": "spawn_intent_committed",
    "prerequisite": "none",
    "checkpoint_count": 3,
}

#: The fixed allowlisted payload ``stage`` labels the V3-06A executor
#: child may carry (mirrored verbatim inside the child program): the
#: 05F locator plus the one additive ``v3-store-setup`` boundary; the
#: scheduled-row observation stays ONE coarse label carrying its
#: single bare exact expected-count assertion, and the runner span
#: carries only its coarse construction label plus the one
#: ``runner-poller-run-once`` instrumentation marker proving the
#: pinned scheduled-poller ``run_once`` boundary ran — the temporary
#: substage/context-entry diagnostics added across the earlier
#: Codex rerun rounds were removed once the replay row's root cause
#: was verified (the pinned ``Runner`` shutdown pause; ADR).
_V3_06A_PAYLOAD_STAGE_LABELS = (
    "imports-settings",
    "v3-store-setup",
    "db-fixture-setup",
    "docket-scheduler",
    "scheduled-row-observation",
    "api-server-start",
    "runner-construction",
    "runner-deployment-registration",
    "runner-start",
    "runner-poller-run-once",
    "runner-run-once-complete",
    "post-run-count-check",
    "terminal-observation",
    "server-teardown",
)

_V3_06A_FINAL_PAYLOAD_STAGE = "server-teardown"

#: The closed sets behind the 06A-only safe post-run diagnostic
#: appendix: exactly five count keys (each value a true ``int`` within
#: ``0..3``), two state-sequence fields (exact ``list`` of at most
#: three literals drawn from the frozen state tuple), and the crash
#: classification triple (one closed-set category, at most three
#: validated base-10 exit codes, and at most three strict-lowercase
#: 64-hex exception-class fingerprints). The executor
#: status below renders the diagnostic only after every field passes
#: this contract; any invalid or missing field leaves the unchanged
#: sanitized shared 05F base status.
_V3_06A_DIAGNOSTIC_COUNT_KEYS = (
    "flow",
    "flow_run",
    "task_run",
    "deployment",
    "deployment_schedule",
)
_V3_06A_DIAGNOSTIC_STATE_LABELS = (
    "COMPLETED",
    "CRASHED",
    "FAILED",
    "SCHEDULED",
    "RUNNING",
    "PENDING",
    "UNKNOWN",
)
#: Closed-set safe flow-crash categories for the 06A post-run
#: diagnostic: ``none`` (no CRASHED flow_run_state rows), ``process_exit``
#: (every selected crash message matched the pinned Prefect 3.8.8
#: non-zero-exit template), ``runner_start_failure`` (every message matched
#: the fixed process-start prefix), one of the eight fixed
#: ``exception_*`` labels (every message matched the pinned Prefect
#: 3.8.8 generic crashed-state template — fixed prefix, one
#: allowlisted exception class, and the ``": "`` separator — and all
#: mapped to that one class's label), one of the five fixed-message
#: labels (every message matched one of the four exact source-verified
#: Prefect 3.8.8 crashed-state branches — runtime cancellation,
#: interrupt signal, termination signal, or Python system exit — or
#: one of the two pinned httpx transport templates collapsed to the
#: one static ``exception_server_contact`` label: the fixed
#: server-contact prefix with a nonempty dynamic suffix, or the exact
#: Request-to-url shape with its required separator, nonempty suffix,
#: and trailing period; the url and the entire dynamic suffix are
#: always discarded), ``exception_unlisted`` (every
#: message matched that same pinned template with a syntactically
#: valid ASCII Python exception-class identifier OUTSIDE the
#: eight-name allowlist — one static category whose rows each
#: contribute the SHA-256 fingerprint of their class identifier only
#: to the bounded ``flow_crash_exception_class_hashes`` list, never
#: the identifier itself and never the dynamic suffix),
#: ``other_crash`` (none matched), ``mixed`` (only some matched;
#: unlisted-class fingerprints collected along the way may still be
#: reported), and ``unavailable`` (query or parse failure). The child
#: checks fixed runner, crashed-state, and server-contact templates
#: then discards each message, so only these labels, bounded
#: validated base-10 exit codes, and bounded strict-lowercase 64-hex
#: class fingerprints ever reach the diagnostic surface. The
#: category/hash pairing is enforced too: ``exception_unlisted``
#: carries one to three fingerprints, ``mixed`` at most three, and
#: every other category none.
_V3_06A_DIAGNOSTIC_FLOW_CRASH_CATEGORIES = (
    "none",
    "process_exit",
    "runner_start_failure",
    "exception_os_error",
    "exception_timeout_error",
    "exception_runtime_error",
    "exception_connection_error",
    "exception_cancelled_error",
    "exception_keyboard_interrupt",
    "exception_memory_error",
    "exception_recursion_error",
    "exception_runtime_cancelled",
    "exception_interrupt_signal",
    "exception_termination_signal",
    "exception_system_exit",
    "exception_server_contact",
    "exception_unlisted",
    "other_crash",
    "mixed",
    "unavailable",
)


#: The fixed replay stage-trace marker labels written beneath
#: PREFECT_HOME (the scenario state root) when the child environment
#: gates V3_06A_REPLAY_STAGE_TRACE on replay mode: the closed name
#: set of nine fixture labels plus fixed engine-side context and
#: boundary labels: one context-create marker before fixture flow,
#: engine_run_flow_return, one metrics-exit variant, and one
#: signals-exit variant per valid block. Repeat-exit is recognized
#: but invalid as a block position, for classifying repeated exits.
#: The per-block written order is the positions tuple below.
#: The four fixed successful-boundary fixture labels
#: (``service_call_return``, ``store_close_complete``,
#: ``task_function_return``, ``flow_function_return``) split the
#: replay tail into deterministic success points: the marker sequence
#: seen on the next replay run distinguishes an engine failure before
#: the typed application method returns (sequence stops at
#: ``port_method_entry`` or between it and ``port_success_return``),
#: while the store closes (between ``service_call_return`` and
#: ``store_close_complete``), while the task/flow function bodies
#: finish (between ``port_success_return`` and
#: ``flow_function_return``), or after both function bodies returned
#: (the block still ends at ``flow_function_return``). The engine
#: import-boundary positions then split the engine-main window after
#: the fixture flow body returned: ``engine_run_flow_return`` is
#: appended only after the pinned 3.8.8 engine main's
#: ``flow_engine.run_flow`` call returned normally, and one of the
#: two metrics-exit variants only after the engine main's
#: ``RunMetrics`` context exited normally —
#: ``engine_run_metrics_exit_clean`` when the proxy ``__exit__``
#: received no exception (its exception-type argument is None) and
#: ``engine_run_metrics_exit_body_exception`` when it received one
#: (that argument is not None — the variant discloses only that fact,
#: never the exception's type or any other field) — so a block ending
#: at ``flow_function_return`` localizes the failure inside
#: ``flow_engine.run_flow`` after the fixture flow body returned, a
#: block reaching ``engine_run_flow_return`` but ending before either
#: variant localizes it after ``run_flow`` returned but before or
#: inside the result drive (``_drive_run_flow_result``) or the metrics
#: context exit, a block closing in the body-exception variant (with
#: the process sequence still ending in an engine error marker and
#: ``engine_main_exception``) localizes a ``run_flow`` /
#: ``_drive_run_flow_result`` body exception propagated through the
#: ``RunMetrics`` context boundary, and a block closing in the clean
#: variant (with the process sequence still ending in
#: ``engine_main_exception``) localizes the failure after the metrics
#: context exited without a body exception, into the context-exit
#: aftermath and the outer engine handling. The two fixed
#: signals-exit variants then close the block after the metrics
#: variant: the pinned 3.8.8 engine main wraps its whole body in
#: ``with handle_engine_signals(flow_run_id):``, and the probe-side
#: signals proxy records one of the two variants at that context
#: boundary's input — before delegating to the original ``__exit__``
#: — selected solely by whether the boundary's exception-type
#: argument is None, so a pinned handler that catches the body
#: exception and raises its own SystemExit still leaves the fixed
#: input marker; ``engine_signals_exit_clean`` means the outer
#: boundary received no body exception (localizing any later failure
#: after that boundary, into the original exit's own no-exception
#: path and the module/interpreter teardown), and
#: ``engine_signals_exit_body_exception`` means it received one
#: (disclosing only that fact, never its type or any other field)
#: despite the metrics context having exited cleanly — localizing
#: the exception into the exit machinery between the two context
#: boundaries — while a block ending at the metrics variant with no
#: signals marker at all localizes a hard process death before the
#: outer boundary was ever reached.
_V3_06A_REPLAY_STAGE_MARKER_LABELS = (
    "engine_signals_context_create",
    "engine_metrics_import_hook_seen",
    "engine_metrics_wrap_module_missing",
    "engine_metrics_wrap_factory_missing",
    "engine_metrics_wrap_install_failed",
    "engine_metrics_wrap_installed",
    "engine_metrics_wrap_already_armed",
    "engine_run_metrics_factory_enter",
    "engine_run_metrics_factory_return",
    "engine_run_metrics_enter_return",
    "module_import",
    "flow_entry",
    "task_entry",
    "port_method_entry",
    "service_call_return",
    "store_close_complete",
    "port_success_return",
    "task_function_return",
    "flow_function_return",
    "engine_run_flow_return",
    "engine_run_metrics_exit_clean",
    "engine_run_metrics_exit_body_exception",
    "engine_signals_exit_clean",
    "engine_signals_exit_body_exception",
    "engine_signals_exit_repeat",
)

#: Each block starts with signals-context creation, then the metrics
#: import hook and one first wrap outcome, then a second metrics
#: import hook sighting whose runtime wrapper outcome is the fixed
#: already-armed marker. Module import follows before the three
#: metrics factory entry/return and __enter__ events, then the
#: fixture flow and nine fixture stages, then the engine run-flow
#: boundary and one metrics- and signals-exit variant. Repeat-exit
#: is closed but never a valid position.
_V3_06A_REPLAY_STAGE_BLOCK_POSITIONS = (
    ("engine_signals_context_create",),
    ("engine_metrics_import_hook_seen",),
    (
        "engine_metrics_wrap_module_missing",
        "engine_metrics_wrap_factory_missing",
        "engine_metrics_wrap_install_failed",
        "engine_metrics_wrap_installed",
        "engine_metrics_wrap_already_armed",
    ),
    ("engine_metrics_import_hook_seen",),
    ("engine_metrics_wrap_already_armed",),
    ("module_import",),
    ("engine_run_metrics_factory_enter",),
    ("engine_run_metrics_factory_return",),
    ("engine_run_metrics_enter_return",),
    ("flow_entry",),
    ("task_entry",),
    ("port_method_entry",),
    ("service_call_return",),
    ("store_close_complete",),
    ("port_success_return",),
    ("task_function_return",),
    ("flow_function_return",),
    ("engine_run_flow_return",),
    (
        "engine_run_metrics_exit_clean",
        "engine_run_metrics_exit_body_exception",
    ),
    (
        "engine_signals_exit_clean",
        "engine_signals_exit_body_exception",
    ),
)

#: Two blocks of twenty accepted positions are the maximum trace.
_V3_06A_REPLAY_STAGE_MARKER_BOUND = 40

#: The replay stage-marker trace read limit: the list bound over
#: newline-terminated ASCII lines of at most the longest fixed label,
#: plus one sentinel byte — a read that returns the full limit proves
#: the trace is oversized.
_V3_06A_REPLAY_STAGE_MARKER_READ_LIMIT = (
    _V3_06A_REPLAY_STAGE_MARKER_BOUND
    * (max(len(label) for label in _V3_06A_REPLAY_STAGE_MARKER_LABELS) + 1)
    + 1
)

#: The closed stage-trace status literals behind the fixed
#: supplementary replay diagnostic below: exactly one literal per
#: branch of the bounded trace read and its strict validation, so a
#: collapsed empty marker list is never ambiguous again —
#: ``unavailable`` (the fixed trace path could not be opened or
#: read), ``empty`` (a zero-byte trace), ``truncated`` (content
#: missing the writer's final newline — a torn final write, not a
#: sequence failure), ``malformed`` (bytes that cannot decode as the
#: ASCII fixed-label lines the writer produces), ``oversized`` (a
#: read that returned the full limit, so the sentinel byte exists),
#: ``invalid_sequence`` (a decoded sequence the strict full-list
#: fixed label/order validator rejects), and ``valid`` (one it
#: accepts). The status is one fixed literal only; no trace text,
#: byte, read error detail, or errno ever joins it.
_V3_06A_REPLAY_STAGE_TRACE_STATUSES = (
    "unavailable",
    "empty",
    "truncated",
    "malformed",
    "oversized",
    "invalid_sequence",
    "valid",
)

#: Closed stage-family groups for first-rejected-line classification:
#: each fixture stage, run-flow boundary, metrics exit variants, the
#: metrics import-hook marker, each metrics wrap state, each metrics
#: factory/enter event, signals context creation, each signals-exit
#: variant, and repeated exit. Group membership selects a fixed
#: reason; the rejected label itself is never surfaced.
_V3_06A_REPLAY_STAGE_TRACE_MODULE_IMPORT_LABELS = (
    "module_import",
)
_V3_06A_REPLAY_STAGE_TRACE_FLOW_ENTRY_LABELS = (
    "flow_entry",
)
_V3_06A_REPLAY_STAGE_TRACE_TASK_ENTRY_LABELS = (
    "task_entry",
)
_V3_06A_REPLAY_STAGE_TRACE_PORT_METHOD_ENTRY_LABELS = (
    "port_method_entry",
)
_V3_06A_REPLAY_STAGE_TRACE_SERVICE_CALL_RETURN_LABELS = (
    "service_call_return",
)
_V3_06A_REPLAY_STAGE_TRACE_STORE_CLOSE_COMPLETE_LABELS = (
    "store_close_complete",
)
_V3_06A_REPLAY_STAGE_TRACE_PORT_SUCCESS_RETURN_LABELS = (
    "port_success_return",
)
_V3_06A_REPLAY_STAGE_TRACE_TASK_FUNCTION_RETURN_LABELS = (
    "task_function_return",
)
_V3_06A_REPLAY_STAGE_TRACE_FLOW_FUNCTION_RETURN_LABELS = (
    "flow_function_return",
)
_V3_06A_REPLAY_STAGE_TRACE_RUN_FLOW_BOUNDARY_LABELS = (
    "engine_run_flow_return",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_EXIT_LABELS = (
    "engine_run_metrics_exit_clean",
    "engine_run_metrics_exit_body_exception",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_IMPORT_HOOK_SEEN_LABELS = (
    "engine_metrics_import_hook_seen",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_MODULE_MISSING_LABELS = (
    "engine_metrics_wrap_module_missing",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_FACTORY_MISSING_LABELS = (
    "engine_metrics_wrap_factory_missing",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_INSTALL_FAILED_LABELS = (
    "engine_metrics_wrap_install_failed",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_INSTALLED_LABELS = (
    "engine_metrics_wrap_installed",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_ALREADY_ARMED_LABELS = (
    "engine_metrics_wrap_already_armed",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_FACTORY_ENTER_LABELS = (
    "engine_run_metrics_factory_enter",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_FACTORY_RETURN_LABELS = (
    "engine_run_metrics_factory_return",
)
_V3_06A_REPLAY_STAGE_TRACE_METRICS_ENTER_RETURN_LABELS = (
    "engine_run_metrics_enter_return",
)
_V3_06A_REPLAY_STAGE_TRACE_SIGNALS_CONTEXT_CREATE_LABELS = (
    "engine_signals_context_create",
)
_V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_CLEAN_LABELS = (
    "engine_signals_exit_clean",
)
_V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_BODY_EXCEPTION_LABELS = (
    "engine_signals_exit_body_exception",
)
_V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_REPEAT_LABELS = (
    "engine_signals_exit_repeat",
)

#: The closed first-rejected-line reason literals behind the fixed
#: supplementary replay diagnostic below, emitted only beside the
#: ``invalid_sequence`` status: exactly one literal per branch of the
#: classification of the single decoded trace line at the end of the
#: already validated prefix — ``empty_label`` (that line is exactly
#: the empty string), ``unknown_label`` (it is not a member of the
#: closed marker label set above), ``third_block`` (it is
#: ``engine_signals_context_create`` and the validated prefix already
#: carries the two context-create openers the replay bound allows, so this
#: line would open a third block), ``module_import_marker`` /
#: ``flow_entry_marker`` / ``task_entry_marker`` /
#: ``port_method_entry_marker`` / ``service_call_return_marker`` /
#: ``store_close_complete_marker`` / ``port_success_return_marker`` /
#: ``task_function_return_marker`` / ``flow_function_return_marker`` /
#: ``run_flow_boundary`` / ``metrics_exit_variant`` /
#: ``metrics_import_hook_seen_marker`` /
#: ``metrics_wrap_module_missing_marker`` /
#: ``metrics_wrap_factory_missing_marker`` /
#: ``metrics_wrap_install_failed_marker`` /
#: ``metrics_wrap_installed_marker`` /
#: ``metrics_wrap_already_armed_marker`` /
#: ``metrics_factory_enter_marker`` / ``metrics_factory_return_marker`` /
#: ``metrics_enter_return_marker`` /
#: ``signals_context_create_marker`` / ``signals_exit_clean_marker`` /
#: ``signals_exit_body_exception_marker`` /
#: ``signals_exit_repeat_marker`` (any other closed-set
#: label at that rejected position, named by its closed membership
#: in exactly one of the twenty-four fixed stage-family label
#: groups above; each fixture stage and each metrics and signals
#: lifecycle label has its own group), and
#: ``unclassified`` (the fixed fallback for a first rejected line
#: that cannot be classified under those closed comparisons — a
#: closed-set label in none of the groups). The reason is one fixed
#: literal only; the group name is the sole surfaced value: the
#: rejected line itself is never stringified, interpolated, logged,
#: or emitted, and never joins the reason or any other surface.
_V3_06A_REPLAY_STAGE_TRACE_INVALID_REASONS = (
    "empty_label",
    "unknown_label",
    "third_block",
    "module_import_marker",
    "flow_entry_marker",
    "task_entry_marker",
    "port_method_entry_marker",
    "service_call_return_marker",
    "store_close_complete_marker",
    "port_success_return_marker",
    "task_function_return_marker",
    "flow_function_return_marker",
    "run_flow_boundary",
    "metrics_exit_variant",
    "metrics_import_hook_seen_marker",
    "metrics_wrap_module_missing_marker",
    "metrics_wrap_factory_missing_marker",
    "metrics_wrap_install_failed_marker",
    "metrics_wrap_installed_marker",
    "metrics_wrap_already_armed_marker",
    "metrics_factory_enter_marker",
    "metrics_factory_return_marker",
    "metrics_enter_return_marker",
    "signals_context_create_marker",
    "signals_exit_clean_marker",
    "signals_exit_body_exception_marker",
    "signals_exit_repeat_marker",
    "unclassified",
)


def _v3_06a_validate_replay_stage_markers(markers):
    # Bounded two-block sequence validation shared by the trace read and
    # the collapsed post-run diagnostic: the only accepted trace is up
    # to two process blocks, each block a prefix of the fixed stage
    # positions above — the block closes with exactly one of the two
    # fixed metrics-exit variants after ``engine_run_flow_return``,
    # then exactly one of the two fixed signals-exit variants —
    # a fresh signals-context creation opens the next block even when the
    # previous block ended early, and two replay cycles are the
    # maximum. Returns the marker list unchanged, or ``None`` so each
    # caller can collapse to its sanitized fallback.
    if (
        type(markers) is not list
        or len(markers) > _V3_06A_REPLAY_STAGE_MARKER_BOUND
    ):
        return None
    positions = _V3_06A_REPLAY_STAGE_BLOCK_POSITIONS
    block_count = 0
    order_pos = 0
    for marker in markers:
        if type(marker) is not str:
            return None
        if order_pos >= len(positions):
            # The previous block already closed at its signals-exit
            # variant; only a fresh leading marker may follow.
            if marker != positions[0][0]:
                return None
            block_count += 1
            order_pos = 0
        elif order_pos and marker == positions[0][0]:
            # A fresh leading marker opens the next block even when the
            # previous block ended early; a third block never fits the
            # two replay cycles.
            block_count += 1
            order_pos = 0
        if block_count > 2:
            return None
        if marker not in positions[order_pos]:
            return None
        order_pos += 1
        if block_count == 0:
            block_count = 1
    return markers


def _v3_06a_read_replay_stage_markers(state_root):
    # Replay-only trace read from the fixed path beneath the state root:
    # one bounded binary read, then the strict ASCII, termination, and
    # block-order validation above; a missing, unreadable, oversized,
    # unterminated, non-ASCII, or malformed trace collapses to an empty
    # marker list — file contents and malformed values never surface.
    try:
        with open(
            os.path.join(state_root, "v3_06a_replay_stage_trace.log"),
            "rb",
        ) as trace_handle:
            trace_bytes = trace_handle.read(
                _V3_06A_REPLAY_STAGE_MARKER_READ_LIMIT
            )
    except OSError:
        return []
    if len(trace_bytes) == _V3_06A_REPLAY_STAGE_MARKER_READ_LIMIT:
        # Only an oversized trace can supply the sentinel byte.
        return []
    if not trace_bytes.endswith(b"\n"):
        # The writer terminates every marker line; anything else is an
        # empty or truncated trace.
        return []
    try:
        trace_lines = trace_bytes[:-1].decode("ascii").split("\n")
    except UnicodeDecodeError:
        return []
    markers = _v3_06a_validate_replay_stage_markers(trace_lines)
    return [] if markers is None else markers


def _v3_06a_replay_stage_trace_valid_prefix(trace_lines):
    # The supplementary prefix for a sequence-rejected trace: the
    # longest leading run of decoded trace lines that passes the
    # strict fixed label/order validator above. That validator is a
    # per-marker state machine, so acceptance is prefix-monotone — a
    # rejected run can never pass again by growing — and the longest
    # passing run ends exactly before the first invalid marker. It is
    # found here by binary search over prefix lengths that re-invokes
    # the unchanged validator itself (no duplicated order logic), so
    # every exposed entry is an already-accepted fixed label in
    # accepted order; the first invalid marker and everything after
    # it never enter the result.
    low = 0
    high = min(len(trace_lines), _V3_06A_REPLAY_STAGE_MARKER_BOUND)
    while low < high:
        midpoint = (low + high + 1) // 2
        if (
            _v3_06a_validate_replay_stage_markers(trace_lines[:midpoint])
            is None
        ):
            high = midpoint - 1
        else:
            low = midpoint
    return trace_lines[:low]


def _v3_06a_replay_stage_trace_invalid_reason(trace_lines, valid_prefix):
    # The fixed closed reason for the first rejected line of a
    # sequence-rejected trace: the single decoded line at the end of
    # the already validated prefix above — and nothing else — is
    # inspected, and only with the closed comparisons (exact
    # empty-string equality, membership in the fixed marker label
    # set, and, for ``engine_signals_context_create``, whether the
    # validated prefix already carries the two context-create openers the
    # replay bound allows, so this line would open a third block),
    # then closed membership in exactly one of the twenty-four fixed
    # stage-family label groups above, including singleton groups
    # for each fixture stage, the metrics import-hook marker, each
    # metrics wrap state, the three metrics factory/enter lifecycle
    # markers, signals-context creation, and each signals-exit marker. The
    # surfaced group
    # name — a
    # fixed reason literal — is the only value the classification
    # ever discloses about the rejected line: the line itself is
    # never stringified, interpolated, logged, or emitted, and never
    # enters any result, message, or error.
    index = len(valid_prefix)
    if index >= len(trace_lines):
        # Unreachable through the status reader below (a rejected
        # full list always has a line past its longest valid prefix);
        # the fixed fallback keeps the reason closed under any
        # reuse.
        return "unclassified"
    rejected_line = trace_lines[index]
    if rejected_line == "":
        return "empty_label"
    if rejected_line not in _V3_06A_REPLAY_STAGE_MARKER_LABELS:
        return "unknown_label"
    if (
        rejected_line == "engine_signals_context_create"
        and valid_prefix.count("engine_signals_context_create") == 2
    ):
        # Both replay blocks are already open in the validated
        # prefix; this line would open a third the bound never
        # allows.
        return "third_block"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_MODULE_IMPORT_LABELS:
        return "module_import_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_FLOW_ENTRY_LABELS:
        return "flow_entry_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_TASK_ENTRY_LABELS:
        return "task_entry_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_PORT_METHOD_ENTRY_LABELS:
        return "port_method_entry_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_SERVICE_CALL_RETURN_LABELS:
        return "service_call_return_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_STORE_CLOSE_COMPLETE_LABELS:
        return "store_close_complete_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_PORT_SUCCESS_RETURN_LABELS:
        return "port_success_return_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_TASK_FUNCTION_RETURN_LABELS:
        return "task_function_return_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_FLOW_FUNCTION_RETURN_LABELS:
        return "flow_function_return_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_RUN_FLOW_BOUNDARY_LABELS:
        return "run_flow_boundary"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_EXIT_LABELS:
        return "metrics_exit_variant"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_IMPORT_HOOK_SEEN_LABELS:
        return "metrics_import_hook_seen_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_MODULE_MISSING_LABELS:
        return "metrics_wrap_module_missing_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_FACTORY_MISSING_LABELS:
        return "metrics_wrap_factory_missing_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_INSTALL_FAILED_LABELS:
        return "metrics_wrap_install_failed_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_INSTALLED_LABELS:
        return "metrics_wrap_installed_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_METRICS_WRAP_ALREADY_ARMED_LABELS:
        return "metrics_wrap_already_armed_marker"
    if rejected_line in (
        _V3_06A_REPLAY_STAGE_TRACE_METRICS_FACTORY_ENTER_LABELS
    ):
        return "metrics_factory_enter_marker"
    if rejected_line in (
        _V3_06A_REPLAY_STAGE_TRACE_METRICS_FACTORY_RETURN_LABELS
    ):
        return "metrics_factory_return_marker"
    if rejected_line in (
        _V3_06A_REPLAY_STAGE_TRACE_METRICS_ENTER_RETURN_LABELS
    ):
        return "metrics_enter_return_marker"
    if rejected_line in (
        _V3_06A_REPLAY_STAGE_TRACE_SIGNALS_CONTEXT_CREATE_LABELS
    ):
        return "signals_context_create_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_CLEAN_LABELS:
        return "signals_exit_clean_marker"
    if rejected_line in (
        _V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_BODY_EXCEPTION_LABELS
    ):
        return "signals_exit_body_exception_marker"
    if rejected_line in _V3_06A_REPLAY_STAGE_TRACE_SIGNALS_EXIT_REPEAT_LABELS:
        return "signals_exit_repeat_marker"
    return "unclassified"


def _v3_06a_read_replay_stage_trace_status(state_root):
    # Fixed supplementary stage-trace classification: the same one
    # bounded binary read of the same fixed trace path as the
    # collapsed reader above (which stays unchanged for the accepted
    # marker list), classified instead into exactly one closed status
    # literal per read branch, plus — only when the strict validator
    # rejected the decoded sequence — the longest valid-marker prefix
    # above and the fixed closed reason for the single first
    # rejected line past that prefix. Every other branch exposes no
    # prefix and no reason at all. Nothing beyond the status literal,
    # that already-validated prefix, and that one reason literal
    # ever surfaces: the first invalid marker, any other trace text,
    # and any read failure detail stay discarded.
    try:
        with open(
            os.path.join(state_root, "v3_06a_replay_stage_trace.log"),
            "rb",
        ) as trace_handle:
            trace_bytes = trace_handle.read(
                _V3_06A_REPLAY_STAGE_MARKER_READ_LIMIT
            )
    except OSError:
        return "unavailable", [], None
    if len(trace_bytes) == _V3_06A_REPLAY_STAGE_MARKER_READ_LIMIT:
        # Only an oversized trace can supply the sentinel byte.
        return "oversized", [], None
    if not trace_bytes:
        return "empty", [], None
    if not trace_bytes.endswith(b"\n"):
        # The writer terminates every marker line; unterminated
        # content is a torn final write, not a sequence failure.
        return "truncated", [], None
    try:
        trace_lines = trace_bytes[:-1].decode("ascii").split("\n")
    except UnicodeDecodeError:
        return "malformed", [], None
    markers = _v3_06a_validate_replay_stage_markers(trace_lines)
    if markers is None:
        valid_prefix = _v3_06a_replay_stage_trace_valid_prefix(trace_lines)
        return (
            "invalid_sequence",
            valid_prefix,
            _v3_06a_replay_stage_trace_invalid_reason(
                trace_lines, valid_prefix
            ),
        )
    return "valid", [], None


def _v3_06a_attach_replay_stage_markers(payload, state_root):
    # Attach the validated marker list only to an already-present
    # collapsed post-run diagnostic; a child result without one is left
    # untouched for the sanitized assertions that follow. The fixed
    # stage-trace status literal joins it, with the supplementary
    # longest-valid-marker prefix and the fixed closed first-
    # rejected-line reason attached only when the strict sequence
    # validation rejected the trace — every other status exposes no
    # prefix and no reason at all.
    if not isinstance(payload, dict):
        return
    diagnostic = payload.get("post_run_diagnostic")
    if not isinstance(diagnostic, dict):
        return
    diagnostic["replay_stage_markers"] = _v3_06a_read_replay_stage_markers(
        state_root
    )
    (
        stage_trace_status,
        valid_prefix,
        invalid_reason,
    ) = _v3_06a_read_replay_stage_trace_status(state_root)
    diagnostic["replay_stage_trace_status"] = stage_trace_status
    if stage_trace_status == "invalid_sequence":
        diagnostic["replay_stage_trace_valid_prefix"] = valid_prefix
        diagnostic["replay_stage_trace_invalid_reason"] = invalid_reason


#: The fixed replay process-bootstrap marker labels the replay-only
#: test-owned sitecustomize probe writes beneath PREFECT_HOME (the
#: scenario state root): one ``python_start`` per probe-loading child
#: interpreter, then the wrapped engine-main entry, exactly one
#: engine-error category marker (one of the seventeen closed
#: exception-family categories or the fixed none category), and
#: exactly one terminal outcome marker.
_V3_06A_REPLAY_PROCESS_MARKER_LABELS = (
    "python_start",
    "engine_main_enter",
    "engine_error_import",
    "engine_error_input",
    "engine_error_file_missing",
    "engine_error_permission",
    "engine_error_connection",
    "engine_error_timeout",
    "engine_error_os_permission",
    "engine_error_os_missing_path",
    "engine_error_os_network",
    "engine_error_os_resource",
    "engine_error_os_other",
    "engine_error_os_unavailable",
    "engine_error_os_process",
    "engine_error_os_errno_unmapped",
    "engine_error_os_errno_unavailable",
    "engine_error_runtime",
    "engine_error_other",
    "engine_error_none",
    "engine_main_return",
    "engine_main_exception",
)

#: The per-process block positions of the bootstrap marker list: each
#: block is the interpreter-start marker, then the engine-entry marker,
#: then exactly one engine-error category marker (one of the seventeen
#: closed exception-family categories, or the fixed none category when
#: the engine main ends without a classified exception record), then
#: at most one of the two fixed terminal outcome markers.
_V3_06A_REPLAY_PROCESS_BLOCK_POSITIONS = (
    ("python_start",),
    ("engine_main_enter",),
    (
        "engine_error_import",
        "engine_error_input",
        "engine_error_file_missing",
        "engine_error_permission",
        "engine_error_connection",
        "engine_error_timeout",
        "engine_error_os_permission",
        "engine_error_os_missing_path",
        "engine_error_os_network",
        "engine_error_os_resource",
        "engine_error_os_other",
        "engine_error_os_unavailable",
        "engine_error_os_process",
        "engine_error_os_errno_unmapped",
        "engine_error_os_errno_unavailable",
        "engine_error_runtime",
        "engine_error_other",
        "engine_error_none",
    ),
    ("engine_main_return", "engine_main_exception"),
)

#: The replay process-bootstrap marker list bound: two child processes
#: (one per replay cycle) of at most four markers each.
_V3_06A_REPLAY_PROCESS_MARKER_BOUND = 8

#: The replay process-bootstrap trace read limit: the list bound over
#: newline-terminated ASCII lines of at most the longest fixed label,
#: plus one sentinel byte — a read that returns the full limit proves
#: the trace is oversized.
_V3_06A_REPLAY_PROCESS_MARKER_READ_LIMIT = (
    _V3_06A_REPLAY_PROCESS_MARKER_BOUND
    * (max(len(label) for label in _V3_06A_REPLAY_PROCESS_MARKER_LABELS) + 1)
    + 1
)

#: The replay process-bootstrap probe directory and trace file names
#: beneath the scenario state root (both mirrored verbatim inside the
#: executor child source and the probe source below).
_V3_06A_REPLAY_PROCESS_PROBE_DIR_NAME = "v3_06a_replay_process_probe"
_V3_06A_REPLAY_PROCESS_TRACE_FILE_NAME = "v3_06a_replay_process_trace.log"

#: The fixed sitecustomize source of the replay-only process-bootstrap
#: probe, written verbatim beneath the scenario's temporary state root
#: (test-owned temp state only, never the repository or the user home)
#: and loaded only by Python processes started inside a replay
#: ``Runner.start(run_once=True)`` window — the executor prefixes its
#: directory onto PYTHONPATH for exactly those windows, so the executor
#: interpreter itself, the already-started API server, and every
#: non-replay child never import it. Its entire behavior is fixed: one
#: ``python_start`` marker at load, a ``logging.Logger.handle`` wrap
#: that records one fixed engine-error category marker for the first
#: record of the exact ``prefect.engine`` logger carrying a valid
#: ``exc_info`` tuple — classifying only the exception type at
#: ``exc_info[0]`` via ``issubclass`` against the fixed families
#: (ImportError, ValueError, OSError, RuntimeError; every other type
#: maps to the closed catch-all category) and, when only the generic
#: OSError family matches, comparing the exception value itself
#: solely through ``isinstance`` against the closed allowlist of
#: built-in OSError subclasses (BlockingIOError,
#: InterruptedError, NotADirectoryError, ChildProcessError,
#: ProcessLookupError), each selecting its fixed generic-OS label,
#: with every unlisted subclass and every bare OSError then
#: classified through exactly one further read — its ``errno``
#: attribute via ``getattr``, read only on a value the classifier
#: itself first proves is an ``OSError`` instance (the record gate
#: validates the ``exc_info`` tuple shape alone and never
#: cross-validates the type and value slots, so every other value
#: maps straight to the fixed other label with no attribute read),
#: accepted only when that value's type is exactly the built-in
#: int — compared solely against the closed errno-constant table,
#: each mapped errno selecting its fixed generic-OS label, an
#: unmapped errno (an exact int present in no table row) selecting
#: the fixed unmapped-errno label, a non-OSError value mapping to
#: the fixed other label, and a missing, boolean, custom non-int,
#: or unreadable errno mapping to the fixed unavailable-errno
#: label —
#: never reading ``record.msg``, ``record.args``, a traceback frame,
#: or any exception value attribute beyond that single ``errno``
#: read, never emitting an exception name, message, arguments, or
#: the raw errno value, never stringifying, hashing, or emitting
#: dynamic content, and passing every record to the original handler
#: unchanged — and a
#: ``runpy._run_module_as_main`` wrap appending the
#: engine's entry, then the recorded category marker or the fixed none
#: category when the engine main ends with no classified record, then
#: exactly one terminal outcome marker, only when the requested module
#: name is exactly ``prefect.engine``; any other module name passes
#: straight through with no marker (any BaseException is re-raised
#: untouched — never stringified, inspected, hashed, or emitted, and no
#: path, argument, or environment value ever reaches the trace); a
#: stage-trace sibling writer gated on the dedicated replay stage-trace
#: flag that appends fixed engine lifecycle markers — run_flow
#: return, every selected signals-context creation, the metrics and
#: signals-exit variants, and a repeat-exit marker only after a
#: proxy receives another __exit__ call — to the
#: same fixed stage-trace file beneath the state root that the 06A
#: executor fixture writes, through the same closed
#: best-effort writer discipline; and a narrowly gated
#: ``builtins.__import__`` wrap that always calls the saved original
#: importer unchanged and, only while the engine-main window flag is
#: True — set immediately around the wrapped engine entrypoint
#: execution and cleared in a ``finally`` on every path without
#: inspecting any exception — compares the requested module name
#: against exactly the three fixed literals ``prefect.flow_engine``,
#: ``prefect._internal.metrics``, and ``contextlib``, a match
#: installing one transparent attribute wrap on that already-imported
#: module: ``flow_engine.run_flow`` with a wrapper appending
#: ``engine_run_flow_return`` only after the original returned
#: normally, ``metrics.RunMetrics`` with a factory returning a
#: context-manager proxy appending one of the two fixed metrics-exit
#: variant markers after the wrapped ``__exit__`` returned normally,
#: selected solely by whether the ``__exit__`` exception-type argument
#: is None — ``engine_run_metrics_exit_clean`` when it is,
#: ``engine_run_metrics_exit_body_exception`` when it is not — and
#: ``contextlib.contextmanager`` with a decorator passthrough that
#: always calls the saved original decorator unchanged first and
#: returns its result unchanged for every decorated function except
#: the one selected by exactly the two fixed function-metadata
#: literals — the decorated function's ``__name__`` and ``__module__``
#: read only through getattr and only ever compared against the
#: fixed strings ``handle_engine_signals`` and ``__main__``, never
#: emitted — a match returning a factory that wraps the created
#: context manager in the signals proxy, and restoring the
#: contextlib module attribute to the saved original immediately
#: at that selected application, with a best-effort fallback
#: restoration on the engine-main wrapper's exit path for the case
#: the selection never ran, so the passthrough occupies the module
#: attribute only from its installation until the selection or the
#: window's exit and every later decorated function resolves the
#: pristine stdlib decorator; the runpy-executed engine
#: main is the only code executed under the window whose decorated
#: functions carry ``__module__ == "__main__"``, so the canonical
#: ``prefect.engine`` module's identically named decorator application
#: (imported transitively during the window) passes through
#: unwrapped. The helper appends a fixed context-create marker for
#: each proxy. The proxy appends a repeat marker on a subsequent
#: __exit__ call, then one of the two fixed signals-exit variants at
#: the outer ``handle_engine_signals`` context
#: boundary's input — before delegating to the wrapped ``__exit__``,
#: so a pinned handler that catches the body exception and raises its
#: own SystemExit still leaves the fixed input marker — selected
#: solely by whether that boundary's exception-type argument is None
#: (``engine_signals_exit_clean`` when it is,
#: ``engine_signals_exit_body_exception`` when it is not); those
#: single None-ness tests are the only exception inspection anywhere
#: in the wraps, every wrapped input and result
#: passes through unchanged, the exception arguments are forwarded
#: without ever being read, and no exception is ever caught,
#: suppressed, or rewritten by the wraps or the hook, wrap
#: installation, the decorator's fixed-literal selection compare, and
#: marker writes are best-effort and swallowed, and
#: the probe never imports Prefect itself; each marker one
#: best-effort restrictive-mode O_APPEND write of one fixed line.
#: Because a PYTHONPATH prefix shadows the guard directory's
#: ``sitecustomize`` import for exactly the processes that load this
#: probe, its first fixed action after the minimal imports and the
#: state-root calculation executes the inherited descendant guard's own
#: module from its fixed sibling location with its real ``__file__`` —
#: keeping the guard's network enforcement and its start evidence
#: (asserted parent-side) active in every probe-loading process.
_V3_06A_REPLAY_PROCESS_PROBE_SOURCE = '''
# V3-06A replay process-bootstrap probe (test-owned).
import builtins
import errno
import logging
import os
import runpy
import sys

_PROBE_STATE_ROOT = os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))
)

# This probe loads as ``sitecustomize`` only because its directory is
# prefixed onto PYTHONPATH around the replay Runner.start windows; that
# prefix shadows the inherited descendant guard's sitecustomize import
# for exactly these processes, so execute the guard module from its
# fixed sibling location to keep its enforcement and evidence active
# with its own real __file__. This chain-load is the first executable
# stage after the minimal imports and state-root calculation, so it
# runs before writing any marker, patching
# ``runpy._run_module_as_main`` or ``logging.Logger.handle``, or doing
# any probe file I/O.
runpy.run_path(
    os.path.join(
        _PROBE_STATE_ROOT, "descendant-guard", "sitecustomize.py"
    ),
    run_name="sitecustomize",
)

_PROBE_TRACE_PATH = os.path.join(
    _PROBE_STATE_ROOT, "v3_06a_replay_process_trace.log"
)

def _probe_append(marker):
    # Fixed flag gate: the probe writes only while the dedicated
    # replay window flag carries exactly "1", so a process that loads
    # this module outside a flagged runner window records nothing; no
    # other environment value is ever inspected or emitted.
    if os.environ.get("V3_06A_REPLAY_PROCESS_TRACE") != "1":
        return
    # One best-effort O_APPEND write of one fixed marker line with a
    # restrictive create mode; any failure is silently dropped so the
    # probe can never fail the process it measures.
    try:
        descriptor = os.open(
            _PROBE_TRACE_PATH,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
    except OSError:
        return
    try:
        os.write(descriptor, (marker + "\\n").encode("ascii"))
    except OSError:
        pass
    try:
        os.close(descriptor)
    except OSError:
        pass

_probe_append("python_start")

# The stage-trace sibling of the process trace above: fixed engine
# boundary and context-lifecycle markers written by this probe —
# context creation, the metrics import-hook sighting and its five
# wrap outcomes, metrics factory entry/return and successful __enter__,
# run-flow return, metrics and signals exit variants, and repeat-exit
# if one proxy receives another __exit__ call — join
# the fixture-written stage trace beneath the same state root (the
# scenario PREFECT_HOME), gated on the same replay-only stage-trace
# flag the harness sets before Prefect is imported, with the
# identical best-effort one-line O_APPEND write discipline — never a
# dynamic value.
_PROBE_STAGE_TRACE_PATH = os.path.join(
    _PROBE_STATE_ROOT, "v3_06a_replay_stage_trace.log"
)

# The closed sixteen-label writer allowlist: only these fixed lifecycle
# markers can be appended by the probe-side stage writer.
_PROBE_STAGE_MARKER_LABELS = (
    "engine_signals_context_create",
    "engine_metrics_import_hook_seen",
    "engine_metrics_wrap_module_missing",
    "engine_metrics_wrap_factory_missing",
    "engine_metrics_wrap_install_failed",
    "engine_metrics_wrap_installed",
    "engine_metrics_wrap_already_armed",
    "engine_run_metrics_factory_enter",
    "engine_run_metrics_factory_return",
    "engine_run_metrics_enter_return",
    "engine_run_flow_return",
    "engine_run_metrics_exit_clean",
    "engine_run_metrics_exit_body_exception",
    "engine_signals_exit_clean",
    "engine_signals_exit_body_exception",
    "engine_signals_exit_repeat",
)

def _probe_stage_append(marker):
    # Fixed flag gate mirroring the fixture writer: this probe writes
    # stage markers only while the dedicated replay stage-trace flag
    # carries exactly "1", so a process that loads this module outside
    # a flagged replay run records nothing; no other environment
    # value is ever inspected or emitted.
    if os.environ.get("V3_06A_REPLAY_STAGE_TRACE") != "1":
        return
    if marker not in _PROBE_STAGE_MARKER_LABELS:
        return
    # One best-effort O_APPEND write of one fixed marker line with a
    # restrictive create mode; any failure is silently dropped so the
    # probe can never fail the process it measures.
    try:
        descriptor = os.open(
            _PROBE_STAGE_TRACE_PATH,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
    except OSError:
        return
    try:
        os.write(descriptor, (marker + "\\n").encode("ascii"))
    except OSError:
        pass
    try:
        os.close(descriptor)
    except OSError:
        pass

# The engine-error category state for this process: the single slot
# holds the fixed category label already appended, or None until the
# first qualifying prefect.engine record, so at most one category
# marker is ever recorded per process.
_PROBE_ENGINE_ERROR_CATEGORY = [None]

# The closed type-only allowlist for the generic OSError
# fall-through: after the fixed exception-family table matched the
# built-in OSError family (so the four dedicated subclass rows —
# FileNotFoundError, PermissionError, ConnectionError, TimeoutError
# — did not match the record's exception type), the exception value
# alone is compared through isinstance against exactly these
# built-in OSError subclasses, each selecting one fixed generic-OS
# label: BlockingIOError and InterruptedError select the
# resource label, NotADirectoryError selects the missing-path
# label, and ChildProcessError and ProcessLookupError select the
# process label. Every unlisted subclass, every bare OSError
# value, and every value that is not an allowlisted instance
# falls through to the closed errno-class table below rather than
# mapping directly to the fixed other label. The permission,
# network, and unavailable generic-OS labels stay in the closed
# label set but are never selected by this type-only allowlist:
# the matching PermissionError and ConnectionError families are
# classified earlier under their own fixed labels —
# engine_error_permission and engine_error_connection — by the
# dedicated exception-family rows that run before the generic
# OSError row, and no allowlisted subclass selects any of the
# three. No exception attribute is read here, and no label is ever
# constructed dynamically.
_PROBE_ENGINE_ERROR_OS_TYPE_CLASSES = (
    (BlockingIOError, "engine_error_os_resource"),
    (InterruptedError, "engine_error_os_resource"),
    (NotADirectoryError, "engine_error_os_missing_path"),
    (ChildProcessError, "engine_error_os_process"),
    (ProcessLookupError, "engine_error_os_process"),
)

# The closed errno-class table for the generic OSError fall-through:
# a value that matched no allowlisted built-in subclass and then
# passed the classifier's own OSError-instance gate is examined
# through exactly one attribute read — its errno attribute via
# getattr — and only when that value's type is exactly the built-in
# int is it compared against this closed table of errno constants,
# each row a fixed literal label from the closed generic-OS labels
# (an exact int keyed by no row selects the fixed unmapped-errno
# label, never a mapped label and never the fixed other label, so
# the table rows and the unmapped-integer fall-through together
# disclose only closed label membership and never the integer).
# Each optional platform constant is guarded through getattr, so a
# constant missing on the running platform simply contributes no
# row and its integer stays unmapped, selecting the fixed
# unmapped-errno label; a missing errno, a boolean, any custom
# non-int, and an unreadable attribute all select the fixed
# unavailable-errno label, and no label is ever constructed
# dynamically.
_PROBE_ENGINE_ERROR_OS_ERRNO_NAMES = (
    ("EACCES", "engine_error_os_permission"),
    ("EPERM", "engine_error_os_permission"),
    ("ENOENT", "engine_error_os_missing_path"),
    ("ENOTDIR", "engine_error_os_missing_path"),
    ("ECONNRESET", "engine_error_os_network"),
    ("ECONNABORTED", "engine_error_os_network"),
    ("ECONNREFUSED", "engine_error_os_network"),
    ("EHOSTUNREACH", "engine_error_os_network"),
    ("ENETUNREACH", "engine_error_os_network"),
    ("ETIMEDOUT", "engine_error_os_network"),
    ("EAGAIN", "engine_error_os_resource"),
    ("EWOULDBLOCK", "engine_error_os_resource"),
    ("EINTR", "engine_error_os_resource"),
    ("EMFILE", "engine_error_os_resource"),
    ("ENFILE", "engine_error_os_resource"),
    ("ENOMEM", "engine_error_os_resource"),
    ("ENOSPC", "engine_error_os_resource"),
    ("EIO", "engine_error_os_unavailable"),
    ("EBUSY", "engine_error_os_unavailable"),
    ("ENODEV", "engine_error_os_unavailable"),
)

# The fixed lookup form of the closed errno-class table, built once
# at probe load: keyed by the platform errno constants named above
# and compared by built-in int value alone. Nothing here is ever
# emitted, stringified, or hashed — the table is only matched.
_PROBE_ENGINE_ERROR_OS_ERRNO_LABELS = {}
for _probe_errno_name, _probe_errno_label in (
    _PROBE_ENGINE_ERROR_OS_ERRNO_NAMES
):
    _probe_errno_constant = getattr(errno, _probe_errno_name, None)
    if type(_probe_errno_constant) is int:
        _PROBE_ENGINE_ERROR_OS_ERRNO_LABELS[_probe_errno_constant] = (
            _probe_errno_label
        )

def _probe_classify_os_error(exc_info):
    # Fixed generic-OSError fall-through: the exception value is
    # first compared solely through isinstance against the closed
    # allowlist of built-in OSError subclasses above, and a value
    # that matches no allowlisted subclass is then — only after
    # the OSError-instance gate directly below, which proves the
    # authorized errno read can target an OSError and nothing
    # else — classified by exactly one attribute read, its errno
    # attribute, through getattr, accepted solely when that
    # value's type is exactly the built-in int and compared
    # solely against the closed errno-class table above. The errno
    # integer is matched but never emitted, stringified, hashed,
    # or logged; the exception name, message, and arguments and
    # every other exception attribute are never read at all; and
    # no label is constructed dynamically. A value that is not an
    # OSError instance maps to the fixed other label; a missing
    # errno, a boolean, any custom non-int, and an unreadable
    # attribute all map to the fixed unavailable-errno label; an
    # errno that is an exact built-in int but matches no closed
    # table row maps to the fixed unmapped-errno label, so only
    # closed label membership — never the integer itself — is ever
    # recorded.
    for allowed_class, label in _PROBE_ENGINE_ERROR_OS_TYPE_CLASSES:
        if isinstance(exc_info[1], allowed_class):
            return label
    if not isinstance(exc_info[1], OSError):
        # The handler gate validates the exc_info tuple shape
        # alone — three slots with a class in the type slot — so
        # the type-slot match that selected the OSError family
        # never proves the value slot holds an OSError too. The
        # single errno read below is authorized for OSError
        # instances only, so every other value returns the fixed
        # other label with no attribute read.
        return "engine_error_os_other"
    try:
        errno_value = getattr(exc_info[1], "errno", None)
    except BaseException:
        # A dynamic attribute must never fail the measured process
        # or keep the record from the original handler; an errno
        # that cannot be read classifies as the fixed
        # unavailable-errno label.
        return "engine_error_os_errno_unavailable"
    if type(errno_value) is not int:
        return "engine_error_os_errno_unavailable"
    return _PROBE_ENGINE_ERROR_OS_ERRNO_LABELS.get(
        errno_value, "engine_error_os_errno_unmapped"
    )

# The fixed exception-family table, consulted in order with
# issubclass against a record's exception type alone; the generic
# OSError row resolves its label through the closed type-only
# allowlist above and, when no allowlisted subclass matches, the
# closed errno-class table with its fixed unmapped-errno and
# unavailable-errno fall-throughs, and a type outside every family
# maps to the closed catch-all category.
_PROBE_ENGINE_ERROR_FAMILIES = (
    (ImportError, "engine_error_import"),
    ((ValueError, TypeError), "engine_error_input"),
    (FileNotFoundError, "engine_error_file_missing"),
    (PermissionError, "engine_error_permission"),
    (ConnectionError, "engine_error_connection"),
    (TimeoutError, "engine_error_timeout"),
    (OSError, _probe_classify_os_error),
    (RuntimeError, "engine_error_runtime"),
)

def _probe_note_engine_error(label):
    _PROBE_ENGINE_ERROR_CATEGORY[0] = label
    _probe_append(label)

def _probe_append_engine_error_none():
    # Fixed fallback: when the engine main reaches its outcome with no
    # classified prefect.engine exception record, exactly one fixed
    # none-category marker takes the category position.
    if _PROBE_ENGINE_ERROR_CATEGORY[0] is None:
        _probe_append("engine_error_none")

_PROBE_LOGGER_HANDLE = logging.Logger.handle

def _probe_logger_handle(self, record):
    # Fixed gate: classify only the first record of the exact
    # prefect.engine logger that carries a valid exc_info tuple, and
    # inspect only its exception type — plus, only after that type
    # matched the generic OSError family, the exception value
    # through the closed isinstance allowlist of built-in OSError
    # subclasses and, when no allowlisted subclass matches, the
    # exception value's errno attribute alone, read only after the
    # classifier's own isinstance gate proves the value an OSError
    # instance (this gate validates the exc_info tuple shape alone
    # and never cross-validates the type slot against the value
    # slot), under the exact built-in int gate against the closed
    # errno-class table.
    # record.name is checked before record.exc_info is read, so
    # records of every other logger keep their exc_info untouched.
    # record.msg, record.args, any traceback frame, and every other
    # exception value attribute are never read, stringified,
    # hashed, or emitted, and the errno integer itself is matched
    # but never emitted; every record still reaches the original
    # handler unchanged.
    if _PROBE_ENGINE_ERROR_CATEGORY[0] is None and record.name == "prefect.engine":
        exc_info = record.exc_info
        if (
            type(exc_info) is tuple
            and len(exc_info) == 3
            and isinstance(exc_info[0], type)
        ):
            for family, label in _PROBE_ENGINE_ERROR_FAMILIES:
                if issubclass(exc_info[0], family):
                    if callable(label):
                        label = label(exc_info)
                    _probe_note_engine_error(label)
                    break
            else:
                _probe_note_engine_error("engine_error_other")
    return _PROBE_LOGGER_HANDLE(self, record)

logging.Logger.handle = _probe_logger_handle

_PROBE_RUN_MODULE_AS_MAIN = runpy._run_module_as_main

# The engine-main window flag: True only while the wrapped engine
# entrypoint module executes below, so the import-boundary wraps
# installed after it arm for exactly that window and nothing else.
_PROBE_ENGINE_MAIN_ACTIVE = [False]

def _probe_run_module_as_main(mod_name, *args, **kwargs):
    # Fixed gate: only a request for exactly the engine entrypoint
    # module name is traced; any other module name passes straight
    # through with no marker.
    if mod_name != "prefect.engine":
        return _PROBE_RUN_MODULE_AS_MAIN(mod_name, *args, **kwargs)
    _probe_append("engine_main_enter")
    _PROBE_ENGINE_MAIN_ACTIVE[0] = True
    try:
        try:
            result = _PROBE_RUN_MODULE_AS_MAIN(mod_name, *args, **kwargs)
        except BaseException:
            _probe_append_engine_error_none()
            _probe_append("engine_main_exception")
            raise
        _probe_append_engine_error_none()
        _probe_append("engine_main_return")
        return result
    finally:
        # The window flag turns off on every path — normal return or
        # any BaseException — without inspecting the exception.
        _PROBE_ENGINE_MAIN_ACTIVE[0] = False
        # Fallback restoration for the contextlib decorator
        # passthrough below: when that wrap was installed inside this
        # window but the engine-main selection never ran, this same
        # exit path restores the module attribute — best-effort and
        # swallowed, and a no-op once restoration already ran at the
        # selected application or when no wrap was ever installed —
        # so the passthrough cannot remain patched past the window.
        try:
            _probe_restore_contextlib()
        except BaseException:
            pass

runpy._run_module_as_main = _probe_run_module_as_main

# The three fixed engine import-boundary module-name literals: the
# pinned 3.8.8 engine main (the ``prefect.engine`` module executed as
# ``__main__``) imports RunMetrics from prefect._internal.metrics and
# run_flow from prefect.flow_engine inside its entrypoint block, and
# binds its ``handle_engine_signals`` context manager through the
# ``from contextlib import contextmanager`` line that precedes the
# decorator inside that same executed module — the executed module's
# own function object, never an attribute of the imported
# ``prefect.engine`` module — so only these three requested names —
# compared only while the engine-main window flag above is True —
# ever select a wrap.
_PROBE_FLOW_ENGINE_MODULE_NAME = "prefect.flow_engine"
_PROBE_METRICS_MODULE_NAME = "prefect._internal.metrics"
_PROBE_CONTEXTLIB_MODULE_NAME = "contextlib"
_PROBE_WRAPPED_FLOW_ENGINE = [False]
_PROBE_WRAPPED_METRICS = [False]
_PROBE_WRAPPED_CONTEXTLIB = [False]

def _probe_stage_wrap_flow_engine():
    # Transparent return-boundary wrap: replaces the flow_engine
    # module's run_flow attribute with a wrapper that appends the
    # fixed engine_run_flow_return stage marker only after the
    # original run_flow returned normally. Every argument and the
    # return value pass through unchanged and no exception is ever
    # caught, inspected, suppressed, or rewritten; the wrap marker is
    # set before any resolution so a second selection can never stack
    # a second wrapper, and every failure of the wrap installation
    # itself is silently dropped so the probe can never fail the
    # measured process.
    if _PROBE_WRAPPED_FLOW_ENGINE[0]:
        return
    _PROBE_WRAPPED_FLOW_ENGINE[0] = True
    module = sys.modules.get(_PROBE_FLOW_ENGINE_MODULE_NAME)
    if module is None:
        return
    original = getattr(module, "run_flow", None)
    if original is None:
        return

    def _probe_run_flow(*args, **kwargs):
        result = original(*args, **kwargs)
        _probe_stage_append("engine_run_flow_return")
        return result

    try:
        setattr(module, "run_flow", _probe_run_flow)
    except BaseException:
        return

class _ProbeRunMetricsProxy:
    # Transparent context-manager proxy: __enter__ and __exit__ pass
    # every input and result through to the wrapped RunMetrics
    # instance unchanged, and the fixed metrics-enter-return marker is
    # appended only after the wrapped __enter__ returns normally; one of
    # the two fixed metrics-exit stage markers is appended only after the
    # wrapped __exit__ returned
    # normally — selected solely by whether the __exit__ exception-type
    # argument is None (engine_run_metrics_exit_clean when it is,
    # engine_run_metrics_exit_body_exception when it is not). That
    # single None-ness test is the only exception inspection: the
    # exception arguments are never read, only forwarded, and neither
    # marker — nor anything else — is appended when the wrapped
    # __exit__ itself raises.
    __slots__ = ("_probe_instance",)

    def __init__(self, instance):
        self._probe_instance = instance

    def __enter__(self):
        result = self._probe_instance.__enter__()
        _probe_stage_append("engine_run_metrics_enter_return")
        return result

    def __exit__(self, exc_type, exc_value, exc_traceback):
        result = self._probe_instance.__exit__(
            exc_type, exc_value, exc_traceback
        )
        if exc_type is None:
            _probe_stage_append("engine_run_metrics_exit_clean")
        else:
            _probe_stage_append("engine_run_metrics_exit_body_exception")
        return result

def _probe_stage_wrap_metrics():
    # Transparent context-boundary wrap: replaces the metrics module's
    # RunMetrics attribute with a factory returning the proxy above
    # around the original context manager; fixed factory-entry and
    # factory-return markers bracket successful construction, and the
    # proxy records successful __enter__ return; every construction
    # argument and context-manager input passes through unchanged;
    # the wrap marker is set before any resolution so a second
    # selection can never stack a second proxy, and every failure of
    # the wrap installation itself is silently dropped.
    if _PROBE_WRAPPED_METRICS[0]:
        _probe_stage_append("engine_metrics_wrap_already_armed")
        return
    _PROBE_WRAPPED_METRICS[0] = True
    module = sys.modules.get(_PROBE_METRICS_MODULE_NAME)
    if module is None:
        _probe_stage_append("engine_metrics_wrap_module_missing")
        return
    original = getattr(module, "RunMetrics", None)
    if original is None:
        _probe_stage_append("engine_metrics_wrap_factory_missing")
        return

    def _probe_run_metrics(*args, **kwargs):
        _probe_stage_append("engine_run_metrics_factory_enter")
        instance = original(*args, **kwargs)
        _probe_stage_append("engine_run_metrics_factory_return")
        return _ProbeRunMetricsProxy(instance)

    try:
        setattr(module, "RunMetrics", _probe_run_metrics)
    except BaseException:
        _probe_stage_append("engine_metrics_wrap_install_failed")
        return
    _probe_stage_append("engine_metrics_wrap_installed")

# The two fixed outer-boundary selection literals for the decorator
# passthrough below: the pinned 3.8.8 ``prefect.engine`` module
# defines exactly one context-manager function named
# ``handle_engine_signals`` under the ``@contextmanager`` decorator,
# and the engine main executes that module as ``__main__`` (runpy),
# so the decorated function the passthrough must select carries
# exactly this name and exactly the ``__main__`` module — while the
# canonical ``prefect.engine`` module imported transitively during
# the window defines the identically named function under its own
# ``prefect.engine`` module and passes through unwrapped. Both
# function-metadata reads happen only through getattr and only ever
# feed these fixed-literal comparisons; neither value is ever
# emitted.
_PROBE_SIGNALS_FUNCTION_NAME = "handle_engine_signals"
_PROBE_MAIN_MODULE_NAME = "__main__"

class _ProbeSignalsProxy:
    # Transparent context-manager proxy for the outer engine boundary:
    # __enter__ and __exit__ pass every input and result through to
    # the wrapped handle_engine_signals context manager unchanged,
    # and each exit appends one of the two fixed signals-exit markers
    # at the boundary input before delegating to the wrapped __exit__;
    # a repeated call first appends the fixed repeat marker. A pinned
    # handler that catches the body exception and raises its own
    # SystemExit still leaves the fixed input marker — selected solely
    # by whether the __exit__
    # exception-type argument is None (engine_signals_exit_clean
    # when it is, engine_signals_exit_body_exception when it is
    # not). That single None-ness test is the only exception
    # inspection: the exception arguments are never read, only
    # forwarded, and the wrapped result — or the wrapped __exit__'s
    # own raise — passes through exactly as the original produced it.
    __slots__ = ("_probe_instance", "_probe_exit_seen")

    def __init__(self, instance):
        self._probe_instance = instance
        self._probe_exit_seen = False

    def __enter__(self):
        return self._probe_instance.__enter__()

    def __exit__(self, exc_type, exc_value, exc_traceback):
        if self._probe_exit_seen:
            _probe_stage_append("engine_signals_exit_repeat")
        self._probe_exit_seen = True
        if exc_type is None:
            _probe_stage_append("engine_signals_exit_clean")
        else:
            _probe_stage_append("engine_signals_exit_body_exception")
        return self._probe_instance.__exit__(
            exc_type, exc_value, exc_traceback
        )

# The restoration gate for the decorator passthrough below: holds the
# saved restoration callable from the moment the passthrough is
# installed on the contextlib module attribute until restoration has
# run, so the restore path is a no-op before installation and after
# it has run — exactly once, either at the selected decorator
# application itself or at the engine-main wrapper's exit fallback
# above.
_PROBE_CONTEXTLIB_RESTORE = [None]

def _probe_restore_contextlib():
    # Best-effort restoration dispatch: reads the gate once and clears
    # it before calling, so a repeated or concurrent call can never
    # run the restoration twice; never raises, and never touches
    # anything but the gate and — inside the stored callable — the
    # one wrapped module attribute.
    restore = _PROBE_CONTEXTLIB_RESTORE[0]
    if restore is None:
        return
    _PROBE_CONTEXTLIB_RESTORE[0] = None
    restore()

def _probe_stage_wrap_contextlib():
    # Transparent decorator-boundary wrap: replaces the contextlib
    # module's contextmanager attribute with a passthrough that
    # always calls the saved original decorator unchanged first and
    # returns its result unchanged for every decorated function
    # except the single engine-main selection, for which it restores
    # the module attribute to the saved original immediately — before
    # returning a factory wrapping that one created context manager
    # in the signals proxy above — so the passthrough occupies the
    # module attribute only from its installation until the selected
    # application (or, when the selection never runs, the engine-main
    # wrapper's exit fallback above) removes it, and every later
    # decorated function in the measured process resolves the
    # pristine stdlib decorator rather than passing through this
    # selection hook. The wrap is installed at most once and only
    # while the engine-main window flag is True; the executed engine
    # module binds this wrap through its own ``from contextlib import
    # contextmanager`` line — which fires the import hook that
    # installs the wrap before the from-import reads the attribute —
    # so the executed module's decorator application cannot miss it;
    # the selection compare itself is best-effort and swallowed so a
    # decorated object whose metadata read raises still receives the
    # original decorator's result unchanged; and every failure of the
    # wrap installation itself is silently dropped so the probe can
    # never fail the measured process.
    if _PROBE_WRAPPED_CONTEXTLIB[0]:
        return
    _PROBE_WRAPPED_CONTEXTLIB[0] = True
    module = sys.modules.get(_PROBE_CONTEXTLIB_MODULE_NAME)
    if module is None:
        return
    original = getattr(module, "contextmanager", None)
    if original is None:
        return

    def _probe_restore():
        # Restore the saved original decorator — at most once,
        # because the dispatch gate above is cleared before this
        # stored callable ever runs — and only while the module
        # attribute still carries exactly this wrap's passthrough, so
        # a contextmanager replacement installed by any other code is
        # never clobbered; any failure is silently dropped so the
        # restoration can never fail the measured process.
        try:
            if (
                getattr(module, "contextmanager", None)
                is _probe_contextmanager
            ):
                setattr(module, "contextmanager", original)
        except BaseException:
            pass

    def _probe_contextmanager(func):
        decorator = original(func)
        try:
            if (
                getattr(func, "__name__", None)
                == _PROBE_SIGNALS_FUNCTION_NAME
                and getattr(func, "__module__", None)
                == _PROBE_MAIN_MODULE_NAME
            ):
                # The selected application is the passthrough's last:
                # restore the module attribute now, then hand back
                # the proxy factory for this one function.
                _probe_restore_contextlib()

                def _probe_signals_helper(*args, **kwargs):
                    _probe_stage_append("engine_signals_context_create")
                    return _ProbeSignalsProxy(decorator(*args, **kwargs))

                return _probe_signals_helper
        except BaseException:
            pass
        return decorator

    try:
        setattr(module, "contextmanager", _probe_contextmanager)
    except BaseException:
        return
    _PROBE_CONTEXTLIB_RESTORE[0] = _probe_restore

_PROBE_BUILTINS_IMPORT = builtins.__import__

def _probe_import(*args, **kwargs):
    # Narrowly gated import-boundary hook: the saved original importer
    # is always called first, unchanged, and its result — or its
    # exception — is exactly what the caller receives. Only while the
    # engine-main window flag is True is the requested module name
    # compared against the three fixed literals above, and a match only
    # installs the matching transparent attribute wrap on the already
    # imported module; any failure of that gated step is silently
    # dropped so the hook can never change import semantics. This
    # probe never imports Prefect itself.
    module = _PROBE_BUILTINS_IMPORT(*args, **kwargs)
    try:
        if _PROBE_ENGINE_MAIN_ACTIVE[0] and args:
            name = args[0]
            if name == _PROBE_FLOW_ENGINE_MODULE_NAME:
                _probe_stage_wrap_flow_engine()
            elif name == _PROBE_METRICS_MODULE_NAME:
                _probe_stage_append("engine_metrics_import_hook_seen")
                _probe_stage_wrap_metrics()
            elif name == _PROBE_CONTEXTLIB_MODULE_NAME:
                _probe_stage_wrap_contextlib()
    except BaseException:
        pass
    return module

builtins.__import__ = _probe_import
'''


def _v3_06a_validate_replay_process_markers(markers):
    # Bounded two-block sequence validation shared by the trace read and
    # the diagnostic field: the only accepted trace is up to two
    # child-process blocks, each block the fixed interpreter-start and
    # engine-entry prefix, exactly one engine-error category marker
    # (one of the seventeen closed exception-family categories or the
    # fixed none category), and at most one fixed terminal outcome
    # marker — a
    # fresh ``python_start`` opens the next block even when
    # the previous block ended early, and the two replay cycles bound
    # the probe-loading process count at two. Returns the marker list
    # unchanged, or ``None`` so each caller can collapse to its
    # sanitized fallback.
    if (
        type(markers) is not list
        or len(markers) > _V3_06A_REPLAY_PROCESS_MARKER_BOUND
    ):
        return None
    positions = _V3_06A_REPLAY_PROCESS_BLOCK_POSITIONS
    block_count = 0
    order_pos = 0
    for marker in markers:
        if type(marker) is not str:
            return None
        if order_pos >= len(positions):
            # The previous block already ended at its terminal outcome
            # marker; only a fresh leading marker may follow.
            if marker != positions[0][0]:
                return None
            block_count += 1
            order_pos = 0
        elif order_pos and marker == positions[0][0]:
            # A fresh leading marker opens the next block even when the
            # previous block ended early; a third block never fits the
            # two replay cycles.
            block_count += 1
            order_pos = 0
        if block_count > 2:
            return None
        if marker not in positions[order_pos]:
            return None
        order_pos += 1
        if block_count == 0:
            block_count = 1
    return markers


def _v3_06a_read_replay_process_markers(state_root):
    # Replay-only bootstrap-trace read from the fixed path beneath the
    # scenario state root (the child tree's PREFECT_HOME): one bounded
    # binary read, then the strict ASCII, termination, and block-order
    # validation above; a missing, unreadable, oversized, unterminated,
    # non-ASCII, or malformed trace collapses to an empty marker list —
    # file contents and malformed values never surface.
    try:
        with open(
            os.path.join(
                state_root,
                _V3_06A_REPLAY_PROCESS_TRACE_FILE_NAME,
            ),
            "rb",
        ) as trace_handle:
            trace_bytes = trace_handle.read(
                _V3_06A_REPLAY_PROCESS_MARKER_READ_LIMIT
            )
    except OSError:
        return []
    if len(trace_bytes) == _V3_06A_REPLAY_PROCESS_MARKER_READ_LIMIT:
        # Only an oversized trace can supply the sentinel byte.
        return []
    if not trace_bytes.endswith(b"\n"):
        # The probe terminates every marker line; anything else is an
        # empty or truncated trace.
        return []
    try:
        trace_lines = trace_bytes[:-1].decode("ascii").split("\n")
    except UnicodeDecodeError:
        return []
    markers = _v3_06a_validate_replay_process_markers(trace_lines)
    return [] if markers is None else markers


def _v3_06a_write_replay_process_probe(state_root: Path) -> None:
    """Write the replay-only process-bootstrap probe sitecustomize.

    Creates the probe directory beneath the scenario's temporary state
    root and writes the fixed probe source there, mirroring the frozen
    guard preparation: test-owned temp state only, one fixed module,
    and the parent-side literals its child-side mirrors rely on kept
    honest — the probe chain-loads the guard by its frozen directory
    and module names, the trace file name matches the reader above,
    and the executor child prefixes this exact directory name onto
    PYTHONPATH around each replay runner window.
    """

    probe_root = state_root / _V3_06A_REPLAY_PROCESS_PROBE_DIR_NAME
    probe_root.mkdir()
    (probe_root / "sitecustomize.py").write_text(
        _V3_06A_REPLAY_PROCESS_PROBE_SOURCE,
        encoding="utf-8",
    )
    # The chained guard location and both trace file names are inlined
    # fixed literals inside the probe source; keep them honest against
    # the frozen 05F guard names and the parent-side readers.
    assert _V3_05F_GUARD_DIR_NAME in _V3_06A_REPLAY_PROCESS_PROBE_SOURCE
    assert (
        _V3_05F_GUARD_MODULE_FILE_NAME
        in _V3_06A_REPLAY_PROCESS_PROBE_SOURCE
    )
    assert (
        _V3_06A_REPLAY_PROCESS_TRACE_FILE_NAME
        in _V3_06A_REPLAY_PROCESS_PROBE_SOURCE
    )
    assert (
        "v3_06a_replay_stage_trace.log"
        in _V3_06A_REPLAY_PROCESS_PROBE_SOURCE
    )


def _v3_06a_attach_replay_process_markers(payload, state_root):
    # Attach the validated bootstrap marker list only to an
    # already-present collapsed post-run diagnostic; a child result
    # without one is left untouched for the sanitized assertions that
    # follow.
    if not isinstance(payload, dict):
        return
    diagnostic = payload.get("post_run_diagnostic")
    if not isinstance(diagnostic, dict):
        return
    diagnostic["replay_process_markers"] = (
        _v3_06a_read_replay_process_markers(state_root)
    )


def _v3_06a_post_run_diagnostic_status(payload):
    # Strict validation of the collapsed post-run diagnostic against the
    # closed sets above; returns ``None`` on any invalid or missing
    # field so the caller keeps the sanitized base status.
    if not isinstance(payload, dict):
        return None
    diagnostic = payload.get("post_run_diagnostic")
    if not isinstance(diagnostic, dict):
        return None
    required_keys = {
        "counts",
        "flow_run_states",
        "task_run_states",
        "flow_crash_category",
        "flow_crash_exit_codes",
        "flow_crash_exception_class_hashes",
    }
    if not required_keys <= set(diagnostic):
        return None
    if set(diagnostic) - required_keys - {
        "replay_stage_markers",
        "replay_stage_trace_status",
        "replay_stage_trace_valid_prefix",
        "replay_stage_trace_invalid_reason",
        "replay_process_markers",
    }:
        # The two replay marker lists and the fixed stage-trace
        # status/prefix/reason triple are the only optional fields;
        # any other extra key keeps the sanitized base status.
        return None
    counts = diagnostic["counts"]
    if not isinstance(counts, dict):
        return None
    if set(counts) != set(_V3_06A_DIAGNOSTIC_COUNT_KEYS):
        return None
    for key in _V3_06A_DIAGNOSTIC_COUNT_KEYS:
        count = counts[key]
        if type(count) is not int or not 0 <= count <= 3:
            return None
    state_parts = []
    for field in ("flow_run_states", "task_run_states"):
        states = diagnostic[field]
        if type(states) is not list or len(states) > 3:
            return None
        for state in states:
            if type(state) is not str or state not in _V3_06A_DIAGNOSTIC_STATE_LABELS:
                return None
        state_parts.append(f"{field}=[{','.join(states)}]")
    crash_category = diagnostic["flow_crash_category"]
    if (
        type(crash_category) is not str
        or crash_category not in _V3_06A_DIAGNOSTIC_FLOW_CRASH_CATEGORIES
    ):
        return None
    crash_exit_codes = diagnostic["flow_crash_exit_codes"]
    if type(crash_exit_codes) is not list or len(crash_exit_codes) > 3:
        return None
    for code in crash_exit_codes:
        if type(code) is not int or not -128 <= code <= 255:
            return None
    crash_class_hashes = diagnostic["flow_crash_exception_class_hashes"]
    if type(crash_class_hashes) is not list or len(crash_class_hashes) > 3:
        return None
    for class_hash in crash_class_hashes:
        if type(class_hash) is not str or len(class_hash) != 64:
            return None
        if any(character not in "0123456789abcdef" for character in class_hash):
            return None
    if crash_category == "exception_unlisted" and not crash_class_hashes:
        # Semantic pairing: a uniform unlisted selection always
        # carries at least one class fingerprint.
        return None
    if (
        crash_category not in ("exception_unlisted", "mixed")
        and crash_class_hashes
    ):
        # Only the unlisted category and mixed selections may carry
        # unlisted-class fingerprints; every other category's list
        # must be empty.
        return None
    if "replay_stage_markers" in diagnostic:
        if (
            _v3_06a_validate_replay_stage_markers(
                diagnostic["replay_stage_markers"]
            )
            is None
        ):
            # Externally supplied markers face the same bounded
            # two-block sequence validation as the trace read above.
            return None
    if "replay_stage_trace_valid_prefix" in diagnostic:
        if (
            _v3_06a_validate_replay_stage_markers(
                diagnostic["replay_stage_trace_valid_prefix"]
            )
            is None
        ):
            # The supplementary prefix faces the same bounded
            # fixed label/order validation as the full list: it can
            # only be an accepted-shaped leading run, never new
            # marker text.
            return None
    if "replay_stage_trace_invalid_reason" in diagnostic:
        invalid_reason = diagnostic["replay_stage_trace_invalid_reason"]
        if (
            type(invalid_reason) is not str
            or invalid_reason
            not in _V3_06A_REPLAY_STAGE_TRACE_INVALID_REASONS
        ):
            # Externally supplied reasons face the same closed
            # literal set as the first-rejected-line classification
            # above.
            return None
    if (
        "replay_stage_trace_valid_prefix" in diagnostic
        or "replay_stage_trace_invalid_reason" in diagnostic
    ) and "replay_stage_trace_status" not in diagnostic:
        # Fail-closed pairing: the renderer prints the supplementary
        # prefix and fixed reason only under a classified status, so
        # either one arriving without the status key collapses to
        # the base status instead of being silently dropped.
        return None
    if "replay_stage_trace_status" in diagnostic:
        stage_trace_status = diagnostic["replay_stage_trace_status"]
        if (
            type(stage_trace_status) is not str
            or stage_trace_status not in _V3_06A_REPLAY_STAGE_TRACE_STATUSES
        ):
            # Externally supplied statuses face the same closed
            # literal set as the trace classification above.
            return None
        if stage_trace_status == "invalid_sequence":
            if "replay_stage_trace_valid_prefix" not in diagnostic:
                # Semantic pairing: only a rejected sequence carries
                # the supplementary prefix, and it always does.
                return None
            if "replay_stage_trace_invalid_reason" not in diagnostic:
                # Semantic pairing: only a rejected sequence carries
                # the fixed reason, and it always does.
                return None
        elif "replay_stage_trace_valid_prefix" in diagnostic:
            # Every other status exposes no prefix at all.
            return None
        elif "replay_stage_trace_invalid_reason" in diagnostic:
            # Every other status exposes no reason at all.
            return None
    if "replay_process_markers" in diagnostic:
        if (
            _v3_06a_validate_replay_process_markers(
                diagnostic["replay_process_markers"]
            )
            is None
        ):
            # Externally supplied bootstrap markers face the same
            # bounded two-block sequence validation as the trace read
            # above.
            return None
    crash_parts = (
        f"flow_crash_category={crash_category} "
        f"flow_crash_exit_codes=[{','.join(str(code) for code in crash_exit_codes)}] "
        "flow_crash_exception_class_hashes="
        f"[{','.join(crash_class_hashes)}]"
    )
    count_parts = " ".join(
        f"{key}={counts[key]}" for key in _V3_06A_DIAGNOSTIC_COUNT_KEYS
    )
    marker_parts = ""
    if "replay_stage_markers" in diagnostic:
        marker_parts = (
            " replay_stage_markers="
            f"[{','.join(diagnostic['replay_stage_markers'])}]"
        )
    stage_trace_parts = ""
    if "replay_stage_trace_status" in diagnostic:
        stage_trace_parts = (
            " replay_stage_trace_status="
            f"{diagnostic['replay_stage_trace_status']}"
        )
        if "replay_stage_trace_valid_prefix" in diagnostic:
            stage_trace_parts += (
                " replay_stage_trace_valid_prefix="
                f"[{','.join(diagnostic['replay_stage_trace_valid_prefix'])}]"
            )
        if "replay_stage_trace_invalid_reason" in diagnostic:
            stage_trace_parts += (
                " replay_stage_trace_invalid_reason="
                f"{diagnostic['replay_stage_trace_invalid_reason']}"
            )
    process_marker_parts = ""
    if "replay_process_markers" in diagnostic:
        process_marker_parts = (
            " replay_process_markers="
            f"[{','.join(diagnostic['replay_process_markers'])}]"
        )
    return (
        f"post_run_diagnostic counts {count_parts} "
        + " ".join(state_parts)
        + " "
        + crash_parts
        + marker_parts
        + stage_trace_parts
        + process_marker_parts
    )


def _v3_06a_child_status(role, returncode, payload):
    # The 06A executor-return-code status: the shared 05F sanitized base
    # rendered against the mirrored 06A stage allowlist, plus the
    # collapsed post-run diagnostic appended only after the strict
    # validation above — fixed labels, bounded decimal integers,
    # closed-set state literals, and bounded strict-lowercase 64-hex
    # exception-class fingerprints only, never child-controlled text;
    # replay runs may additionally carry the bounded fixed-label replay
    # stage-marker list attached by the scenario before this status.
    status = _v3_05f_child_status(
        role,
        returncode,
        payload,
        allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS,
    )
    diagnostic_status = _v3_06a_post_run_diagnostic_status(payload)
    if diagnostic_status is None:
        return status
    return f"{status} {diagnostic_status}"


#: The frozen synthetic V3 fixture values (plain literals, shared by the
#: parent-side expectations and inlined verbatim in both child
#: programs): one occurrence-scoped ``daily_review.sidecar`` parent job
#: created SCHEDULED at attempt zero, registered, then CLAIM+START-ed
#: to RUNNING attempt one under the synthetic lease owner/token, with
#: the synthetic intent evidence and a fixed UTC occurrence time inside
#: the scheduled/lease/deadline window. The synthetic claim token is
#: request data only: it never reaches any repr, payload, or
#: diagnostic surface (asserted on every scenario surface below).
_V3_06A_JOB_ID = "job-v3-06a-1"
_V3_06A_OCCURRENCE_ID = "occ-v3-06a-1"
_V3_06A_IDEMPOTENCY_KEY = "idem-v3-06a-1"
_V3_06A_INPUT_REF = "runs/run-v3-06a-1/inputs.json"
_V3_06A_INPUT_HASH = "a" * 64
_V3_06A_EVIDENCE_REF = "evidence://v3-06a/service-intent"
_V3_06A_EVIDENCE_SHA256 = "d" * 64
_V3_06A_LEASE_OWNER = "worker-v3-06a"
_V3_06A_CLAIM_TOKEN = "token-v3-06a"
_V3_06A_CREATED_AT = datetime(2026, 11, 2, 11, 55, tzinfo=UTC)
_V3_06A_SCHEDULED_AT = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
_V3_06A_CLAIMED_AT = datetime(2026, 11, 2, 12, 5, tzinfo=UTC)
_V3_06A_OCCURRED_AT = datetime(2026, 11, 2, 12, 10, tzinfo=UTC)
_V3_06A_LEASE_UNTIL = datetime(2026, 11, 2, 13, 0, tzinfo=UTC)
_V3_06A_DEADLINE_AT = datetime(2026, 11, 2, 16, 0, tzinfo=UTC)

#: The frozen continuation-projection values of the two durable shapes
#: this boundary observes (V3 typed projection values only).
_V3_06A_PROJECTION_AFTER_INTENT = {
    "action": "reconcile_or_prove_current_phase_effect",
    "phase": "prepare",
    "progress": "prepare_intent_committed",
    "prerequisite": "none",
    "checkpoint_count": 1,
}
_V3_06A_PROJECTION_BEFORE_INTENT = {
    "action": "append_exact_next_phase_intent",
    "phase": "prepare",
    "progress": "no_checkpoints",
    "prerequisite": "none",
    "checkpoint_count": 0,
}


def _v3_06a_allowed_repo_open(path: str) -> bool:
    """The V3-06A repository-open allowlist for its owned children.

    The 06A boundary intentionally OPENS isolated V3 source inside the
    repository through the Codex-approved exact-module loading (ADR
    section "Codex source-loading review"), so the 05F
    ``repo_opens == []`` rule is replaced here — never weakened — by
    this exact allowlist over the real transitive closure:

    - the real pure ``trader.jobs`` package (its own initializer runs
      for real — it contains only pure contract re-exports);
    - the whole ``trader.persistence`` subtree EXCEPT its package
      initializer: the real ``CandidateStore`` is imported from the
      exact module ``trader.persistence.store``, and the store's
      transitive modules (schema/errors/serialization/job_events/
      repositories/sidecar codecs) all live in that subtree;
    - the whole ``trader.agents`` subtree, transitively required
      because ``trader.persistence.agent_acceptance`` imports
      ``trader.agents.gateway`` (whose real package initializer is a
      pure contract/gateway facade with no IO and no V2 import);
    - the whole ``trader.domain`` subtree, transitively required
      because ``trader.persistence.repository``/``legacy_import``
      import the pure candidate-domain contracts
      (``trader.domain.candidate``/``candidate_events``/
      ``transitions``);
    - ``trader/application/sidecar_intent_issuance.py`` EXACTLY (the
      direct application service module) plus — additively since
      V3-06C — the exact three manifest-seed modules
      ``sidecar_prepare_fact_producer.py`` /
      ``sidecar_prepare_assembler.py`` /
      ``sidecar_prepare_persistence.py`` (the executor's pre-schedule
      seed runs that genuine chain in its own audited process) and the
      c3b proof module ``sidecar_prepare_effect_proof.py`` (the
      rejection row's executor-side classification observation
      unpickles the fixed typed rejection, importing its class module;
      the fresh V3 reader never opens it), plus the import machinery's
      own directory handles for that package and stale bytecode beside
      those modules;
    - ``trader/dbpaths.py`` (imported by ``trader.persistence.store``)
      plus stale bytecode beside it;
    - the one 06A test-only entrypoint fixture module.

    Every package initializer that the namespace stubs bypass —
    ``trader/__init__.py`` (which parses the repository dotenv
    credential file), ``trader/application/__init__.py``, and
    ``trader/persistence/__init__.py`` (both broad facades) — every
    other application module, every file directly under ``trader/``
    (every V2 module, including V2 ``Storage``), the repository
    ``data/`` tree, ``.env.local``, and every other repository file
    stay refused.
    """

    normalized = os.path.normcase(os.fsdecode(path))
    repo = os.path.normcase(os.fspath(PROJECT_ROOT))
    if not normalized.startswith(repo + os.sep):
        return False
    relative = normalized[len(repo) + 1 :]
    if relative == "data" or relative.startswith("data" + os.sep):
        return False
    if os.path.basename(relative) == ".env.local":
        return False
    # The three package initializers the namespace stubs bypass: any
    # open of one proves a stub failed, so each is refused outright.
    for forbidden_initializer in (
        os.path.join("trader", "__init__.py"),
        os.path.join("trader", "application", "__init__.py"),
        os.path.join("trader", "persistence", "__init__.py"),
    ):
        if relative == forbidden_initializer:
            return False
    # The repository package root itself: only the import machinery's
    # own directory handles, the one V3 store path dependency
    # ``trader/dbpaths.py``, and stale bytecode beside it.
    if relative == "trader" or relative == os.path.join(
        "trader", "__pycache__"
    ):
        return True
    if relative == os.path.join("trader", "dbpaths.py"):
        return True
    if (
        relative.startswith(os.path.join("trader", "__pycache__") + os.sep)
        and relative.endswith(".pyc")
        and relative.split(os.sep)[-1].startswith("dbpaths.")
    ):
        return True

    def _subtree_allows(allowed_root: str) -> bool | None:
        # A full real-source subtree (``.py`` including its package
        # initializer when that initializer is genuinely part of the
        # approved closure, stale ``__pycache__`` bytecode beside it,
        # and the import machinery's own directory handles).
        if relative != allowed_root and not relative.startswith(
            allowed_root + os.sep
        ):
            return None
        if relative.endswith(".py"):
            return True
        if relative.endswith(".pyc") and (
            "__pycache__" + os.sep in relative
        ):
            return True
        return relative == allowed_root or relative.endswith("__pycache__")

    for allowed_root in (
        os.path.join("trader", "jobs"),
        os.path.join("trader", "persistence"),
        os.path.join("trader", "agents"),
        os.path.join("trader", "domain"),
    ):
        decision = _subtree_allows(allowed_root)
        if decision is not None:
            return decision
    # The application package is narrowed to exactly the five direct
    # service modules — intent issuance, the three additive 06C
    # manifest-seed modules, and the c3b proof module (never its
    # initializer, never any other facade module): the real verifier
    # runs only inside the flow-run process, but the rejection row's
    # executor-side classification observation unpickles the fixed
    # typed rejection, which imports its class module into the audited
    # executor process — plus the package's own directory handles and
    # stale bytecode beside those modules. The fresh V3 reader still
    # never opens the proof module.
    application_root = os.path.join("trader", "application")
    if relative == application_root or relative == os.path.join(
        application_root, "__pycache__"
    ):
        return True
    for allowed_application_module in (
        "sidecar_intent_issuance",
        "sidecar_prepare_fact_producer",
        "sidecar_prepare_assembler",
        "sidecar_prepare_persistence",
        "sidecar_prepare_effect_proof",
    ):
        if relative == os.path.join(
            application_root, allowed_application_module + ".py"
        ):
            return True
        if (
            relative.startswith(
                os.path.join(application_root, "__pycache__") + os.sep
            )
            and relative.endswith(".pyc")
            and relative.split(os.sep)[-1].startswith(
                allowed_application_module + "."
            )
        ):
            return True
    return relative == os.path.join(
        "tests", "fixtures", "v3_06a_typed_sidecar_port_fixture.py"
    )


def _v3_06a_assert_allowed_repo_opens(repo_opens: list) -> None:
    """Fail on the first repository open outside the 06A allowlist."""

    extra = sorted(
        path for path in repo_opens if not _v3_06a_allowed_repo_open(path)
    )
    assert extra == [], (
        "V3-06A child repository opens outside the isolated V3 "
        "application allowlist (never trader/__init__.py, never .env."
        "local, never data/): " + json.dumps(extra)
    )


def test_v3_06a_repo_open_allowlist_is_exact() -> None:
    # Pure characterization of the 06A repository-open allowlist (runs
    # everywhere, no file is ever opened): exactly the Codex-approved
    # real source set is allowed — the pure ``trader.jobs`` package,
    # the ``trader.persistence`` subtree minus its initializer (the
    # real ``CandidateStore`` comes from the exact
    # ``trader.persistence.store`` module and its transitive modules
    # all live in that subtree), the ``trader.agents`` subtree
    # (transitively required by
    # ``trader.persistence.agent_acceptance`` -> ``trader.agents.
    # gateway``), the ``trader.domain`` subtree (transitively required
    # by ``trader.persistence.repository``/``legacy_import`` -> the
    # pure candidate-domain contracts), the exact direct application
    # modules — ``sidecar_intent_issuance.py`` plus the three additive
    # 06C seed modules (the executor's pre-schedule manifest seed runs
    # the real producer/assembler/persistence-service chain) and the
    # c3b proof module (the rejection row's executor-side
    # classification observation unpickles the fixed typed rejection,
    # importing its class module into the audited executor process;
    # the fresh V3 reader never opens it) —
    # ``trader/dbpaths.py``, and the
    # one 06A fixture entrypoint — while all three stub-bypassed
    # package initializers, the dotenv credential file, the live
    # ``data/`` tree, every V2 module under ``trader/`` (including V2
    # ``Storage``), every other application facade module, and
    # every other repository file are refused.
    def _repo(relative: str) -> str:
        return os.fspath(PROJECT_ROOT / Path(relative))

    allowed = (
        os.path.join("trader", "jobs", "__init__.py"),
        os.path.join("trader", "jobs", "job.py"),
        os.path.join("trader", "jobs", "daily_review_sidecar.py"),
        os.path.join("trader", "persistence", "store.py"),
        os.path.join("trader", "persistence", "sidecar_repository.py"),
        os.path.join("trader", "persistence", "agent_acceptance.py"),
        os.path.join(
            "trader", "persistence", "__pycache__", "store.cpython-312.pyc"
        ),
        os.path.join("trader", "agents", "__init__.py"),
        os.path.join("trader", "agents", "gateway.py"),
        os.path.join("trader", "domain", "__init__.py"),
        os.path.join("trader", "domain", "candidate.py"),
        os.path.join(
            "trader", "application", "sidecar_intent_issuance.py"
        ),
        # The three additive V3-06C seed modules: the executor's
        # pre-schedule manifest seed runs the same real producer /
        # assembler / persistence-service chain in its own process.
        os.path.join(
            "trader", "application", "sidecar_prepare_fact_producer.py"
        ),
        os.path.join(
            "trader", "application", "sidecar_prepare_assembler.py"
        ),
        os.path.join(
            "trader", "application", "sidecar_prepare_persistence.py"
        ),
        # The c3b proof module: the rejection row's executor-side
        # classification observation unpickles the fixed typed
        # rejection, importing its class module into the audited
        # executor process (its own frozen import closure stays inside
        # the jobs/producer/assembler set already allowed above).
        os.path.join(
            "trader", "application", "sidecar_prepare_effect_proof.py"
        ),
        os.path.join(
            "trader",
            "application",
            "__pycache__",
            "sidecar_prepare_persistence.cpython-312.pyc",
        ),
        os.path.join(
            "trader",
            "application",
            "__pycache__",
            "sidecar_prepare_effect_proof.cpython-312.pyc",
        ),
        os.path.join("trader", "dbpaths.py"),
        os.path.join(
            "trader", "__pycache__", "dbpaths.cpython-312.pyc"
        ),
        os.path.join(
            "tests", "fixtures", "v3_06a_typed_sidecar_port_fixture.py"
        ),
        # The import machinery's own directory handles.
        "trader",
        os.path.join("trader", "persistence"),
        os.path.join("trader", "persistence", "__pycache__"),
        os.path.join("trader", "application", "__pycache__"),
    )
    for relative in allowed:
        assert _v3_06a_allowed_repo_open(_repo(relative)), relative

    refused = (
        ".env.local",
        os.path.join("data", "trader.db"),
        # The three package initializers the namespace stubs bypass.
        os.path.join("trader", "__init__.py"),
        os.path.join("trader", "application", "__init__.py"),
        os.path.join("trader", "persistence", "__init__.py"),
        # Every other application facade module stays refused.
        os.path.join("trader", "application", "product_control_read.py"),
        os.path.join("trader", "application", "sidecar_spawn_intent.py"),
        os.path.join("trader", "application", "sidecar_spawn_completion.py"),
        os.path.join(
            "trader",
            "application",
            "__pycache__",
            "product_control_read.cpython-312.pyc",
        ),
        # V2 modules under trader/ (including V2 Storage) and the rest
        # of the repository.
        os.path.join("trader", "storage.py"),
        os.path.join("trader", "operations.py"),
        os.path.join("trader", "football", "warehouse.py"),
        os.path.join("trader", "promotion_executor.py"),
        os.path.join("trader", "__pycache__", "storage.cpython-312.pyc"),
        "config.toml",
        os.path.join(
            "tests", "fixtures", "v3_05f_daily_review_sidecar_fixture.py"
        ),
    )
    for relative in refused:
        assert not _v3_06a_allowed_repo_open(_repo(relative)), relative
    # Paths outside the repository are never this allowlist's concern.
    assert not _v3_06a_allowed_repo_open(
        os.fspath(Path(tempfile.gettempdir()) / "outside-the-checkout.db")
    )


def test_v3_06a_fixture_module_boundary_is_frozen() -> None:
    # Static, runs everywhere (never imports the fixture module): the
    # one importable 06A deployment entrypoint may import only the
    # standard library and Prefect at module level, and inside
    # functions only the exact three real module paths of the approved
    # loading design (ADR section "Codex source-loading review") — the
    # pure ``trader.jobs`` package, the exact application service
    # module, and the exact V3 store module — never any of the three
    # forbidden package initializers or their facades (no
    # ``from trader import``, ``from trader.application import``, or
    # ``from trader.persistence import``), never the dotenv credential
    # file, never V2 ``Storage``, and never a live ``data/`` path.
    source = (
        PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    ).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=_V3_06A_FIXTURE_RELATIVE_PATH)
    allowed_module_level = {
        "",
        "__future__",
        "json",
        "os",
        "sys",
        "types",
        "datetime",
        "pathlib",
        "prefect",
    }
    for node in tree.body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert name.split(".")[0] in allowed_module_level, name
    exact_trader_imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not (
                    alias.name == "trader"
                    or alias.name.startswith("trader.")
                ), alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "trader" or module.startswith("trader."):
                exact_trader_imports.add(module)
    assert exact_trader_imports == {
        "trader.jobs",
        "trader.application.sidecar_intent_issuance",
        "trader.persistence.store",
        "trader.application.sidecar_prepare_fact_producer",
        "trader.application.sidecar_prepare_assembler",
        "trader.application.sidecar_prepare_persistence",
        "trader.application.sidecar_prepare_effect_proof",
        # The one additive V3-06D module joins the same closed set.
        "trader.application.sidecar_prepare_completion",
        # The one additive V3-06E module joins the same closed set too.
        "trader.application.sidecar_spawn_intent",
    }, sorted(exact_trader_imports)
    # The three exact namespace-package stubs: the frozen package spec
    # tuple names exactly the three forbidden initializers, the stubs
    # are registered under ``sys.modules`` with the pinned ``__path__``
    # and the sentinel marker, and a non-stub module already registered
    # under any of the three names raises the fixed fail-closed
    # blocker class instead of silently proceeding.
    stub_specs_assignment = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name)
            and target.id == "NAMESPACE_STUB_PACKAGES"
            for target in node.targets
        ):
            stub_specs_assignment = node.value
    assert isinstance(stub_specs_assignment, ast.Tuple)
    stubbed_names = []
    for element in stub_specs_assignment.elts:
        assert isinstance(element, ast.Tuple) and len(element.elts) == 2
        (name_element, relative_element) = element.elts
        assert isinstance(name_element, ast.Constant)
        stubbed_names.append(name_element.value)
        assert isinstance(relative_element, ast.Tuple)
    assert stubbed_names == [
        "trader",
        "trader.application",
        "trader.persistence",
    ], stubbed_names
    assert "sys.modules[module_name] = stub" in source
    assert "__v3_06a_namespace_stub__" in source
    stub_installer_raises = False
    stub_installer = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_install_v3_06a_namespace_stubs"
    )
    for node in ast.walk(stub_installer):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
            stub_installer_raises = (
                node.exc.id == "V3_06AForbiddenParentPackagePresent"
            )
    assert stub_installer_raises
    for banned in (
        ".env.local",
        "AUTO_POLYMARKET_DB_PATH",
        "from trader import",
        "from trader.application import",
        "from trader.persistence import",
        "trader.operations",
        "trader.storage",
        "trader.execution",
    ):
        assert banned not in source, banned
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    invoke = functions["_invoke_application_service_once"]
    stub_calls = [
        node.lineno
        for node in ast.walk(invoke)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_install_v3_06a_namespace_stubs"
    ]
    checkout_proof_calls = [
        node.lineno
        for node in ast.walk(invoke)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_require_store_path_outside_checkout"
    ]
    trader_import_lines = [
        node.lineno
        for node in ast.walk(invoke)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("trader")
    ]
    assert stub_calls and checkout_proof_calls and trader_import_lines
    # Pinned order inside the one service-invocation function: the
    # three stubs are installed and the requested store path is proven
    # outside the repository checkout BEFORE the first trader import.
    assert max(stub_calls) < min(trader_import_lines)
    assert max(checkout_proof_calls) < min(trader_import_lines)
    # The exact real store import form, and the one store open fed only
    # by the request's proven path.
    assert "from trader.persistence.store import CandidateStore" in source
    assert 'CandidateStore.open(request["v3_store_path"])' in source
    port_issue = functions["issue_next_prepare_intent"]
    guard_lines = [
        node.lineno
        for node in ast.walk(port_issue)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_require_prefect_runtime_available"
    ]
    service_lines = [
        node.lineno
        for node in ast.walk(port_issue)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_invoke_application_service_once"
    ]
    assert guard_lines and service_lines
    assert max(guard_lines) < min(service_lines)
    # The runtime-probe fail-closed branch (Codex review finding): the
    # one ``get_run_context()`` call must sit inside a ``try`` whose
    # handler raises exactly ``V3_06APrefectRuntimeUnavailable`` with
    # suppressed chaining (``from None``), so the pinned runtime's own
    # missing-context exception/message is converted to the fixed
    # blocker instead of propagating, while the genuine
    # ``TaskRunContext`` type check is retained.
    runtime_guard = functions["_require_prefect_runtime_available"]
    probe_wrapped_fail_closed = False
    for try_node in (
        node for node in ast.walk(runtime_guard) if isinstance(node, ast.Try)
    ):
        probe_called_inside = any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "get_run_context"
            for call in ast.walk(try_node)
        )
        handler_raises_blocker_from_none = any(
            isinstance(raise_node, ast.Raise)
            and isinstance(raise_node.exc, ast.Name)
            and raise_node.exc.id == "V3_06APrefectRuntimeUnavailable"
            and isinstance(raise_node.cause, ast.Constant)
            and raise_node.cause.value is None
            for handler in try_node.handlers
            for raise_node in ast.walk(handler)
        )
        if probe_called_inside and handler_raises_blocker_from_none:
            probe_wrapped_fail_closed = True
    assert probe_wrapped_fail_closed, (
        "the V3-06A runtime probe must convert its own missing-context "
        "error into the fixed fail-closed blocker with no propagated "
        "Prefect exception or message"
    )
    task_context_check_present = any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id == "isinstance"
        and len(call.args) == 2
        and isinstance(call.args[1], ast.Name)
        and call.args[1].id == "TaskRunContext"
        for call in ast.walk(runtime_guard)
    )
    assert task_context_check_present
    service_constructions = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarNextIntentIssuanceService"
    ]
    issuance_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "issue_next_intent"
    ]
    assert service_constructions and issuance_calls
    for line in (*service_constructions, *issuance_calls):
        assert invoke.lineno <= line < invoke.end_lineno, line
    assert "V3_06A_TYPED_PORT_REQUEST" in source
    for key in (
        "port_mode",
        "prefect_runtime",
        "v3_store_path",
        "occurrence_id",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
        "evidence_ref",
        "evidence_sha256",
    ):
        assert key in source, key


def test_v3_06b_fixture_boundary_is_frozen() -> None:
    # Static, runs everywhere (never imports the fixture module): the
    # additive 06B persist-prepare boundary inside the one 06A fixture
    # module stays frozen — the exact three new real module paths (the
    # PREPARE fact producer, the assembler, and the persistence
    # service) join the existing approved trader-import allowlist and
    # nothing else, the dedicated 06B flow calls its sole task exactly
    # once and that task makes exactly one typed
    # ``port.persist_prepare_manifest`` call, the one persist-prepare
    # helper makes exactly one assembler call and exactly one
    # ``SidecarPreparePersistenceService.persist_prepare(result)`` call,
    # the invalid-result helper makes exactly one ``persist_prepare``
    # call whose single argument is the one fake ``None``, no
    # ``trader`` import ever sits at module level, and the only Prefect
    # surface ever called stays the task/flow decorator pair — no
    # ``prefect.states``, no state-inspection predicate, no result
    # retrieval — so no business outcome is ever inferred from a
    # Prefect state.
    source = (
        PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    ).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=_V3_06A_FIXTURE_RELATIVE_PATH)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    # The closed trader-import set: the existing 06A allowlist plus
    # exactly the three new 06B module paths.
    trader_imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not (
                    alias.name == "trader"
                    or alias.name.startswith("trader.")
                ), alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "trader" or module.startswith("trader."):
                trader_imports.add(module)
    new_06b_modules = {
        "trader.application.sidecar_prepare_fact_producer",
        "trader.application.sidecar_prepare_assembler",
        "trader.application.sidecar_prepare_persistence",
    }
    # The one additive V3-06C module joins the same closed set.
    new_06c_modules = {"trader.application.sidecar_prepare_effect_proof"}
    # The one additive V3-06D module joins the same closed set too.
    new_06d_modules = {"trader.application.sidecar_prepare_completion"}
    # The one additive V3-06E module joins the same closed set too.
    new_06e_modules = {"trader.application.sidecar_spawn_intent"}
    assert new_06b_modules <= trader_imports, sorted(trader_imports)
    assert trader_imports == new_06b_modules | new_06c_modules | (
        new_06d_modules
    ) | new_06e_modules | {
        "trader.jobs",
        "trader.application.sidecar_intent_issuance",
        "trader.persistence.store",
    }, sorted(trader_imports)
    # No trader import ever sits at module level: every one of the
    # nine approved exact-module imports lives inside a function.
    for node in tree.body:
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
    # The dedicated 06B flow calls its sole task exactly once, and
    # that task's single port call is exactly one
    # ``port.persist_prepare_manifest()`` on the injected port.
    flow_06b = functions["v3_06b_persist_prepare_flow"]
    sole_task_calls = [
        node.lineno
        for node in ast.walk(flow_06b)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "typed_sidecar_prepare_persistence_task"
    ]
    assert len(sole_task_calls) == 1, sole_task_calls
    task_06b = functions["typed_sidecar_prepare_persistence_task"]
    port_persist_calls = [
        node.lineno
        for node in ast.walk(task_06b)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "persist_prepare_manifest"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "port"
    ]
    assert len(port_persist_calls) == 1, port_persist_calls
    # The one persist-prepare helper: exactly one assembler call,
    # exactly one persistence-service construction, and exactly one
    # ``persist_prepare(result)`` carrying the assembled result alone.
    persist_helper = functions["_persist_prepare_once"]
    assembler_calls = [
        node.lineno
        for node in ast.walk(persist_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "assemble_sidecar_prepare_manifest"
    ]
    assert len(assembler_calls) == 1, assembler_calls
    service_constructions = [
        node.lineno
        for node in ast.walk(persist_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPreparePersistenceService"
    ]
    assert len(service_constructions) == 1, service_constructions
    helper_persist_calls = [
        node
        for node in ast.walk(persist_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "persist_prepare"
    ]
    assert len(helper_persist_calls) == 1
    helper_persist_call = helper_persist_calls[0]
    assert len(helper_persist_call.args) == 1
    assert isinstance(helper_persist_call.args[0], ast.Name)
    assert helper_persist_call.args[0].id == "result"
    # The invalid-result helper: exactly one ``persist_prepare`` call
    # whose single argument is the one fake ``None``.
    invalid_helper = functions["_persist_prepare_invalid_result_once"]
    invalid_persist_calls = [
        node
        for node in ast.walk(invalid_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "persist_prepare"
    ]
    assert len(invalid_persist_calls) == 1
    invalid_persist_call = invalid_persist_calls[0]
    assert len(invalid_persist_call.args) == 1
    assert isinstance(invalid_persist_call.args[0], ast.Constant)
    assert invalid_persist_call.args[0].value is None
    # No Prefect business-outcome inference: the only Prefect surface
    # ever called is the task/flow decorator pair, and no
    # state-inspection or result-retrieval name appears anywhere.
    prefect_call_attrs = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "prefect"
    }
    assert prefect_call_attrs == {"task", "flow"}, sorted(prefect_call_attrs)
    for banned in (
        "prefect.states",
        "is_completed",
        "is_failed",
        "is_crashed",
        "is_running",
        "is_pending",
        "is_scheduled",
        "retrieve_result",
        "StateType",
    ):
        assert banned not in source, banned


def test_v3_06c_fixture_boundary_is_frozen() -> None:
    # Static, runs everywhere (never imports the fixture module): the
    # additive 06C read-only prepare-effect-proof boundary inside the
    # one 06A fixture module stays frozen — the one new real module
    # path (the c3b proof module) joins the approved trader-import
    # allowlist and nothing else, the dedicated 06C flow calls its sole
    # task exactly once and returns exactly that task call, the sole
    # task makes exactly one typed ``port.verify_prepare_effect`` call,
    # the typed port method keeps the frozen guard order before its one
    # verify-helper call, the one verify helper reconstructs only the
    # named isolated store, constructs exactly one real
    # ``SidecarPrepareEffectVerifier``, and calls its
    # ``verify_prepare_effect`` exactly once over one
    # ``VerifySidecarPrepareEffectRequest`` — and never itself runs the
    # producer, assembler, or persistence service (the c3a/c2a replay
    # belongs to the real verifier; this port appends nothing) — the
    # narrow source class exposes exactly the three protocol reads over
    # the real strict repository (returning a manifest tuple, never a
    # collapsed record), the one synthetic capture minting stays
    # single-sourced (exactly one ``json.dumps`` in the whole module,
    # shared by the 06B persist path and the 06C evidence bundle), and
    # the helper's only return value is the fixed five-field safe
    # identifier tuple: proof id, proof fingerprint, the committed
    # manifest id/fingerprint, and the bound intent checkpoint id.
    source = (
        PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    ).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=_V3_06A_FIXTURE_RELATIVE_PATH)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    classes = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
    }
    # The frozen 06C surface literals.
    assert (
        'FIXTURE_06C_FLOW_AND_TASK_NAME = '
        '"daily-review-sidecar-prepare-effect-proof"' in source
    )
    assert (
        'FIXTURE_06C_ENTRYPOINT_ATTR = '
        '"v3_06c_verify_prepare_effect_flow"' in source
    )
    assert (
        'PORT_MODE_VERIFY_PREPARE_EFFECT = "verify_prepare_effect"' in source
    )
    assert "PORT_MODE_VERIFY_PREPARE_EFFECT" in ast.unparse(
        functions["_load_request"]
    )
    # The dedicated 06C flow: exactly one sole-task call, whose value
    # is the target of the flow's single assignment and the flow's
    # single return — the one bounded exposure channel of the fixed
    # safe identifiers — and one of the fixture's exactly THREE
    # deliberate result-persistence opt-ins (the pinned runtime keeps
    # flow returns in memory by default): the additive 06D completion
    # flow and the additive V3-06E spawn-intent flow persist their own
    # fixed safe classification tuples through the same explicit
    # rationale, so exactly these three flows' terminal states ever
    # carry a persisted result the executor's single client read
    # observes.
    flow_decorators = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(
            (isinstance(item, ast.Call)
             and isinstance(item.func, ast.Attribute)
             and item.func.attr == "flow")
            or isinstance(item, ast.Attribute)
            and item.attr == "flow"
            for item in node.decorator_list
        )
    ]
    persisting_flows = []
    for flow_node in flow_decorators:
        for decorator in flow_node.decorator_list:
            if not (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "flow"
            ):
                continue
            for keyword in decorator.keywords:
                if (
                    keyword.arg == "persist_result"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is True
                ):
                    persisting_flows.append(flow_node.name)
    assert persisting_flows == [
        "v3_06c_verify_prepare_effect_flow",
        "v3_06d_complete_prepare_flow",
        # The one additive V3-06E spawn-intent flow joins the same
        # closed persisting-flow set through the same explicit
        # result-persistence rationale (its own dedicated boundary
        # test pins its flow shape and safe tuple).
        "v3_06e_issue_spawn_intent_flow",
    ], persisting_flows
    flow_06c = functions["v3_06c_verify_prepare_effect_flow"]
    flow_task_calls = [
        node
        for node in ast.walk(flow_06c)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "typed_sidecar_prepare_effect_proof_task"
    ]
    assert len(flow_task_calls) == 1, flow_task_calls
    flow_returns = [
        node for node in flow_06c.body if isinstance(node, ast.Return)
    ]
    assert len(flow_returns) == 1, flow_returns
    assert isinstance(flow_returns[0].value, ast.Name), flow_returns
    flow_task_assignments = [
        node
        for node in flow_06c.body
        if isinstance(node, ast.Assign)
        and node.value is flow_task_calls[0]
    ]
    assert len(flow_task_assignments) == 1, flow_task_assignments
    assert [target.id for target in flow_task_assignments[0].targets] == [
        flow_returns[0].value.id
    ]
    # The sole 06C task: exactly one ``port.verify_prepare_effect()``
    # call on the injected port.
    task_06c = functions["typed_sidecar_prepare_effect_proof_task"]
    port_verify_calls = [
        node.lineno
        for node in ast.walk(task_06c)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "verify_prepare_effect"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "port"
    ]
    assert len(port_verify_calls) == 1, port_verify_calls
    # The typed port method: the frozen 06A guard order (request load,
    # genuine-Prefect-runtime proof) before the one verify-helper call,
    # with the exact 06C mode token routing.
    port_verify = functions["verify_prepare_effect"]
    load_calls = [
        node.lineno
        for node in ast.walk(port_verify)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_load_request"
    ]
    guard_calls = [
        node.lineno
        for node in ast.walk(port_verify)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_require_prefect_runtime_available"
    ]
    helper_calls = [
        node.lineno
        for node in ast.walk(port_verify)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_verify_prepare_effect_once"
    ]
    assert load_calls and guard_calls and helper_calls
    assert max(load_calls) < min(helper_calls)
    assert max(guard_calls) < min(helper_calls)
    assert "PORT_MODE_VERIFY_PREPARE_EFFECT" in ast.unparse(port_verify)
    # The one verify helper: exactly one store open of the proven
    # request path, exactly one real verifier construction, and exactly
    # one ``verify_prepare_effect`` call whose single argument is one
    # ``VerifySidecarPrepareEffectRequest`` construction — and none of
    # the write/replay surfaces (the replay belongs to the verifier).
    verify_helper = functions["_verify_prepare_effect_once"]
    store_opens = [
        node.lineno
        for node in ast.walk(verify_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "open"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "CandidateStore"
    ]
    assert len(store_opens) == 1, store_opens
    verifier_constructions = [
        node.lineno
        for node in ast.walk(verify_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareEffectVerifier"
    ]
    assert len(verifier_constructions) == 1, verifier_constructions
    verify_calls = [
        node
        for node in ast.walk(verify_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "verify_prepare_effect"
    ]
    assert len(verify_calls) == 1
    verify_call = verify_calls[0]
    assert isinstance(verify_call.func, ast.Attribute)
    assert isinstance(verify_call.func.value, ast.Call)
    assert isinstance(verify_call.func.value.func, ast.Name)
    assert (
        verify_call.func.value.func.id == "SidecarPrepareEffectVerifier"
    )
    assert len(verify_call.args) == 1
    assert isinstance(verify_call.args[0], ast.Call)
    assert isinstance(verify_call.args[0].func, ast.Name)
    assert (
        verify_call.args[0].func.id == "VerifySidecarPrepareEffectRequest"
    )
    for banned_call in (
        "produce_daily_review_prepare_facts",
        "assemble_sidecar_prepare_manifest",
        "SidecarPreparePersistenceService",
        "persist_prepare",
        "SidecarNextIntentIssuanceService",
        "issue_next_intent",
    ):
        assert banned_call not in ast.unparse(verify_helper), banned_call
    # The helper's only return value: the fixed five-field safe
    # identifier tuple (proof id, proof fingerprint, committed manifest
    # id/fingerprint, bound intent checkpoint id) — nothing else about
    # the minted proof crosses the port boundary.
    helper_returns = [
        node
        for node in verify_helper.body
        if isinstance(node, ast.Return)
    ]
    assert len(helper_returns) == 1, helper_returns

    def _dotted_path(node):
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if isinstance(node, ast.Name):
            parts.append(node.id)
        return ".".join(reversed(parts))

    return_value = helper_returns[0].value
    assert isinstance(return_value, ast.Tuple), ast.unparse(return_value)
    returned_paths = [_dotted_path(elt) for elt in return_value.elts]
    assert returned_paths == [
        "proof.proof_id",
        "proof.proof_fingerprint",
        "proof.manifest.manifest_id",
        "proof.manifest.manifest_fingerprint",
        "proof.intent_checkpoint_id",
    ], returned_paths
    # The narrow read-only proof source: exactly the three protocol
    # reads over the real strict repository, the manifest read returned
    # as an exact tuple, and the evidence minted only for the exact
    # durable sequence-1 intent checkpoint id.
    source_class = classes.get("_V3_06CIsolatedPrepareEffectProofSource")
    assert source_class is not None, sorted(classes)
    assert {
        node.name
        for node in source_class.body
        if isinstance(node, ast.FunctionDef)
    } == {
        "__init__",
        "get_occurrence",
        "get_prepare_manifests",
        "get_prepare_effect_evidence",
    }
    get_occurrence = next(
        node
        for node in source_class.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "get_occurrence"
    )
    occurrence_reads = [
        node.lineno
        for node in ast.walk(get_occurrence)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "_repository"
    ]
    assert len(occurrence_reads) == 1, occurrence_reads
    get_manifests = next(
        node
        for node in source_class.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "get_prepare_manifests"
    )
    manifest_reads = [
        node.lineno
        for node in ast.walk(get_manifests)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get_prepare_manifest"
    ]
    assert len(manifest_reads) == 1, manifest_reads
    get_evidence = next(
        node
        for node in source_class.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "get_prepare_effect_evidence"
    )
    evidence_occurrence_reads = [
        node.lineno
        for node in ast.walk(get_evidence)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "_repository"
    ]
    assert len(evidence_occurrence_reads) == 1, evidence_occurrence_reads
    evidence_mint_calls = [
        node.lineno
        for node in ast.walk(get_evidence)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_mint_synthetic_prepare_capture"
    ]
    assert len(evidence_mint_calls) == 1, evidence_mint_calls
    evidence_constructions = [
        node.lineno
        for node in ast.walk(get_evidence)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareEffectEvidence"
    ]
    assert len(evidence_constructions) == 1, evidence_constructions
    assert "checkpoint_id != intent_checkpoint_id" in ast.unparse(
        get_evidence
    )
    # The one shared synthetic capture minting: exactly one
    # ``json.dumps`` in the whole module (inside the mint helper), used
    # exactly once by the 06B persist path and once by the 06C evidence
    # read, so the seed and the proof replay can never drift.
    dumps_calls = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "dumps"
    ]
    assert len(dumps_calls) == 1, dumps_calls
    mint_helper = functions["_mint_synthetic_prepare_capture"]
    assert min(dumps_calls) >= mint_helper.lineno
    assert min(dumps_calls) <= mint_helper.end_lineno
    persist_helper = functions["_persist_prepare_once"]
    persist_mint_calls = [
        node.lineno
        for node in ast.walk(persist_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_mint_synthetic_prepare_capture"
    ]
    assert len(persist_mint_calls) == 1, persist_mint_calls
    # The additive 06C missing-evidence rejection surface: the one new
    # controlled port mode (accepted by the closed request set and the
    # typed port method), the one subclass whose sole override is the
    # evidence read — returning the controlled missing bundle only for
    # the exact bound intent after the same real durable reads, never
    # minting a capture or constructing an evidence bundle — and the
    # verify helper's routing between the two source classes while its
    # single real verifier construction and single verify call stay
    # exactly as pinned above.
    assert '"verify_prepare_effect_missing_evidence"' in source
    assert "PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE" in source
    assert "PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE" in ast.unparse(
        functions["_load_request"]
    )
    assert "PORT_MODE_VERIFY_PREPARE_EFFECT_MISSING_EVIDENCE" in ast.unparse(
        port_verify
    )
    missing_class = classes.get("_V3_06CMissingEvidenceProofSource")
    assert missing_class is not None, sorted(classes)
    assert [
        base.id
        for base in missing_class.bases
        if isinstance(base, ast.Name)
    ] == ["_V3_06CIsolatedPrepareEffectProofSource"]
    missing_method = next(
        node
        for node in missing_class.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "get_prepare_effect_evidence"
    )
    missing_unparse = ast.unparse(missing_method)
    assert "_mint_synthetic_prepare_capture" not in missing_unparse
    assert "SidecarPrepareEffectEvidence" not in missing_unparse
    assert missing_unparse.count("return None") >= 1
    missing_evidence_reads = [
        node.lineno
        for node in ast.walk(missing_method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "_repository"
    ]
    assert len(missing_evidence_reads) == 1, missing_evidence_reads
    verify_helper_unparse = ast.unparse(verify_helper)
    assert (
        "_V3_06CMissingEvidenceProofSource" in verify_helper_unparse
    ), "the verify helper must route to the missing-evidence source"
    assert (
        "_V3_06CIsolatedPrepareEffectProofSource" in verify_helper_unparse
    ), "the verify helper must keep routing to the genuine source"


def test_v3_06d_fixture_boundary_is_frozen() -> None:
    # Static, runs everywhere (never imports the fixture module): the
    # additive 06D proof-gated prepare-completion boundary inside the
    # one 06A fixture module stays frozen — the one new real module
    # path (the c3c completion module) joins the approved trader-import
    # allowlist and nothing else, the dedicated 06D flow persists
    # exactly its fixed safe classification tuple (the fixture's second
    # deliberate result-persistence opt-in, the same explicit rationale
    # as 06C) and calls its sole task exactly once returning exactly
    # that task call, the sole task makes exactly one typed
    # ``port.complete_prepare`` call, the typed port method keeps the
    # frozen 06A guard order before its one completion-helper call and
    # routes exactly the two 06D mode tokens to it, and the one
    # completion helper reconstructs only the named isolated store,
    # constructs exactly one real c3b verifier and exactly one real c3c
    # service, makes exactly one verify call over one
    # ``VerifySidecarPrepareEffectRequest`` and exactly one
    # ``complete_prepare`` call whose single argument is one
    # ``CompleteSidecarPrepareRequest`` construction — never calling
    # the repository's append, the producer, the assembler, the
    # persistence service, or any intent/spawn surface itself. The
    # helper's single derivation branch derives the lease-fence
    # occurrence time from the strictly read durable
    # ``occurrence.parent_job.lease_until`` (failing closed when the
    # parent holds no lease) instead of trusting the request's
    # ``occurred_at`` — the success row keeps the request's parsed
    # time — and its only return value is the fixed three-field safe
    # classification tuple: the c3c typed disposition value plus, for
    # the committed disposition only, the committed checkpoint id and
    # semantic fingerprint, with the fixed absent literal for every
    # zero-write disposition. The audited children never open the c3c
    # module (it runs only inside the flow-run process through this
    # fixture), and both child programs mirror the fixed completion
    # literals their assertions rely on.
    source = (
        PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    ).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=_V3_06A_FIXTURE_RELATIVE_PATH)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    # The frozen 06D surface literals.
    assert (
        '"daily-review-sidecar-prepare-completion"' in source
    )
    assert (
        'FIXTURE_06D_ENTRYPOINT_ATTR = '
        '"v3_06d_complete_prepare_flow"' in source
    )
    assert 'PORT_MODE_COMPLETE_PREPARE = "complete_prepare"' in source
    assert '"complete_prepare_lease_fence"' in source
    assert "PORT_MODE_COMPLETE_PREPARE" in ast.unparse(
        functions["_load_request"]
    )
    # The dedicated 06D flow: the second deliberate result-persistence
    # opt-in persisting exactly the fixed safe classification tuple,
    # exactly one sole-task call whose value is the target of the
    # flow's single assignment and the flow's single return.
    flow_06d_decorators = [
        decorator
        for decorator in functions[
            "v3_06d_complete_prepare_flow"
        ].decorator_list
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "flow"
    ]
    assert len(flow_06d_decorators) == 1, flow_06d_decorators
    persist_keywords = [
        keyword.value.value
        for keyword in flow_06d_decorators[0].keywords
        if keyword.arg == "persist_result"
        and isinstance(keyword.value, ast.Constant)
    ]
    assert persist_keywords == [True], persist_keywords
    flow_06d = functions["v3_06d_complete_prepare_flow"]
    flow_task_calls = [
        node
        for node in ast.walk(flow_06d)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "typed_sidecar_prepare_completion_task"
    ]
    assert len(flow_task_calls) == 1, flow_task_calls
    flow_returns = [
        node for node in flow_06d.body if isinstance(node, ast.Return)
    ]
    assert len(flow_returns) == 1, flow_returns
    assert isinstance(flow_returns[0].value, ast.Name), flow_returns
    flow_task_assignments = [
        node
        for node in flow_06d.body
        if isinstance(node, ast.Assign)
        and node.value is flow_task_calls[0]
    ]
    assert len(flow_task_assignments) == 1, flow_task_assignments
    assert [target.id for target in flow_task_assignments[0].targets] == [
        flow_returns[0].value.id
    ]
    # The sole 06D task: exactly one ``port.complete_prepare()`` call
    # on the injected port.
    task_06d = functions["typed_sidecar_prepare_completion_task"]
    port_complete_calls = [
        node.lineno
        for node in ast.walk(task_06d)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "complete_prepare"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "port"
    ]
    assert len(port_complete_calls) == 1, port_complete_calls
    # The typed port method: the frozen 06A guard order (request load,
    # genuine-Prefect-runtime proof) before the one completion-helper
    # call, with the exact two 06D mode tokens routing to it.
    port_complete = functions["complete_prepare"]
    load_calls = [
        node.lineno
        for node in ast.walk(port_complete)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_load_request"
    ]
    guard_calls = [
        node.lineno
        for node in ast.walk(port_complete)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_require_prefect_runtime_available"
    ]
    helper_calls = [
        node.lineno
        for node in ast.walk(port_complete)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_complete_prepare_once"
    ]
    assert load_calls and guard_calls and helper_calls
    assert max(load_calls) < min(helper_calls)
    assert max(guard_calls) < min(helper_calls)
    assert "PORT_MODE_COMPLETE_PREPARE" in ast.unparse(port_complete)
    assert "PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE" in ast.unparse(
        port_complete
    )
    # The one completion helper: exactly one store open of the proven
    # request path, one real verifier construction, one verify call
    # over one VerifySidecarPrepareEffectRequest, one real completion
    # service construction, and one complete_prepare call whose single
    # argument is one CompleteSidecarPrepareRequest construction — and
    # none of the surfaces whose authority belongs to the services.
    completion_helper = functions["_complete_prepare_once"]
    store_opens = [
        node.lineno
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "open"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "CandidateStore"
    ]
    assert len(store_opens) == 1, store_opens
    verifier_constructions = [
        node.lineno
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareEffectVerifier"
    ]
    assert len(verifier_constructions) == 1, verifier_constructions
    verify_calls = [
        node
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "verify_prepare_effect"
    ]
    assert len(verify_calls) == 1
    verify_call = verify_calls[0]
    assert isinstance(verify_call.func, ast.Attribute)
    assert isinstance(verify_call.func.value, ast.Call)
    assert isinstance(verify_call.func.value.func, ast.Name)
    assert (
        verify_call.func.value.func.id == "SidecarPrepareEffectVerifier"
    )
    assert len(verify_call.args) == 1
    assert isinstance(verify_call.args[0], ast.Call)
    assert isinstance(verify_call.args[0].func, ast.Name)
    assert (
        verify_call.args[0].func.id == "VerifySidecarPrepareEffectRequest"
    )
    service_constructions = [
        node.lineno
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareCompletionService"
    ]
    assert len(service_constructions) == 1, service_constructions
    complete_calls = [
        node
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "complete_prepare"
    ]
    assert len(complete_calls) == 1
    complete_call = complete_calls[0]
    assert len(complete_call.args) == 1
    assert isinstance(complete_call.args[0], ast.Call)
    assert isinstance(complete_call.args[0].func, ast.Name)
    assert (
        complete_call.args[0].func.id == "CompleteSidecarPrepareRequest"
    )
    for banned_call in (
        "append_checkpoint",
        "produce_daily_review_prepare_facts",
        "assemble_sidecar_prepare_manifest",
        "SidecarPreparePersistenceService",
        "persist_prepare",
        "SidecarNextIntentIssuanceService",
        "issue_next_intent",
        "sidecar_spawn_intent",
        "SidecarSpawnIntent",
    ):
        assert (
            banned_call not in ast.unparse(completion_helper)
        ), banned_call
    # The helper's exact trader import set: the c3c completion module,
    # the c3b proof module, and the real store module — nothing else.
    helper_trader_imports = {
        node.module
        for node in ast.walk(completion_helper)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("trader")
    }
    assert helper_trader_imports == {
        "trader.application.sidecar_prepare_completion",
        "trader.application.sidecar_prepare_effect_proof",
        "trader.persistence.store",
    }, sorted(helper_trader_imports)
    # The one derivation branch: the lease-fence row's occurrence time
    # is the strictly read durable lease_until of the occurrence's
    # parent job — never the request text — failing closed on an
    # unleased parent, while the success row keeps the request's
    # parsed occurrence time. The helper's only port-mode conditional
    # is this single branch: both modes otherwise share one unbranched
    # code path.
    helper_unparse = ast.unparse(completion_helper)
    assert (
        helper_unparse.count("PORT_MODE_COMPLETE_PREPARE_LEASE_FENCE") == 1
    ), "the completion helper must carry exactly one fence branch"
    assert (
        "occurred_at = _parse_request_utc(request['occurred_at'])"
        in helper_unparse
    ), "the success row must keep the request's parsed occurrence time"
    assert (
        "lease_until = occurrence.parent_job.lease_until"
        in helper_unparse
    ), "the fence row must derive its time from the durable lease_until"
    assert "if lease_until is None:" in helper_unparse, (
        "the fence derivation must fail closed on an unleased parent"
    )
    assert "occurred_at = lease_until" in helper_unparse
    # The helper's only return value: the fixed three-field safe
    # classification tuple — the c3c typed disposition value plus the
    # committed checkpoint id and semantic fingerprint for the
    # committed disposition, the fixed absent literal otherwise — so
    # neither the proof, the request, nor the full c3c result crosses
    # the port boundary.
    helper_returns = [
        node
        for node in completion_helper.body
        if isinstance(node, ast.Return)
    ]
    assert len(helper_returns) == 1, helper_returns
    return_value = helper_returns[0].value
    assert isinstance(return_value, ast.Tuple), ast.unparse(return_value)
    assert len(return_value.elts) == 3
    assert ast.unparse(return_value.elts[0]) == "result.disposition.value"
    for conditional_elt, committed_path in (
        (return_value.elts[1], "checkpoint.checkpoint_id"),
        (return_value.elts[2], "checkpoint.semantic_fingerprint"),
    ):
        assert isinstance(conditional_elt, ast.IfExp), ast.unparse(
            conditional_elt
        )
        assert ast.unparse(conditional_elt.test) == (
            "checkpoint is not None"
        )
        assert ast.unparse(conditional_elt.body) == committed_path
        assert isinstance(conditional_elt.orelse, ast.Name)
        assert conditional_elt.orelse.id == "COMPLETION_ABSENT_IDENTIFIER"
    # The audited children never open the c3c module: the completion
    # service runs only inside the flow-run process through this
    # fixture, so the exact module path stays refused by the 06A
    # repository-open allowlist.
    assert not _v3_06a_allowed_repo_open(
        os.fspath(
            PROJECT_ROOT
            / "trader"
            / "application"
            / "sidecar_prepare_completion.py"
        )
    )
    # The two-way literal mirrors both child programs and the executor
    # rely on: the flow/task name and deployment entrypoint routing,
    # the two mode tokens, the two disposition literals of the frozen
    # c3c vocabulary the executor's bounded result read expects, and
    # the completion-key prefix behind both children's in-child
    # key-shape boolean.
    for literal in (
        _V3_06D_FLOW_AND_TASK_NAME,
        _V3_06D_FLOW_ENTRYPOINT_ATTR,
        _V3_06D_PORT_MODE,
        _V3_06D_FENCE_PORT_MODE,
        _V3_06D_COMMITTED_DISPOSITION,
        _V3_06D_FENCE_DISPOSITION,
    ):
        assert literal in _V3_06A_EXECUTOR_CHILD_SOURCE, literal
    for program in (
        _V3_06A_EXECUTOR_CHILD_SOURCE,
        _V3_06A_V3_READER_CHILD_SOURCE,
    ):
        assert _V3_06D_COMPLETION_KEY_PREFIX in program


def test_v3_06e_fixture_boundary_is_frozen() -> None:
    # Static, runs everywhere (never imports the fixture module): the
    # additive 06E proof-gated spawn-intent boundary inside the one 06A
    # fixture module stays frozen — the one new real module path (the
    # c4a spawn-intent module) joins the approved trader-import
    # allowlist and nothing else, the dedicated 06E flow persists
    # exactly its fixed safe classification tuple (the fixture's third
    # deliberate result-persistence opt-in, the same explicit rationale
    # as 06C/06D) and calls its sole task exactly once returning
    # exactly that task call, the sole task makes exactly one typed
    # ``port.issue_spawn_intent`` call, the typed port method keeps the
    # frozen 06A guard order before its one spawn-helper call and
    # routes exactly the two 06E mode tokens to it, and the one spawn
    # helper reconstructs only the named isolated store, constructs
    # exactly one real c3b verifier, one real c3c service, and one
    # real c4a service, makes exactly one verify call over one
    # ``VerifySidecarPrepareEffectRequest``, exactly one
    # ``complete_prepare`` call whose single argument is one
    # ``CompleteSidecarPrepareRequest`` construction, and exactly one
    # ``issue_spawn_intent`` call whose single argument is one
    # ``IssueSidecarSpawnIntentRequest`` construction whose
    # ``prepare_completion`` value is the bare original ``completion``
    # object the c3c call returned — never calling the repository's
    # append, the producer, the assembler, the persistence service,
    # any intent surface, or any later-stage spawn surface itself. The
    # helper's single derivation branch derives the C4A lease-fence
    # occurrence time from the strictly read durable
    # ``baseline.parent_job.lease_until`` (failing closed when the
    # parent holds no lease) while the preceding C3C call always keeps
    # the request's parsed ``occurred_at`` — and its only return value
    # is the fixed three-field safe classification tuple: the C4A
    # typed disposition value plus, for the committed disposition only,
    # the committed sequence-3 checkpoint id and semantic fingerprint,
    # with the fixed absent literal for every zero-write disposition.
    # The audited children never open the c4a module (it runs only
    # inside the flow-run process through this fixture), and both
    # child programs mirror the fixed spawn literals their assertions
    # rely on.
    source = (
        PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    ).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=_V3_06A_FIXTURE_RELATIVE_PATH)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    # The frozen 06E surface literals.
    assert '"daily-review-sidecar-spawn-intent"' in source
    assert (
        'FIXTURE_06E_ENTRYPOINT_ATTR = '
        '"v3_06e_issue_spawn_intent_flow"' in source
    )
    assert 'PORT_MODE_ISSUE_SPAWN_INTENT = "issue_spawn_intent"' in source
    assert '"issue_spawn_intent_lease_fence"' in source
    assert "PORT_MODE_ISSUE_SPAWN_INTENT" in ast.unparse(
        functions["_load_request"]
    )
    # The dedicated 06E flow: the third deliberate result-persistence
    # opt-in persisting exactly the fixed safe classification tuple,
    # exactly one sole-task call whose value is the target of the
    # flow's single assignment and the flow's single return.
    flow_06e_decorators = [
        decorator
        for decorator in functions[
            "v3_06e_issue_spawn_intent_flow"
        ].decorator_list
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and decorator.func.attr == "flow"
    ]
    assert len(flow_06e_decorators) == 1, flow_06e_decorators
    persist_keywords = [
        keyword.value.value
        for keyword in flow_06e_decorators[0].keywords
        if keyword.arg == "persist_result"
        and isinstance(keyword.value, ast.Constant)
    ]
    assert persist_keywords == [True], persist_keywords
    flow_06e = functions["v3_06e_issue_spawn_intent_flow"]
    flow_task_calls = [
        node
        for node in ast.walk(flow_06e)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "typed_sidecar_spawn_intent_task"
    ]
    assert len(flow_task_calls) == 1, flow_task_calls
    flow_returns = [
        node for node in flow_06e.body if isinstance(node, ast.Return)
    ]
    assert len(flow_returns) == 1, flow_returns
    assert isinstance(flow_returns[0].value, ast.Name), flow_returns
    flow_task_assignments = [
        node
        for node in flow_06e.body
        if isinstance(node, ast.Assign)
        and node.value is flow_task_calls[0]
    ]
    assert len(flow_task_assignments) == 1, flow_task_assignments
    assert [target.id for target in flow_task_assignments[0].targets] == [
        flow_returns[0].value.id
    ]
    # The sole 06E task: exactly one ``port.issue_spawn_intent()`` call
    # on the injected port.
    task_06e = functions["typed_sidecar_spawn_intent_task"]
    port_spawn_calls = [
        node.lineno
        for node in ast.walk(task_06e)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "issue_spawn_intent"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "port"
    ]
    assert len(port_spawn_calls) == 1, port_spawn_calls
    # The typed port method: the frozen 06A guard order (request load,
    # genuine-Prefect-runtime proof) before the one spawn-helper call,
    # with the exact two 06E mode tokens routing to it.
    port_spawn = functions["issue_spawn_intent"]
    load_calls = [
        node.lineno
        for node in ast.walk(port_spawn)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_load_request"
    ]
    guard_calls = [
        node.lineno
        for node in ast.walk(port_spawn)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_require_prefect_runtime_available"
    ]
    helper_calls = [
        node.lineno
        for node in ast.walk(port_spawn)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_issue_spawn_intent_once"
    ]
    assert load_calls and guard_calls and helper_calls
    assert max(load_calls) < min(helper_calls)
    assert max(guard_calls) < min(helper_calls)
    assert "PORT_MODE_ISSUE_SPAWN_INTENT" in ast.unparse(port_spawn)
    assert "PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE" in ast.unparse(
        port_spawn
    )
    # The one spawn helper: exactly one store open of the proven
    # request path, one real verifier construction, one verify call
    # over one VerifySidecarPrepareEffectRequest, one real completion
    # service construction and one complete_prepare call whose single
    # argument is one CompleteSidecarPrepareRequest construction, and
    # one real issuance service construction and one issue_spawn_intent
    # call whose single argument is one IssueSidecarSpawnIntentRequest
    # construction — and none of the surfaces whose authority belongs
    # to the services or any later stage.
    spawn_helper = functions["_issue_spawn_intent_once"]
    store_opens = [
        node.lineno
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "open"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "CandidateStore"
    ]
    assert len(store_opens) == 1, store_opens
    verifier_constructions = [
        node.lineno
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareEffectVerifier"
    ]
    assert len(verifier_constructions) == 1, verifier_constructions
    verify_calls = [
        node
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "verify_prepare_effect"
    ]
    assert len(verify_calls) == 1
    verify_call = verify_calls[0]
    assert isinstance(verify_call.func, ast.Attribute)
    assert isinstance(verify_call.func.value, ast.Call)
    assert isinstance(verify_call.func.value.func, ast.Name)
    assert (
        verify_call.func.value.func.id == "SidecarPrepareEffectVerifier"
    )
    assert len(verify_call.args) == 1
    assert isinstance(verify_call.args[0], ast.Call)
    assert isinstance(verify_call.args[0].func, ast.Name)
    assert (
        verify_call.args[0].func.id == "VerifySidecarPrepareEffectRequest"
    )
    completion_service_constructions = [
        node.lineno
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarPrepareCompletionService"
    ]
    assert len(completion_service_constructions) == 1, (
        completion_service_constructions
    )
    complete_calls = [
        node
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "complete_prepare"
    ]
    assert len(complete_calls) == 1
    complete_call = complete_calls[0]
    assert len(complete_call.args) == 1
    assert isinstance(complete_call.args[0], ast.Call)
    assert isinstance(complete_call.args[0].func, ast.Name)
    assert (
        complete_call.args[0].func.id == "CompleteSidecarPrepareRequest"
    )
    issuance_service_constructions = [
        node.lineno
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SidecarSpawnIntentIssuanceService"
    ]
    assert len(issuance_service_constructions) == 1, (
        issuance_service_constructions
    )
    issue_calls = [
        node
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "issue_spawn_intent"
    ]
    assert len(issue_calls) == 1
    issue_call = issue_calls[0]
    assert len(issue_call.args) == 1
    assert isinstance(issue_call.args[0], ast.Call)
    assert isinstance(issue_call.args[0].func, ast.Name)
    assert (
        issue_call.args[0].func.id == "IssueSidecarSpawnIntentRequest"
    )
    # The exact-original-completion rule: the issuance request's
    # ``prepare_completion`` value is the bare ``completion`` name —
    # the very object the one complete_prepare call returned, assigned
    # by the helper's own single assignment of that call — so no
    # serialization, copy, reconstruction, or second object can stand
    # between the c3c result and the c4a request.
    issue_request_keywords = {
        keyword.arg: keyword.value
        for keyword in issue_call.args[0].keywords
    }
    assert set(issue_request_keywords) == {
        "prepare_completion",
        "expected_attempt_count",
        "occurred_at",
        "claim_token",
    }, sorted(issue_request_keywords)
    assert isinstance(
        issue_request_keywords["prepare_completion"], ast.Name
    )
    assert issue_request_keywords["prepare_completion"].id == "completion"
    completion_assignments = [
        node
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.Assign)
        and node.value is complete_call
    ]
    assert len(completion_assignments) == 1, completion_assignments
    assert [target.id for target in completion_assignments[0].targets] == [
        "completion"
    ]
    for banned_call in (
        "append_checkpoint",
        "produce_daily_review_prepare_facts",
        "assemble_sidecar_prepare_manifest",
        "SidecarPreparePersistenceService",
        "persist_prepare",
        "SidecarNextIntentIssuanceService",
        "issue_next_intent",
        "sidecar_spawn_completion",
        "SidecarSpawnCompletion",
        "sidecar_spawn_attempt_request",
        "SidecarSpawnAttemptRequest",
        "sidecar_child_claim_store",
        "SidecarChildClaimStore",
    ):
        assert banned_call not in ast.unparse(spawn_helper), banned_call
    # The helper's exact trader import set: the c3c completion module,
    # the c3b proof module, the c4a spawn-intent module, and the real
    # store module — nothing else.
    helper_trader_imports = {
        node.module
        for node in ast.walk(spawn_helper)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("trader")
    }
    assert helper_trader_imports == {
        "trader.application.sidecar_prepare_completion",
        "trader.application.sidecar_prepare_effect_proof",
        "trader.application.sidecar_spawn_intent",
        "trader.persistence.store",
    }, sorted(helper_trader_imports)
    # The one derivation branch: the lease-fence row's C4A occurrence
    # time is the strictly read durable lease_until of the baseline
    # occurrence's parent job — never the request text — failing
    # closed on an unleased parent, while the preceding C3C call
    # always keeps the request's parsed occurrence time. The helper's
    # only port-mode conditional is this single branch: both modes
    # otherwise share one unbranched code path.
    helper_unparse = ast.unparse(spawn_helper)
    assert (
        helper_unparse.count("PORT_MODE_ISSUE_SPAWN_INTENT_LEASE_FENCE") == 1
    ), "the spawn helper must carry exactly one fence branch"
    assert (
        "occurred_at = _parse_request_utc(request['occurred_at'])"
        in helper_unparse
    ), "the C3C call must keep the request's parsed occurrence time"
    assert (
        "lease_until = baseline.parent_job.lease_until" in helper_unparse
    ), "the fence row must derive its C4A time from the durable lease_until"
    assert "if lease_until is None:" in helper_unparse, (
        "the fence derivation must fail closed on an unleased parent"
    )
    assert "spawn_occurred_at = lease_until" in helper_unparse
    assert "occurred_at=occurred_at" in helper_unparse, (
        "the CompleteSidecarPrepareRequest must carry the request's "
        "parsed occurrence time directly"
    )
    # The helper's only return value: the fixed three-field safe
    # classification tuple — the C4A typed disposition value plus the
    # committed sequence-3 checkpoint id and semantic fingerprint for
    # the committed disposition, the fixed absent literal otherwise —
    # so neither the proof, the original completion object, the C4A
    # request, nor the full C4A result crosses the port boundary.
    helper_returns = [
        node
        for node in spawn_helper.body
        if isinstance(node, ast.Return)
    ]
    assert len(helper_returns) == 1, helper_returns
    return_value = helper_returns[0].value
    assert isinstance(return_value, ast.Tuple), ast.unparse(return_value)
    assert len(return_value.elts) == 3
    assert ast.unparse(return_value.elts[0]) == "result.disposition.value"
    for conditional_elt, committed_path in (
        (return_value.elts[1], "spawn_checkpoint.checkpoint_id"),
        (return_value.elts[2], "spawn_checkpoint.semantic_fingerprint"),
    ):
        assert isinstance(conditional_elt, ast.IfExp), ast.unparse(
            conditional_elt
        )
        assert ast.unparse(conditional_elt.test) == (
            "spawn_checkpoint is not None"
        )
        assert ast.unparse(conditional_elt.body) == committed_path
        assert isinstance(conditional_elt.orelse, ast.Name)
        assert conditional_elt.orelse.id == "SPAWN_ABSENT_IDENTIFIER"
    # The audited children never open the c4a module: the issuance
    # service runs only inside the flow-run process through this
    # fixture, so the exact module path stays refused by the 06A
    # repository-open allowlist.
    assert not _v3_06a_allowed_repo_open(
        os.fspath(
            PROJECT_ROOT
            / "trader"
            / "application"
            / "sidecar_spawn_intent.py"
        )
    )
    # The two-way literal mirrors both child programs and the executor
    # rely on: the flow/task name and deployment entrypoint routing,
    # the two mode tokens, the two disposition literals of the frozen
    # c4a vocabulary the executor's bounded result read expects, and
    # the spawn-intent idempotency- and operation-key prefixes behind
    # both children's in-child row-aware key-shape booleans.
    for literal in (
        _V3_06E_FLOW_AND_TASK_NAME,
        _V3_06E_FLOW_ENTRYPOINT_ATTR,
        _V3_06E_PORT_MODE,
        _V3_06E_FENCE_PORT_MODE,
        _V3_06E_COMMITTED_DISPOSITION,
        _V3_06E_FENCE_DISPOSITION,
    ):
        assert literal in _V3_06A_EXECUTOR_CHILD_SOURCE, literal
    for program in (
        _V3_06A_EXECUTOR_CHILD_SOURCE,
        _V3_06A_V3_READER_CHILD_SOURCE,
    ):
        assert _V3_06E_SPAWN_KEY_PREFIX in program
        assert _V3_06E_SPAWN_OPERATION_KEY_PREFIX in program


def test_v3_06a_child_program_literals_stay_honest() -> None:
    # Static, runs everywhere: both plain-string child programs carry
    # every fixed parent-side literal their assertions rely on (stage
    # labels, the retained marker, the fixture entrypoint routing, the
    # deployment/queue/runner names, the typed-request environment
    # name), load the V3 source exactly as approved (three namespace
    # stubs with the sentinel fail-closed marker, the real pure
    # ``trader.jobs`` package, and the real ``CandidateStore`` only
    # from the exact ``trader.persistence.store`` module — never any
    # facade or package-initializer import), never import Prefect
    # inside the V3 reader, and never reference ``.env.local`` or any
    # credential-bearing environment name.
    for stage_label in _V3_06A_PAYLOAD_STAGE_LABELS:
        assert stage_label in _V3_06A_EXECUTOR_CHILD_SOURCE, stage_label
    assert 'payload["stage"] = _stage' in _V3_06A_EXECUTOR_CHILD_SOURCE
    # Exact two-way mirror: the child's own stage allowlist tuple must
    # equal the parent-side literal tuple, so neither side can drift.
    executor_tree = ast.parse(
        _V3_06A_EXECUTOR_CHILD_SOURCE, filename="<v3-06a-executor>"
    )
    stage_allowlist_assignment = None
    for node in executor_tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "_STAGE_ALLOWLIST"
            for target in node.targets
        ):
            stage_allowlist_assignment = node.value
    assert isinstance(stage_allowlist_assignment, ast.Tuple)
    child_stage_labels = tuple(
        element.value
        for element in stage_allowlist_assignment.elts
        if isinstance(element, ast.Constant)
    )
    assert child_stage_labels == _V3_06A_PAYLOAD_STAGE_LABELS
    # The scheduled-row span stays one coarse label carrying a single
    # bare exact expected-count assertion, and the runner span keeps
    # only the coarse construction label plus the pinned poller
    # ``run_once`` marker: the temporary substage, per-key, cycle,
    # below/above, and context-entry diagnostics were removed once
    # the replay row's root cause was verified (the pinned ``Runner``
    # shutdown pause; ADR), so no substage ordering or fragment is
    # pinned here — the exact two-way mirror above is the full label
    # contract.
    for literal in (
        _V3_06A_FIXTURE_RELATIVE_PATH.rsplit("/", 1)[-1],
        _V3_06A_FLOW_ENTRYPOINT_ATTR,
        _V3_06A_DEPLOYMENT_NAME,
        _V3_06A_DEPLOYMENT_SCHEDULE_SLUG,
        _V3_06A_WORK_QUEUE_NAME,
        _V3_06A_RUNNER_NAME,
        _V3_06A_REQUEST_ENVIRONMENT_NAME,
        _V3_06A_REQUEST_FILE_NAME,
        f'cron="{_V3_06A_CRON}"',
        f'timezone="{_V3_06A_TIMEZONE}"',
        _V3_06A_FLOW_AND_TASK_NAME,
        "path=flow_source_root",
        "shutil.copyfile(",
    ):
        assert literal in _V3_06A_EXECUTOR_CHILD_SOURCE, literal
    # The deployment path stays the staged flow-source root (the
    # fixture copied there alone), never the repository checkout.
    assert "path=repo_root" not in _V3_06A_EXECUTOR_CHILD_SOURCE
    for program in (
        _V3_06A_EXECUTOR_CHILD_SOURCE,
        _V3_06A_V3_READER_CHILD_SOURCE,
    ):
        tree = ast.parse(program, filename="<v3-06a-child>")
        # The exact Codex-approved loading in both children: the three
        # namespace stubs (exact package names, pinned ``__path__``,
        # sentinel marker, fail-closed on a non-stub parent already in
        # ``sys.modules``) plus only the real pure ``trader.jobs``
        # package, the exact real ``trader.persistence.store`` module,
        # and the exact real application service module (whose minted
        # key-prefix constants prove the checkpoint key shapes) —
        # never any facade or package-initializer import.
        stub_spec_names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name)
                and target.id == "_NAMESPACE_STUB_PACKAGES"
                for target in node.targets
            ):
                for element in node.value.elts:
                    stub_spec_names.append(element.elts[0].value)
        assert stub_spec_names == [
            "trader",
            "trader.application",
            "trader.persistence",
        ], stub_spec_names
        assert "sys.modules[module_name] = stub" in program
        assert "__v3_06a_namespace_stub__" in program
        assert "_V3_06A_ForbiddenParentPackagePresent" in program
        program_trader_imports: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not (
                        alias.name == "trader"
                        or alias.name.startswith("trader.")
                    ), alias.name
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "trader" or module.startswith("trader."):
                    program_trader_imports.add(module)
        # The two children keep distinct exact import sets since the
        # additive V3-06C pre-schedule manifest seed: the executor alone
        # runs the real producer/assembler/persistence-service chain in
        # its own process, while the fresh V3 reader keeps the original
        # three-module read-only set.
        expected_program_imports = (
            {
                "trader.jobs",
                "trader.persistence.store",
                "trader.application.sidecar_intent_issuance",
                "trader.application.sidecar_prepare_fact_producer",
                "trader.application.sidecar_prepare_assembler",
                "trader.application.sidecar_prepare_persistence",
            }
            if program is _V3_06A_EXECUTOR_CHILD_SOURCE
            else {
                "trader.jobs",
                "trader.persistence.store",
                "trader.application.sidecar_intent_issuance",
            }
        )
        assert program_trader_imports == expected_program_imports, sorted(
            program_trader_imports
        )
        for banned in (
            ".env.local",
            "AUTO_POLYMARKET_DB_PATH",
            "from trader import",
            "from trader.application import",
            "from trader.persistence import",
        ):
            assert banned not in program, banned
    reader_tree = ast.parse(
        _V3_06A_V3_READER_CHILD_SOURCE, filename="<v3-06a-v3-reader>"
    )
    for node in ast.walk(reader_tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            assert name.split(".")[0] != "prefect", name


def test_v3_06a_shared_child_status_stage_allowlist_is_selectable() -> None:
    # Pure, runs everywhere: the shared 05F child-status formatter's
    # default sanitation allowlist stays exactly the frozen 05F stage
    # tuple — a known 05F stage renders by name with no argument
    # supplied — an explicitly supplied allowlist renders its own fixed
    # labels by name (the 06A scenario's executor calls pass the exact
    # mirrored 06A tuple, so the additive ``v3-store-setup`` boundary
    # renders), and any stage string outside the supplied tuple is
    # still replaced by the fixed ``unknown`` token, never rendered as
    # child-controlled text.
    default_status = _v3_05f_child_status(
        "executor", 1, {"stage": "materialization-complete"}
    )
    assert default_status == (
        "V3-05F child status: role=executor; returncode=1; "
        "payload=present; payload_stage=materialization-complete"
    )
    unknown_status = _v3_05f_child_status(
        "executor", 1, {"stage": "not-a-fixed-stage-label"}
    )
    assert unknown_status == (
        "V3-05F child status: role=executor; returncode=1; "
        "payload=present; payload_stage=unknown"
    )
    explicit_allowlist_status = _v3_05f_child_status(
        "executor",
        1,
        {"stage": "v3-store-setup"},
        allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS,
    )
    assert explicit_allowlist_status == (
        "V3-05F child status: role=executor; returncode=1; "
        "payload=present; "
        "payload_stage=v3-store-setup"
    )


def test_v3_06a_child_status_sanitizes_post_run_diagnostic() -> None:
    # Pure, runs everywhere: the 06A executor status appends the
    # collapsed post-run diagnostic only after strict closed-set
    # validation — a valid diagnostic renders fixed labels, bounded
    # decimal counts, state literals in fixed key order, and the safe
    # crash classification (closed-set category — template,
    # start-failure, allowlisted exception_* label, or the static
    # exception_unlisted category — plus at most three validated
    # base-10 exit codes and at most three strict-lowercase 64-hex
    # exception-class fingerprints), while an extra key, a
    # bool/negative/over-bound count, an unsafe state literal, an
    # over-length state list, an invalid crash category (including
    # unknown or misspelled exception labels), or a bool, out-of-range,
    # or over-length crash exit code each collapse back to the
    # unchanged sanitized base status, never echoing the rejected
    # child-controlled values. The fingerprint list's own fail-closed
    # validation is proven by the crash-class-hashes test below.
    base_status = _v3_06a_child_status(
        "executor", 1, {"stage": "v3-store-setup"}
    )
    counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 2,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    diagnostic = {
        "counts": counts,
        "flow_run_states": ["COMPLETED"],
        "task_run_states": ["COMPLETED", "FAILED"],
        "flow_crash_category": "process_exit",
        "flow_crash_exit_codes": [-11],
        "flow_crash_exception_class_hashes": [],
    }
    valid_status = _v3_06a_child_status(
        "executor",
        1,
        {"stage": "v3-store-setup", "post_run_diagnostic": diagnostic},
    )
    assert valid_status == (
        "V3-05F child status: role=executor; returncode=1; "
        "payload=present; payload_stage=v3-store-setup "
        "post_run_diagnostic counts flow=1 flow_run=1 task_run=2 "
        "deployment=1 deployment_schedule=1 "
        "flow_run_states=[COMPLETED] task_run_states=[COMPLETED,FAILED] "
        "flow_crash_category=process_exit flow_crash_exit_codes=[-11] "
        "flow_crash_exception_class_hashes=[]"
    )
    startup_diagnostic = {
        **diagnostic,
        "flow_crash_category": "runner_start_failure",
        "flow_crash_exit_codes": [],
    }
    startup_status = _v3_06a_child_status(
        "executor",
        1,
        {"stage": "v3-store-setup", "post_run_diagnostic": startup_diagnostic},
    )
    assert "flow_crash_category=runner_start_failure" in startup_status
    exception_diagnostic = {
        **diagnostic,
        "flow_crash_category": "exception_timeout_error",
        "flow_crash_exit_codes": [],
    }
    exception_status = _v3_06a_child_status(
        "executor",
        1,
        {"stage": "v3-store-setup", "post_run_diagnostic": exception_diagnostic},
    )
    assert (
        "flow_crash_category=exception_timeout_error "
        "flow_crash_exit_codes=[]" in exception_status
    )
    invalid_diagnostics = [
        {**diagnostic, "extra": ["COMPLETED"]},
        {**diagnostic, "counts": {**counts, "flow": True}},
        {**diagnostic, "counts": {**counts, "flow_run": -1}},
        {**diagnostic, "counts": {**counts, "task_run": 4}},
        {**diagnostic, "flow_run_states": ["COMPLETED", "not-a-state"]},
        {**diagnostic, "task_run_states": ["PENDING"] * 4},
        {**diagnostic, "flow_crash_category": "segfault"},
        {**diagnostic, "flow_crash_category": "exception_valueerror"},
        {**diagnostic, "flow_crash_category": "exception_OSError"},
        {**diagnostic, "flow_crash_category": "exception_oserror"},
        {**diagnostic, "flow_crash_exit_codes": [True]},
        {**diagnostic, "flow_crash_exit_codes": [256]},
        {**diagnostic, "flow_crash_exit_codes": [-129]},
        {**diagnostic, "flow_crash_exit_codes": [0] * 4},
    ]
    for invalid_diagnostic in invalid_diagnostics:
        invalid_status = _v3_06a_child_status(
            "executor",
            1,
            {"stage": "v3-store-setup", "post_run_diagnostic": invalid_diagnostic},
        )
        assert invalid_status == base_status


def test_v3_06a_flow_crash_exit_code_is_canonical() -> None:
    # Pure, runs everywhere: the 06A executor child's crash-code
    # parser accepts only the three exact canonical Prefect 3.8.8
    # templates for a non-zero exit — the runner's process
    # message `Flow run process exited with non-zero status code
    # {exit_code}.` with its exact trailing period and nothing
    # after, the worker's infrastructure message `Flow run
    # infrastructure exited with non-zero status code
    # {result.status_code}. {info.explanation}`, and the modular
    # runner's process message `Process exited with status code:
    # {exit_code}. {info.explanation}` — each of the latter two
    # with its exact ". " separator matched only at the four
    # bounded positions a canonical at-most-four-character (minus
    # sign included) code allows, with len() alone requiring the
    # one nonempty dynamic explanation — all three parsing one
    # canonical explicitly signed base-10 exit code in [-128,
    # 255] as the one process-exit integer outcome, while zero in
    # every rendering, padded/signed/non-ASCII digit drift (-0,
    # 00, 01, -01, +1, the Arabic-Indic digit one), any leading
    # text or whitespace drift inside any template, any trailing
    # text after the process message's period, a missing or
    # deformed separator, a separator past the bounded window (a
    # five-digit code), an empty explanation, and out-of-range
    # codes (-129, 256) each parse to None. The whole explanation
    # suffix — including dots, newlines, non-ASCII text, one long
    # arbitrary multi-sentence rendering, and template
    # lookalikes — is discarded unexamined, never scanned,
    # parsed, hashed, or echoed, so only the integer ever reaches
    # the caller. Only the single extracted _flow_crash_exit_code
    # function is compiled and executed, never the whole child
    # program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    function = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_flow_crash_exit_code"
    )
    ast.fix_missing_locations(function)
    namespace = {}
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    flow_crash_exit_code = namespace["_flow_crash_exit_code"]

    accepted = [
        ("Flow run process exited with non-zero status code -128.", -128),
        ("Flow run process exited with non-zero status code -11.", -11),
        ("Flow run process exited with non-zero status code -1.", -1),
        ("Flow run process exited with non-zero status code 1.", 1),
        ("Flow run process exited with non-zero status code 255.", 255),
        # The worker's infrastructure template parses to the same
        # canonical process-exit integer: the replay's known -11, an
        # unknown 137, both range edges, and explanation suffixes of
        # any shape — short, dotted, newline-bearing, non-ASCII, one
        # long arbitrary multi-sentence rendering, and template
        # lookalikes — discarded whole, with the separator checked
        # only inside the four-position bounded window.
        (
            "Flow run infrastructure exited with non-zero status code "
            "-128. stopped by a fatal signal",
            -128,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "-11. Segmentation fault (core dumped)",
            -11,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "1. Termination reason: Failed",
            1,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "137. An unknown execution error occurred",
            137,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "255. one",
            255,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "1. reason ١ with non-ASCII drift",
            1,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "1. first sentence. second sentence",
            1,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "1. reason\nwith a newline",
            1,
        ),
        (
            "Flow run infrastructure exited with non-zero status code "
            "1. Flow run process exited with non-zero status code 2.",
            1,
        ),
        # A long arbitrary explanation: many later ". " occurrences
        # sit far past the bounded window, so an unbounded scan of
        # the remainder would traverse all of them — only the four
        # bounded positions are ever checked, and the suffix is
        # never scanned, hashed, or returned.
        (
            "Flow run infrastructure exited with non-zero status code "
            "137. An unknown execution error occurred. The "
            "infrastructure provider rendered one long arbitrary "
            "explanation after the code. It carries further "
            "sentences. an Arabic-Indic digit ١. and a trailing "
            "template lookalike. Flow run infrastructure exited "
            "with non-zero status code 1. plus one more sentence",
            137,
        ),
        # The modular runner's process template parses to the same
        # canonical process-exit integer under the same bounded
        # separator and nonempty-explanation discipline: the
        # replay's known -11, an unknown 137, both range edges, and
        # the same explanation-suffix shapes — each discarded whole,
        # with the separator checked only inside the four-position
        # bounded window.
        (
            "Process exited with status code: -128. stopped by a fatal signal",
            -128,
        ),
        (
            "Process exited with status code: -11. "
            "Segmentation fault (core dumped)",
            -11,
        ),
        (
            "Process exited with status code: 1. Termination reason: Failed",
            1,
        ),
        (
            "Process exited with status code: 137. "
            "An unknown execution error occurred",
            137,
        ),
        ("Process exited with status code: 255. one", 255),
        (
            "Process exited with status code: 1. reason ١ with non-ASCII drift",
            1,
        ),
        (
            "Process exited with status code: 1. first sentence. second sentence",
            1,
        ),
        ("Process exited with status code: 1. reason\nwith a newline", 1),
        (
            "Process exited with status code: 1. Flow run process exited "
            "with non-zero status code 2.",
            1,
        ),
        # A long arbitrary explanation: exactly as above, every later
        # ". " occurrence sits far past the bounded window, so only
        # the four bounded positions are ever checked, and the
        # suffix is never scanned, hashed, or returned.
        (
            "Process exited with status code: 137. An unknown execution "
            "error occurred. The modular runner rendered one long "
            "arbitrary explanation after the code. It carries further "
            "sentences. an Arabic-Indic digit ١. and a trailing template "
            "lookalike. Process exited with status code: 1. plus one "
            "more sentence",
            137,
        ),
    ]
    for message, exit_code in accepted:
        assert flow_crash_exit_code(message) == exit_code

    rejected = [
        "Flow run process exited with non-zero status code 0.",
        "Flow run process exited with non-zero status code -0.",
        "Flow run process exited with non-zero status code 00.",
        "Flow run process exited with non-zero status code 01.",
        "Flow run process exited with non-zero status code -01.",
        "Flow run process exited with non-zero status code +1.",
        "Flow run process exited with non-zero status code ١.",
        "Before: Flow run process exited with non-zero status code 1.",
        "Flow run process exited with non-zero status code 1. After",
        "Flow run process  exited with non-zero status code 1.",
        "Flow run process exited with non-zero status code -129.",
        "Flow run process exited with non-zero status code 256.",
        # The process template still demands its exact trailing
        # period with nothing after; the infrastructure suffix shape
        # never relaxes it.
        "Flow run process exited with non-zero status code 1. x",
        # The infrastructure template demands its exact prefix ...
        "Flow run infrastructure exited with non-zero status code ",
        "Before: Flow run infrastructure exited with non-zero status "
        "code 1. x",
        "Flow run infrastructure  exited with non-zero status code 1. x",
        "Flow run infrastructure exited with non zero status code 1. x",
        "flow run infrastructure exited with non-zero status code 1. x",
        # ... its exact ". " separator ...
        "Flow run infrastructure exited with non-zero status code 1.",
        "Flow run infrastructure exited with non-zero status code 1.x",
        "Flow run infrastructure exited with non-zero status code 1, x",
        "Flow run infrastructure exited with non-zero status code 1 . x",
        # ... a nonempty explanation ...
        "Flow run infrastructure exited with non-zero status code 1. ",
        # ... and the same canonical integer discipline.
        "Flow run infrastructure exited with non-zero status code 0. x",
        "Flow run infrastructure exited with non-zero status code -0. x",
        "Flow run infrastructure exited with non-zero status code 00. x",
        "Flow run infrastructure exited with non-zero status code 01. x",
        "Flow run infrastructure exited with non-zero status code -01. x",
        "Flow run infrastructure exited with non-zero status code +1. x",
        "Flow run infrastructure exited with non-zero status code ١. x",
        "Flow run infrastructure exited with non-zero status code -129. x",
        "Flow run infrastructure exited with non-zero status code 256. x",
        # A five-digit code puts the separator past the four
        # bounded positions, so it is not matched at all.
        "Flow run infrastructure exited with non-zero status code 12345. x",
        # The modular process template demands its exact prefix ...
        "Process exited with status code: ",
        "Before: Process exited with status code: 1. x",
        "Process exited with status code:1. x",
        "Process exited with status code 1. x",
        "process exited with status code: 1. x",
        # ... its exact ". " separator ...
        "Process exited with status code: 1.",
        "Process exited with status code: 1.x",
        "Process exited with status code: 1, x",
        "Process exited with status code: 1 . x",
        # ... a nonempty explanation ...
        "Process exited with status code: 1. ",
        # ... and the same canonical integer discipline.
        "Process exited with status code: 0. x",
        "Process exited with status code: -0. x",
        "Process exited with status code: 00. x",
        "Process exited with status code: 01. x",
        "Process exited with status code: -01. x",
        "Process exited with status code: +1. x",
        "Process exited with status code: ١. x",
        "Process exited with status code: -129. x",
        "Process exited with status code: 256. x",
        # A five-digit code puts the separator past the four
        # bounded positions here too, so it is not matched at all.
        "Process exited with status code: 12345. x",
    ]
    for message in rejected:
        assert flow_crash_exit_code(message) is None


def test_v3_06a_flow_crash_start_failure_template_is_canonical() -> None:
    # Pure, runs everywhere: recognize only the two pinned Prefect
    # 3.8.8 fixed start-failure prefixes — the runner's
    # process-start prefix with its exact newline, and the modular
    # runner's could-not-start prefix — each demanding one nonempty
    # dynamic suffix character, and discard all dynamic exception
    # text without parsing or returning it.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    function = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_flow_crash_start_failure"
    )
    ast.fix_missing_locations(function)
    namespace = {}
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    is_start_failure = namespace["_flow_crash_start_failure"]
    assert is_start_failure("Flow run process could not be started:\nOSError()")
    assert is_start_failure(
        "Flow run process could not be started:\nRuntimeError('x')"
    )
    # The modular runner's could-not-start template joins the
    # pinned process-start template: exact fixed prefix, nonempty
    # dynamic exception suffix — newline-bearing, non-ASCII,
    # dotted, and template-lookalike alike — discarded unexamined.
    assert is_start_failure("Flow run could not start: OSError()")
    assert is_start_failure("Flow run could not start: RuntimeError('x')")
    assert is_start_failure("Flow run could not start: multi\nline ١ reason. more")
    assert is_start_failure(
        "Flow run could not start: Flow run process could not be "
        "started:\nOSError()"
    )
    for message in (
        "Flow run process could not be started:",
        "Flow run process could not be started: OSError()",
        "Before: Flow run process could not be started:\nOSError()",
        "Flow run process could not be started: \nOSError()",
        "flow run process could not be started:\nOSError()",
        # The modular template demands its exact prefix and one
        # nonempty suffix character.
        "Flow run could not start:",
        "Flow run could not start: ",
        "Before: Flow run could not start: OSError()",
        "Flow run could not start OSError()",
        "Flow run could not  start: OSError()",
        "flow run could not start: OSError()",
        None,
    ):
        assert not is_start_failure(message)


def test_v3_06a_flow_crash_fixed_message_template_is_canonical() -> None:
    # Pure, runs everywhere: the 06A executor child's fixed-message
    # parser recognizes exactly six source-verified Prefect 3.8.8
    # crashed-state message shapes and nothing else — the four exact
    # no-suffix branches of exception_to_crashed_state (runtime
    # cancellation, interrupt signal, termination signal, and the
    # Python system exit call) mapped one-to-one to their fixed static
    # labels, and the two pinned httpx transport templates (the fixed
    # server-contact prefix followed by one nonempty dynamic suffix,
    # and the exact Request-to-url shape with its required
    # ``" failed: "`` separator, nonempty url, nonempty dynamic
    # suffix, and trailing period) both collapsed to the one static
    # exception_server_contact label. Only fixed labels are ever
    # returned — the url and the entire dynamic suffix are discarded,
    # never parsed, hashed, or echoed — while any drift (leading or
    # trailing text around a fixed message, a dropped period, prefix
    # or case drift, an empty suffix, a missing separator, an empty
    # url, a dropped trailing period, or a non-string) yields None.
    # Only the single extracted _flow_crash_fixed_message_label
    # function is compiled and executed, never the whole child
    # program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    function = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_flow_crash_fixed_message_label"
    )
    ast.fix_missing_locations(function)
    namespace = {}
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    fixed_message_label = namespace["_flow_crash_fixed_message_label"]

    accepted = [
        (
            "Execution was cancelled by the runtime environment.",
            "exception_runtime_cancelled",
        ),
        (
            "Execution was aborted by an interrupt signal.",
            "exception_interrupt_signal",
        ),
        (
            "Execution was aborted by a termination signal.",
            "exception_termination_signal",
        ),
        (
            "Execution was aborted by Python system exit call.",
            "exception_system_exit",
        ),
        (
            "Request failed while attempting to contact the server: "
            "[Errno 111] Connection refused",
            "exception_server_contact",
        ),
        (
            "Request failed while attempting to contact the server: "
            "Traceback (most recent call last):\n  omitted\nConnectError",
            "exception_server_contact",
        ),
        (
            "Request to http://127.0.0.1:4200/api/health failed: "
            "ReadTimeout: timed out.",
            "exception_server_contact",
        ),
        (
            "Request to http://127.0.0.1:4200/api/flows/run/uuid "
            "failed: ConnectError: all connection attempts failed.",
            "exception_server_contact",
        ),
    ]
    for message, outcome in accepted:
        assert fixed_message_label(message) == outcome

    rejected = [
        None,
        # Fixed-message drift: leading text, trailing text, a dropped
        # period, doubled-space drift, and case drift.
        "Before: Execution was cancelled by the runtime environment.",
        "Execution was cancelled by the runtime environment. After",
        "Execution was cancelled by the runtime environment",
        "Execution was cancelled by  the runtime environment.",
        "execution was aborted by an interrupt signal.",
        "Execution was aborted by an interrupt signal",
        # Server-contact prefix drift and an empty suffix.
        "Request failed while attempting to contact  the server: x",
        "Request failed while attempting to contact the server:",
        "Request failed while attempting to contact the server: ",
        "Before: Request failed while attempting to contact the server: x",
        # Request-to shape drift: an empty url, an empty suffix, a
        # missing separator, no period at all, and leading text.
        "Request to  failed: x.",
        "Request to u failed: .",
        "Request to ufailed: x.",
        "Request to http://127.0.0.1:4200/api/health",
        "Request to u failed: x",
        "Before: Request to u failed: x.",
    ]
    for message in rejected:
        assert fixed_message_label(message) is None


def test_v3_06a_flow_crash_exception_template_is_canonical() -> None:
    # Pure, runs everywhere: the 06A executor child's generic-crash
    # parser accepts only the exact pinned Prefect 3.8.8 template —
    # fixed prefix, one of the eight allowlisted exception classes,
    # and the ": " separator — mapping the class to its fixed static
    # label (never a fingerprint) while discarding the entire dynamic
    # suffix (which may be empty, since several of these classes
    # stringify to the empty string, and may itself contain more
    # class-shaped text). Prefix drift, a missing or deformed
    # separator, and a non-string each parse to (None, None); an
    # unlisted but well-formed class — including the unknown-class and
    # case-drift cases this test formerly rejected — now parses to the
    # static exception_unlisted category plus its identifier
    # fingerprint, covered by the unlisted-class test below. Only the
    # single extracted _flow_crash_exception_label function is
    # compiled and executed, never the whole child program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    function = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_flow_crash_exception_label"
    )
    ast.fix_missing_locations(function)
    namespace = {"hashlib": hashlib}
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    exception_label = namespace["_flow_crash_exception_label"]

    prefix = "Execution was interrupted by an unexpected exception: "
    accepted = [
        (
            prefix + "OSError: [Errno 2] No such file",
            ("exception_os_error", None),
        ),
        (prefix + "TimeoutError: ", ("exception_timeout_error", None)),
        (
            prefix + "RuntimeError: OSError: nested",
            ("exception_runtime_error", None),
        ),
        (
            prefix + "ConnectionError: [Errno 111] refused\nretry",
            ("exception_connection_error", None),
        ),
        (
            prefix + "CancelledError: cancelled",
            ("exception_cancelled_error", None),
        ),
        (
            prefix + "KeyboardInterrupt: ",
            ("exception_keyboard_interrupt", None),
        ),
        (prefix + "MemoryError: ", ("exception_memory_error", None)),
        (
            prefix + "RecursionError: maximum recursion depth exceeded",
            ("exception_recursion_error", None),
        ),
        (prefix + "OSError: tail After", ("exception_os_error", None)),
    ]
    for message, outcome in accepted:
        assert exception_label(message) == outcome

    rejected = [
        "",
        "Execution was interrupted by an unexpected exception:",
        "Execution was interrupted by an unexpected exception: OSError",
        "Execution was interrupted by an unexpected exception: OSError:",
        "Execution was interrupted by an unexpected exception:  OSError: x",
        "Execution was interrupted by  an unexpected exception: OSError: x",
        "Before: "
        + "Execution was interrupted by an unexpected exception: OSError: x",
        None,
    ]
    for message in rejected:
        assert exception_label(message) == (None, None)


def test_v3_06a_flow_crash_classification_preserves_labels() -> None:
    # Pure, runs everywhere: the classification aggregation keeps every
    # prior closed-set label unchanged — a uniform process-exit
    # selection still returns process_exit with its validated exit
    # codes, a uniform start-failure selection still returns
    # runner_start_failure, a fully unmatched selection still returns
    # other_crash, and any partial match still returns mixed — while a
    # selection uniform in one allowlisted exception class now returns
    # that class's fixed exception_* label with no exit codes, mixed
    # exception classes and exception-plus-template selections return
    # mixed, and a non-string message still returns unavailable. The
    # worker's infrastructure-exited template now feeds the same
    # process-exit branch: a uniform infrastructure selection, or one
    # mixing infrastructure rows with process rows, is the one uniform
    # process_exit outcome carrying only the integer codes — the
    # dynamic explanation suffix never reaches the classification.
    # The modular runner's process-exit and could-not-start templates
    # feed those same two branches the same way — uniform or mixed
    # with the prior runner templates, still the one process_exit or
    # runner_start_failure outcome — while a deformed modular message
    # (an empty explanation or suffix) matches nothing and drops to
    # other_crash.
    # Each result now also carries the (here always empty for these
    # prior cases) unlisted-class fingerprint list; its collection is
    # proven by the unlisted-hashes test below. The read-only
    # connection is an in-memory fake; only the five extracted crash
    # functions are compiled and executed, never the whole child
    # program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    names = (
        "_flow_crash_exit_code",
        "_flow_crash_start_failure",
        "_flow_crash_fixed_message_label",
        "_flow_crash_exception_label",
        "_flow_crash_classification",
    )
    nodes = [
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    for node in nodes:
        ast.fix_missing_locations(node)
    namespace = {"hashlib": hashlib}
    exec(
        compile(
            ast.Module(body=nodes, type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    classification = namespace["_flow_crash_classification"]

    class _FakeConnection:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, sql):
            return self

        def fetchall(self):
            return self._rows

        def close(self):
            pass

    exit_message = "Flow run process exited with non-zero status code -11."
    other_exit_message = "Flow run process exited with non-zero status code 1."
    infrastructure_message = (
        "Flow run infrastructure exited with non-zero status code -11. "
        "dynamic reason with ١ drift and dots. more"
    )
    other_infrastructure_message = (
        "Flow run infrastructure exited with non-zero status code 1. "
        "Flow run process exited with non-zero status code 2."
    )
    modular_exit_message = (
        "Process exited with status code: -11. "
        "dynamic reason with ١ drift and dots. more"
    )
    other_modular_exit_message = (
        "Process exited with status code: 1. "
        "Flow run process exited with non-zero status code 2."
    )
    start_message = "Flow run process could not be started:\nOSError()"
    other_start_message = (
        "Flow run process could not be started:\nRuntimeError('x')"
    )
    modular_start_message = "Flow run could not start: OSError()"
    other_modular_start_message = "Flow run could not start: RuntimeError('x')"
    os_message = (
        "Execution was interrupted by an unexpected exception: "
        "OSError: [Errno 2] missing"
    )
    timeout_message = (
        "Execution was interrupted by an unexpected exception: "
        "TimeoutError: timed out"
    )
    unknown_message = "Execution was interrupted by something else entirely."
    cases = [
        ([], ("none", [], [])),
        (
            [(exit_message,), (other_exit_message,)],
            ("process_exit", [-11, 1], []),
        ),
        # The worker's infrastructure template joins the process
        # template as the same canonical process_exit integer; the
        # dynamic explanation — even template lookalikes — never
        # reaches the classification or its exit codes.
        (
            [
                (infrastructure_message,),
                (other_infrastructure_message,),
            ],
            ("process_exit", [-11, 1], []),
        ),
        (
            [(exit_message,), (other_infrastructure_message,)],
            ("process_exit", [-11, 1], []),
        ),
        # The modular runner's process template joins the prior
        # process and infrastructure templates as the same canonical
        # process_exit integer; the dynamic explanation — even
        # template lookalikes — never reaches the classification or
        # its exit codes.
        (
            [
                (modular_exit_message,),
                (other_modular_exit_message,),
            ],
            ("process_exit", [-11, 1], []),
        ),
        (
            [(modular_exit_message,), (other_infrastructure_message,)],
            ("process_exit", [-11, 1], []),
        ),
        # The modular could-not-start template joins the pinned
        # process-start template as the same runner_start_failure.
        (
            [(modular_start_message,), (other_modular_start_message,)],
            ("runner_start_failure", [], []),
        ),
        (
            [(start_message,), (modular_start_message,)],
            ("runner_start_failure", [], []),
        ),
        (
            [(modular_exit_message,), (modular_start_message,)],
            ("mixed", [-11], []),
        ),
        # A deformed modular message — an empty explanation or an
        # empty dynamic suffix — matches no template at all and drops
        # to other_crash.
        ([("Process exited with status code: 1. ",)], ("other_crash", [], [])),
        ([("Flow run could not start: ",)], ("other_crash", [], [])),
        (
            [(start_message,), (other_start_message,)],
            ("runner_start_failure", [], []),
        ),
        (
            [(unknown_message,), ("also not a template",)],
            ("other_crash", [], []),
        ),
        ([(exit_message,), (start_message,)], ("mixed", [-11], [])),
        ([(exit_message,), (unknown_message,)], ("mixed", [-11], [])),
        ([(start_message,), (unknown_message,)], ("mixed", [], [])),
        (
            [(os_message,), (os_message,)],
            ("exception_os_error", [], []),
        ),
        ([(os_message,), (timeout_message,)], ("mixed", [], [])),
        ([(os_message,), (unknown_message,)], ("mixed", [], [])),
        ([(timeout_message,), (exit_message,)], ("mixed", [-11], [])),
        ([(None,)], ("unavailable", [], [])),
    ]
    for rows, expected in cases:
        namespace["_connect_read_only"] = lambda: _FakeConnection(rows)
        assert classification() == expected


def test_v3_06a_flow_crash_classification_preserves_fixed_message_labels() -> None:
    # Pure, runs everywhere: with the fixed-message branch wired
    # between the runner templates and the generic parser, every prior
    # closed-set label keeps its exact meaning — process_exit,
    # runner_start_failure, an allowlisted exception class, and a
    # fully unmatched selection still classify exactly as before —
    # while a selection uniform in one fixed crashed-state message
    # returns that message's fixed label with no exit codes and no
    # fingerprints, the two httpx server-contact templates share the
    # one static exception_server_contact label so a pair of different
    # templates stays uniform, and fixed-template rows mixed with
    # generic-exception, unlisted-class, runner-template, or unmatched
    # rows return mixed — a fixed label never contributes a
    # fingerprint and an unlisted row mixed in still does. The
    # read-only connection is an in-memory fake; only the five
    # extracted crash functions are compiled and executed, never the
    # whole child program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    names = (
        "_flow_crash_exit_code",
        "_flow_crash_start_failure",
        "_flow_crash_fixed_message_label",
        "_flow_crash_exception_label",
        "_flow_crash_classification",
    )
    nodes = [
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    for node in nodes:
        ast.fix_missing_locations(node)
    namespace = {"hashlib": hashlib}
    exec(
        compile(
            ast.Module(body=nodes, type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    classification = namespace["_flow_crash_classification"]

    class _FakeConnection:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, sql):
            return self

        def fetchall(self):
            return self._rows

        def close(self):
            pass

    def digest(name):
        return hashlib.sha256(name.encode("ascii")).hexdigest()

    exit_message = "Flow run process exited with non-zero status code -11."
    start_message = "Flow run process could not be started:\nOSError()"
    cancel_message = "Execution was cancelled by the runtime environment."
    system_exit_message = "Execution was aborted by Python system exit call."
    contact_prefix_message = (
        "Request failed while attempting to contact the server: "
        "[Errno 111] Connection refused"
    )
    request_to_message = (
        "Request to http://127.0.0.1:4200/api/health failed: "
        "ReadTimeout: timed out."
    )
    os_message = (
        "Execution was interrupted by an unexpected exception: "
        "OSError: [Errno 2] missing"
    )
    unlisted_message = (
        "Execution was interrupted by an unexpected exception: "
        "ValueError: unique-suffix"
    )
    unknown_message = "Execution was interrupted by something else entirely."
    cases = [
        # Prior labels keep their exact meaning with the new branch
        # wired in ahead of the generic parser.
        ([(exit_message,)], ("process_exit", [-11], [])),
        ([(start_message,)], ("runner_start_failure", [], [])),
        ([(os_message,)], ("exception_os_error", [], [])),
        ([(unknown_message,), ("also not a template",)], ("other_crash", [], [])),
        # A uniform fixed crashed-state message is its fixed label.
        ([(cancel_message,)], ("exception_runtime_cancelled", [], [])),
        (
            [(system_exit_message,), (system_exit_message,)],
            ("exception_system_exit", [], []),
        ),
        # Both httpx templates share the one server-contact label, so
        # a pair of different templates stays uniform.
        (
            [(contact_prefix_message,), (request_to_message,)],
            ("exception_server_contact", [], []),
        ),
        # Fixed rows mixed with any other kind return mixed; a fixed
        # label never contributes a fingerprint and an unlisted row
        # mixed in still does.
        ([(cancel_message,), (os_message,)], ("mixed", [], [])),
        ([(request_to_message,), (exit_message,)], ("mixed", [-11], [])),
        (
            [(cancel_message,), (unlisted_message,)],
            ("mixed", [], [digest("ValueError")]),
        ),
        ([(cancel_message,), (unknown_message,)], ("mixed", [], [])),
        ([(cancel_message,), (system_exit_message,)], ("mixed", [], [])),
    ]
    for rows, expected in cases:
        namespace["_connect_read_only"] = lambda: _FakeConnection(rows)
        assert classification() == expected


def test_v3_06a_flow_crash_exception_unlisted_class_is_fingerprinted() -> None:
    # Pure, runs everywhere: the extended generic-template parser keeps
    # the eight static allowlisted labels — an allowlisted class still
    # returns its fixed label and never a fingerprint — and adds
    # exactly one more closed-set outcome: the fixed prefix followed by
    # a syntactically valid ASCII Python exception-class identifier
    # that is not one of the eight allowlisted names, then the exact
    # ``": "`` separator, parses to the static ``exception_unlisted``
    # category plus the SHA-256 fingerprint of ONLY that identifier —
    # never the identifier itself, never the dynamic suffix after the
    # separator (which may itself carry class-shaped lookalikes that
    # must not be fingerprinted). Malformed headers — a missing or
    # deformed separator, empty or non-identifier class text, a
    # digit-leading fragment, non-ASCII drift, an oversized
    # identifier-like token (longer than 128 ASCII identifier
    # characters), leading-space or prefix drift, and a non-string —
    # still parse to (None, None). Only the
    # single extracted _flow_crash_exception_label function is compiled
    # and executed, never the whole child program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    function = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_flow_crash_exception_label"
    )
    ast.fix_missing_locations(function)
    namespace = {"hashlib": hashlib}
    exec(
        compile(
            ast.Module(body=[function], type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    exception_label = namespace["_flow_crash_exception_label"]

    def digest(name):
        return hashlib.sha256(name.encode("ascii")).hexdigest()

    prefix = "Execution was interrupted by an unexpected exception: "
    accepted = [
        # The eight static labels keep their exact prior meaning; an
        # allowlisted class never contributes a fingerprint.
        (prefix + "OSError: [Errno 2] x", ("exception_os_error", None)),
        (
            prefix + "KeyboardInterrupt: ",
            ("exception_keyboard_interrupt", None),
        ),
        # An unlisted but syntactically valid class identifier
        # fingerprints: unknown class, allowlist lookalike, case drift,
        # leading underscore, embedded digit, and an empty suffix.
        (
            prefix + "ValueError: unique-suffix",
            ("exception_unlisted", digest("ValueError")),
        ),
        (
            prefix + "ArbitraryChildError: boom",
            ("exception_unlisted", digest("ArbitraryChildError")),
        ),
        (
            prefix + "OSError2: x",
            ("exception_unlisted", digest("OSError2")),
        ),
        (
            prefix + "oserror: x",
            ("exception_unlisted", digest("oserror")),
        ),
        (
            prefix + "_PrivateError: ",
            ("exception_unlisted", digest("_PrivateError")),
        ),
        (
            prefix + "E2: boom",
            ("exception_unlisted", digest("E2")),
        ),
        # The identifier token is accepted up to exactly 128 ASCII
        # identifier characters ...
        (
            prefix + "V" * 128 + ": tail",
            ("exception_unlisted", digest("V" * 128)),
        ),
        # A class-shaped lookalike in the dynamic suffix never
        # fingerprints; only the identifier immediately before the
        # first separator does.
        (
            prefix + "ValueError: KeyError: nested",
            ("exception_unlisted", digest("ValueError")),
        ),
        (
            prefix + "TimeoutError: ValueError: tail",
            ("exception_timeout_error", None),
        ),
    ]
    for message, outcome in accepted:
        assert exception_label(message) == outcome
    assert digest("ValueError") != digest("KeyError")

    rejected = [
        "",
        "Execution was interrupted by an unexpected exception:",
        "Execution was interrupted by an unexpected exception: ValueError",
        "Execution was interrupted by an unexpected exception: ValueError:",
        "Execution was interrupted by an unexpected exception: ValueError:x",
        "Execution was interrupted by an unexpected exception: OSError",
        "Execution was interrupted by an unexpected exception: OSError:",
        "Execution was interrupted by an unexpected exception: not a class: x",
        "Execution was interrupted by an unexpected exception: 2Bad: x",
        "Execution was interrupted by an unexpected exception:  ValueError: x",
        "Execution was interrupted by an unexpected exception: ValueErrör: x",
        # ... but an identifier-like run of 129 or more characters is
        # an oversized non-canonical token and is malformed.
        prefix + "V" * 129 + ": tail",
        prefix + "V" * 128 + "1: tail",
        "Execution was interrupted by  an unexpected exception: ValueError: x",
        "Before: " + prefix + "ValueError: unique-suffix",
        None,
    ]
    for message in rejected:
        assert exception_label(message) == (None, None)


def test_v3_06a_flow_crash_classification_collects_unlisted_hashes() -> None:
    # Pure, runs everywhere: the classification aggregation carries the
    # new bounded fingerprint list — a selection uniform in one
    # unlisted class returns exception_unlisted with that class's
    # SHA-256 identifier fingerprint (repeated once per row, never
    # deduplicated, at most three), mixed selections still return
    # mixed while reporting any unlisted fingerprints collected along
    # the way, and allowlisted classes and the pinned runner templates
    # never contribute fingerprints. The read-only connection is an
    # in-memory fake; only the four extracted crash functions are
    # compiled and executed, never the whole child program.
    import ast

    module = ast.parse(_V3_06A_EXECUTOR_CHILD_SOURCE)
    names = (
        "_flow_crash_exit_code",
        "_flow_crash_start_failure",
        "_flow_crash_fixed_message_label",
        "_flow_crash_exception_label",
        "_flow_crash_classification",
    )
    nodes = [
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    for node in nodes:
        ast.fix_missing_locations(node)
    namespace = {"hashlib": hashlib}
    exec(
        compile(
            ast.Module(body=nodes, type_ignores=[]),
            "<v3-06a-executor-child>",
            "exec",
        ),
        namespace,
    )
    classification = namespace["_flow_crash_classification"]

    class _FakeConnection:
        def __init__(self, rows):
            self._rows = rows

        def execute(self, sql):
            return self

        def fetchall(self):
            return self._rows

        def close(self):
            pass

    def digest(name):
        return hashlib.sha256(name.encode("ascii")).hexdigest()

    exit_message = "Flow run process exited with non-zero status code -11."
    os_message = (
        "Execution was interrupted by an unexpected exception: "
        "OSError: [Errno 2] missing"
    )
    unlisted_message = (
        "Execution was interrupted by an unexpected exception: "
        "ValueError: unique-suffix"
    )
    other_unlisted_message = (
        "Execution was interrupted by an unexpected exception: "
        "KeyError: another-suffix"
    )
    unknown_message = "Execution was interrupted by something else entirely."
    cases = [
        (
            [(unlisted_message,)],
            ("exception_unlisted", [], [digest("ValueError")]),
        ),
        (
            [(unlisted_message,), (unlisted_message,)],
            ("exception_unlisted", [], [digest("ValueError")] * 2),
        ),
        # Two DIFFERENT unlisted classes share the one static
        # exception_unlisted category, so the label-equality
        # aggregation stays uniform and carries both fingerprints.
        (
            [(unlisted_message,), (other_unlisted_message,)],
            ("exception_unlisted", [], [digest("ValueError"), digest("KeyError")]),
        ),
        (
            [(unlisted_message,), (os_message,)],
            ("mixed", [], [digest("ValueError")]),
        ),
        (
            [(unlisted_message,), (exit_message,)],
            ("mixed", [-11], [digest("ValueError")]),
        ),
        (
            [(unlisted_message,), (unknown_message,)],
            ("mixed", [], [digest("ValueError")]),
        ),
        ([(os_message,), (os_message,)], ("exception_os_error", [], [])),
        ([(exit_message,)], ("process_exit", [-11], [])),
    ]
    for rows, expected in cases:
        namespace["_connect_read_only"] = lambda: _FakeConnection(rows)
        assert classification() == expected


def test_v3_06a_child_status_sanitizes_crash_class_hashes() -> None:
    # Pure, runs everywhere: the collapsed post-run diagnostic carries
    # flow_crash_exception_class_hashes — at most three strings, each
    # exactly 64 strict lowercase hex characters (SHA-256 fingerprints
    # of unlisted exception-class identifiers only) — rendered
    # comma-joined after the exit codes and never carrying the raw
    # class identifier or dynamic suffix, while a missing list, a
    # non-list, an over-length list, or a non-string, wrong-length,
    # non-hex, or non-lowercase item each collapse back to the
    # unchanged sanitized base status. The category/hash pairing is
    # enforced fail-closed too: exception_unlisted without at least
    # one fingerprint, and process_exit or other_crash carrying one,
    # each collapse to the base status.
    base_status = _v3_06a_child_status(
        "executor", 1, {"stage": "v3-store-setup"}
    )
    counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 2,
        "deployment": 1,
        "deployment_schedule": 1,
    }

    def diagnostic_with_hashes(hashes):
        return {
            "counts": counts,
            "flow_run_states": ["COMPLETED"],
            "task_run_states": ["COMPLETED", "FAILED"],
            "flow_crash_category": "exception_unlisted",
            "flow_crash_exit_codes": [],
            "flow_crash_exception_class_hashes": hashes,
        }

    value_error_digest = hashlib.sha256(b"ValueError").hexdigest()
    key_error_digest = hashlib.sha256(b"KeyError").hexdigest()
    unlisted_status = _v3_06a_child_status(
        "executor",
        1,
        {
            "stage": "v3-store-setup",
            "post_run_diagnostic": diagnostic_with_hashes([value_error_digest]),
        },
    )
    assert (
        "flow_crash_category=exception_unlisted flow_crash_exit_codes=[] "
        "flow_crash_exception_class_hashes=[" + value_error_digest + "]"
        in unlisted_status
    )
    # Only the fingerprint renders: it summarizes a crash message
    # shaped like the pinned generic template with an unlisted class,
    # and neither that raw class identifier nor the dynamic suffix of
    # that message ever reaches the rendered status.
    assert "ValueError" not in unlisted_status
    assert "unique-dynamic-suffix" not in unlisted_status
    bounded_status = _v3_06a_child_status(
        "executor",
        1,
        {
            "stage": "v3-store-setup",
            "post_run_diagnostic": diagnostic_with_hashes(
                [value_error_digest, key_error_digest, key_error_digest]
            ),
        },
    )
    assert (
        "flow_crash_exception_class_hashes=["
        + value_error_digest
        + ","
        + key_error_digest
        + ","
        + key_error_digest
        + "]" in bounded_status
    )
    mixed_status = _v3_06a_child_status(
        "executor",
        1,
        {
            "stage": "v3-store-setup",
            "post_run_diagnostic": {
                **diagnostic_with_hashes([value_error_digest]),
                "flow_crash_category": "mixed",
                "flow_crash_exit_codes": [-11],
            },
        },
    )
    assert (
        "flow_crash_category=mixed flow_crash_exit_codes=[-11]" in mixed_status
    )
    missing_hash_list = {
        key: value
        for key, value in diagnostic_with_hashes([]).items()
        if key != "flow_crash_exception_class_hashes"
    }
    invalid_hash_payloads = [
        missing_hash_list,
        diagnostic_with_hashes("not-a-list"),
        diagnostic_with_hashes(None),
        diagnostic_with_hashes({"0": 1}),
        diagnostic_with_hashes([value_error_digest] * 4),
        diagnostic_with_hashes([42]),
        diagnostic_with_hashes([True]),
        diagnostic_with_hashes([value_error_digest.encode("ascii")]),
        diagnostic_with_hashes(["0" * 63]),
        diagnostic_with_hashes(["0" * 65]),
        diagnostic_with_hashes(["A" + value_error_digest[1:]]),
        diagnostic_with_hashes(["0" * 63 + "g"]),
        diagnostic_with_hashes([value_error_digest, ""]),
        # Semantic pairing: the uniform unlisted category requires at
        # least one fingerprint, and neither process_exit nor
        # other_crash may ever carry one.
        diagnostic_with_hashes([]),
        {
            **diagnostic_with_hashes([value_error_digest]),
            "flow_crash_category": "process_exit",
            "flow_crash_exit_codes": [-11],
        },
        {
            **diagnostic_with_hashes([value_error_digest]),
            "flow_crash_category": "other_crash",
        },
    ]
    for invalid_diagnostic in invalid_hash_payloads:
        invalid_status = _v3_06a_child_status(
            "executor",
            1,
            {"stage": "v3-store-setup", "post_run_diagnostic": invalid_diagnostic},
        )
        assert invalid_status == base_status


def test_v3_06a_child_status_renders_fixed_message_labels() -> None:
    # Pure, runs everywhere: the collapsed post-run diagnostic renders
    # the five fixed-message categories — the four exact Prefect 3.8.8
    # crashed-state labels and the one static httpx server-contact
    # label — through the same closed-set validation as every prior
    # label, always with empty exit-code and fingerprint lists. The
    # rendered status carries only the fixed label: neither the url
    # nor any dynamic suffix text of a summarized server-contact
    # crash message, nor any wording of a summarized fixed
    # crashed-state message, ever reaches it. Drifted lookalike
    # categories stay outside the closed set, and the fail-closed
    # category/hash pairing rejects a fixed-message label carrying a
    # fingerprint — each collapses back to the unchanged sanitized
    # base status.
    base_status = _v3_06a_child_status(
        "executor", 1, {"stage": "v3-store-setup"}
    )
    counts = {
        "flow": 1,
        "flow_run": 1,
        "task_run": 2,
        "deployment": 1,
        "deployment_schedule": 1,
    }

    def diagnostic_with_category(category):
        return {
            "counts": counts,
            "flow_run_states": ["COMPLETED"],
            "task_run_states": ["COMPLETED", "FAILED"],
            "flow_crash_category": category,
            "flow_crash_exit_codes": [],
            "flow_crash_exception_class_hashes": [],
        }

    contact_status = _v3_06a_child_status(
        "executor",
        1,
        {
            "stage": "v3-store-setup",
            "post_run_diagnostic": diagnostic_with_category(
                "exception_server_contact"
            ),
        },
    )
    assert (
        "flow_crash_category=exception_server_contact "
        "flow_crash_exit_codes=[] "
        "flow_crash_exception_class_hashes=[]" in contact_status
    )
    # The label summarizes crash messages shaped like the pinned httpx
    # templates; neither their urls nor any dynamic suffix text ever
    # reaches the rendered status.
    assert "127.0.0.1" not in contact_status
    assert "failed:" not in contact_status
    assert "ReadTimeout" not in contact_status
    assert "Connection refused" not in contact_status
    for category in (
        "exception_runtime_cancelled",
        "exception_interrupt_signal",
        "exception_termination_signal",
        "exception_system_exit",
    ):
        fixed_status = _v3_06a_child_status(
            "executor",
            1,
            {
                "stage": "v3-store-setup",
                "post_run_diagnostic": diagnostic_with_category(category),
            },
        )
        assert f"flow_crash_category={category}" in fixed_status
        assert "flow_crash_exit_codes=[]" in fixed_status
        assert "flow_crash_exception_class_hashes=[]" in fixed_status
        # The fixed label never carries the wording of the summarized
        # crashed-state message.
        assert "runtime environment" not in fixed_status
        assert "interrupt signal" not in fixed_status
        assert "termination signal" not in fixed_status
        assert "system exit" not in fixed_status

    value_error_digest = hashlib.sha256(b"ValueError").hexdigest()
    invalid_payloads = [
        # Case-drifted and unpinned lookalike categories stay outside
        # the closed set.
        diagnostic_with_category("Exception_Server_Contact"),
        diagnostic_with_category("exception_httpx_error"),
        # A fixed-message label may never carry a fingerprint.
        {
            **diagnostic_with_category("exception_server_contact"),
            "flow_crash_exception_class_hashes": [value_error_digest],
        },
        {
            **diagnostic_with_category("exception_runtime_cancelled"),
            "flow_crash_exception_class_hashes": [value_error_digest],
        },
    ]
    for invalid_diagnostic in invalid_payloads:
        invalid_status = _v3_06a_child_status(
            "executor",
            1,
            {"stage": "v3-store-setup", "post_run_diagnostic": invalid_diagnostic},
        )
        assert invalid_status == base_status


#: The one V3-06A executor child program (plain string, no
#: interpolation — the 05B/05F pattern), shared by the four scenario
#: rows through its mode argument. It owns the scrubbed/pinned
#: environment and the isolated empty cwd before the first Prefect
#: import (ambient credential-bearing names removed by NAME, never
#: recorded by value), initializes the isolated V3 ``CandidateStore``
#: named on its argv through the exact Codex-approved loading (ADR
#: section "Codex source-loading review": namespace stubs for the
#: three forbidden package initializers ``trader`` /
#: ``trader.application`` / ``trader.persistence``, the real pure
#: ``trader.jobs`` package, and the real ``CandidateStore`` imported
#: only from the exact ``trader.persistence.store`` module — never the
#: repository package initializer, never either facade, never the
#: dotenv credential file), proves the temporary V3 database path lies
#: outside the repository checkout before the one store open, creates
#: ONLY the synthetic fixture rows through the real V3 job/sidecar
#: repositories plus the direct-ORM Prefect fixture (the permitted E3
#: path), writes the one test-owned typed request file inside the
#: temporary state root, runs the exact one-shot E3 Docket/Worker
#: ``run_at_most`` scheduler contract (twice, as two separate bounded
#: materializations, for the replay row), starts the single test-owned
#: ephemeral API from one OS-assigned loopback port, scopes
#: ``PREFECT_API_URL`` to that exact server for each bounded runner
#: cycle alone, consumes each scheduled run through one bounded
#: ``Runner.start(run_once=True)`` cycle whose flow-run process calls
#: the typed application port exactly once, censuses the exact owned
#: process group while the cycles run, observes the isolated V3 truth
#: strictly before, between (replay), and after the cycles, and tears
#: down exactly its owned handles in the frozen order. Cross-process
#: network enforcement stays the inherited sitecustomize guard
#: (PYTHONPATH-pinned by the parent), exactly as in 05F. The scheduled
#: rows, their execution, and every V3 observation are operational and
#: durable V3 facts only — no semantic outcome is created, validated,
#: or inferred here, failures surface only as fixed safe exception
#: class names plus one fixed allowlisted stage label, the interpreter
#: excepthook is replaced with a class-only abnormal-exit line, the
#: one payload line prints only after the child's own secret-marker
#: AND synthetic-claim-token check, and the parent surfaces no raw
#: output on any failure.
_V3_06A_EXECUTOR_CHILD_SOURCE = """
import asyncio
import contextlib
import functools
import hashlib
import importlib
import inspect
import json
import os
import pickle
import shutil
import socket
import sqlite3
import sys
import time
import types
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit


def _abnormal_exit(exc_type, exc_value, exc_tb):
    # No-log/no-traceback boundary on EVERY abnormal exit path: an
    # unhandled exception prints only the fixed role line and the
    # exception class name — no message, traceback, argument, host,
    # log, the secret marker, or the synthetic claim token can ever
    # reach this child's output.
    sys.stderr.write(
        "V3-06A-CHILD abnormal-exit role=executor class="
        + exc_type.__name__
        + "\\n"
    )


sys.excepthook = _abnormal_exit

state_root, isolated_cwd, repo_root, db_path, secret, mode, v3_db_path = (
    sys.argv[1:8]
)
if mode not in (
    "success",
    "failure",
    "unavailable",
    "replay",
    "persist-success",
    "persist-replay",
    "persist-invalid",
    "proof-success",
    "proof-rejection",
    "complete-success",
    "complete-fence",
    "spawn-success",
    "spawn-fence",
):
    sys.stderr.write(
        "V3-06A-CHILD abnormal-exit role=executor class=ValueError\\n"
    )
    raise SystemExit(2)

payload = {"role": "executor", "exit_code": 1, "mode": mode}

_STAGE_ALLOWLIST = (
    "imports-settings",
    "v3-store-setup",
    "db-fixture-setup",
    "docket-scheduler",
    "scheduled-row-observation",
    "api-server-start",
    "runner-construction",
    "runner-deployment-registration",
    "runner-start",
    "runner-poller-run-once",
    "runner-run-once-complete",
    "post-run-count-check",
    "terminal-observation",
    "server-teardown",
)
_stage = "imports-settings"


def _enter_stage(stage):
    global _stage
    if stage not in _STAGE_ALLOWLIST:
        raise RuntimeError("unallowlisted V3-06A executor stage marker")
    _stage = stage


socket_destinations = []
repo_opens = []
repo_prefix = os.path.normcase(os.fsdecode(repo_root)) + os.sep


def _audit(event, args):
    if event == "socket.connect":
        address = args[1] if len(args) > 1 else None
        host = address[0] if isinstance(address, tuple) else address
        socket_destinations.append(str(host))
    elif event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            if normalized.startswith(repo_prefix):
                repo_opens.append(normalized)


sys.addaudithook(_audit)

# Ambient credential-bearing names are removed before the first Prefect
# import; only the NAMES are ever reported (presence metadata), never a
# value. The parent pre-filters the same tokens, so this second layer
# must find nothing — its empty report is the assertion surface.
credential_name_tokens = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE",
    "CREDENTIAL",
    "API_KEY",
    "APIKEY",
    "WALLET",
    "MNEMONIC",
    "SEED",
)
credential_names = sorted(
    name
    for name in os.environ
    if any(token in name.upper() for token in credential_name_tokens)
)
for name in credential_names:
    del os.environ[name]
payload["credential_names_scrubbed"] = credential_names

# The 05A/05F isolation protocol, owned by the child: scrub every
# inherited PREFECT_* override, pin exactly the twelve E3 contract
# values plus the 05F additions (loopback API host, client metrics
# off), publish the one test-owned typed-request path inside the
# temporary state root, and enter the isolated empty working directory
# BEFORE the first Prefect import.
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
os.environ["PREFECT_HOME"] = state_root
os.environ["PREFECT_PROFILES_PATH"] = os.path.join(
    state_root, "profiles.toml"
)
os.environ["PREFECT_API_DATABASE_CONNECTION_URL"] = (
    "sqlite+aiosqlite:///" + db_path
)
os.environ["PREFECT_SERVER_ANALYTICS_ENABLED"] = "false"
os.environ["PREFECT_UI_ENABLED"] = "false"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_LOOP_SECONDS"] = "3600"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MIN_RUNS"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MAX_RUNS"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME"] = "PT0S"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME"] = "PT5M"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_DEPLOYMENT_BATCH_SIZE"] = "1"
os.environ["PREFECT_SERVER_SERVICES_SCHEDULER_INSERT_BATCH_SIZE"] = "1"
os.environ["PREFECT_SERVER_API_HOST"] = "127.0.0.1"
os.environ["PREFECT_CLIENT_METRICS_ENABLED"] = "false"
if mode == "replay":
    # Replay-only stage-trace gate: the fixture beneath PREFECT_HOME
    # writes fixed marker lines only, set after PREFECT_HOME is
    # assigned and before Prefect is imported or started.
    os.environ["V3_06A_REPLAY_STAGE_TRACE"] = "1"
request_path = os.path.join(state_root, "v3-06a-request.json")
os.environ["V3_06A_TYPED_PORT_REQUEST"] = request_path
os.chdir(isolated_cwd)


def _connect_read_only():
    return sqlite3.connect("file:" + str(db_path) + "?mode=ro", uri=True)


def _counts():
    connection = _connect_read_only()
    try:
        return {
            table: connection.execute(
                "select count(*) from " + table
            ).fetchone()[0]
            for table in (
                "flow",
                "flow_run",
                "task_run",
                "deployment",
                "deployment_schedule",
            )
        }
    finally:
        connection.close()


def _all_states(table):
    connection = _connect_read_only()
    try:
        rows = connection.execute(
            "select state_type from " + table
        ).fetchall()
    finally:
        connection.close()
    return sorted(str(row[0]) for row in rows)


def _flow_crash_exit_code(message):
    # Whole-string match of the three pinned Prefect 3.8.8
    # templates for a non-zero exit — the runner's exact process
    # message ending in its exact trailing period, the worker's
    # exact infrastructure message with its ". " separator and one
    # nonempty dynamic explanation, and the modular flow-run
    # executor's exact process message with the same separator and
    # the same nonempty dynamic explanation — each parsed as one
    # exact canonical base-10 integer in [-128, 255] and
    # immediately discarded; anything else — a bare prefix
    # fragment, a deformed separator or explanation, or a
    # non-decimal / out-of-range integer — is not a process exit.
    # A canonical code is at most four characters including the
    # minus sign, so the separator is matched only at those four
    # bounded positions, and the explanation suffix is never
    # scanned, parsed, hashed, or returned.

    def _canonical_code(text):
        negative = text.startswith("-")
        if negative:
            text = text[1:]
        if not text.isascii() or not text.isdigit():
            return None
        if text[0] == "0":
            # Prefect renders the status via a plain base-10
            # conversion, so a canonical integer never carries a
            # leading zero; 0 / -0 / 00 / 01 / -01 are therefore not
            # process exits and must not survive the sanitizer.
            return None
        code = int(text, 10)
        if negative:
            code = -code
        if not -128 <= code <= 255:
            return None
        return code

    prefix = "Flow run process exited with non-zero status code "
    if message.startswith(prefix):
        if not message.endswith("."):
            return None
        return _canonical_code(message[len(prefix) : -1])
    infrastructure_prefix = (
        "Flow run infrastructure exited with non-zero status code "
    )
    if message.startswith(infrastructure_prefix):
        remainder = message[len(infrastructure_prefix) :]
        # A canonical code in [-128, 255] is at most four
        # characters including the minus sign, so the one exact
        # ". " separator of the fixed template can sit only at
        # those four bounded positions after the prefix: it is
        # matched at exactly those positions and never searched
        # for across the remainder, and len() alone requires the
        # one nonempty dynamic explanation character after it.
        for code_end in (1, 2, 3, 4):
            if (
                remainder[code_end : code_end + 2] == ". "
                and len(remainder) > code_end + 2
            ):
                return _canonical_code(remainder[:code_end])
        return None
    modular_prefix = "Process exited with status code: "
    if message.startswith(modular_prefix):
        remainder = message[len(modular_prefix) :]
        # The modular flow-run executor's process template shares
        # the infrastructure template's exact bounded separator
        # rule: the same one exact ". " separator can sit only at
        # those same four bounded positions after the prefix, is
        # matched at exactly those positions and never searched
        # for across the remainder, and len() alone requires the
        # one nonempty dynamic explanation character after it.
        for code_end in (1, 2, 3, 4):
            if (
                remainder[code_end : code_end + 2] == ". "
                and len(remainder) > code_end + 2
            ):
                return _canonical_code(remainder[:code_end])
        return None
    return None


def _flow_crash_start_failure(message):
    # Prefect 3.8.8 appends a dynamic exception repr after a fixed
    # prefix in both templates — the runner's process-start prefix
    # with its exact newline, and the modular runner's
    # could-not-start prefix; recognize each template and never
    # parse or return that suffix.
    prefix = "Flow run process could not be started:\\n"
    modular_prefix = "Flow run could not start: "
    if not isinstance(message, str):
        return False
    if message.startswith(prefix):
        return len(message) > len(prefix)
    return message.startswith(modular_prefix) and (
        len(message) > len(modular_prefix)
    )


def _flow_crash_fixed_message_label(message):
    # Prefect 3.8.8 also renders four exact no-suffix crashed-state
    # messages — runtime cancellation, interrupt signal, termination
    # signal, and the Python system exit call — plus two httpx
    # transport templates: the fixed server-contact prefix followed
    # by one nonempty dynamic exception rendering, and the exact
    # Request-to-url shape with its required " failed: " separator,
    # nonempty url, nonempty dynamic suffix, and trailing period.
    # Recognize only these fixed shapes and map them to fixed static
    # labels; the url and the entire dynamic suffix are never parsed,
    # hashed, or returned, and any drift yields None.
    if not isinstance(message, str):
        return None
    for fixed_message, label in (
        (
            "Execution was cancelled by the runtime environment.",
            "exception_runtime_cancelled",
        ),
        (
            "Execution was aborted by an interrupt signal.",
            "exception_interrupt_signal",
        ),
        (
            "Execution was aborted by a termination signal.",
            "exception_termination_signal",
        ),
        (
            "Execution was aborted by Python system exit call.",
            "exception_system_exit",
        ),
    ):
        if message == fixed_message:
            return label
    contact_prefix = "Request failed while attempting to contact the server: "
    if message.startswith(contact_prefix) and len(message) > len(contact_prefix):
        return "exception_server_contact"
    if message.endswith("."):
        request_prefix = "Request to "
        request_separator = " failed: "
        separator_start = message.find(request_separator)
        if (
            message.startswith(request_prefix)
            and separator_start > len(request_prefix)
            and len(message) - 1 > separator_start + len(request_separator)
        ):
            return "exception_server_contact"
    return None


def _flow_crash_exception_label(message):
    # Prefect 3.8.8 renders every unexpected flow-run exception through
    # one fixed generic template: the fixed prefix below, the exception
    # class name, and the ": " separator. Recognize only that prefix
    # and the exact separator, then either one of the eight
    # allowlisted classes — mapped to its fixed static label — or one
    # other syntactically valid ASCII Python class identifier outside
    # that allowlist, mapped to the one static exception_unlisted
    # category plus the SHA-256 fingerprint of ONLY that identifier.
    # The dynamic suffix after the separator — possibly empty, since
    # several of these classes stringify to the empty string, and
    # possibly carrying class-shaped lookalikes — is never parsed,
    # hashed, or returned, and the identifier itself is never returned
    # either: only its digest is. A missing or deformed separator,
    # class text that is not one identifier, any prefix drift, or an
    # oversized identifier-like run — more than 128 ASCII identifier
    # characters — is not this template and yields (None, None). The
    # identifier scan is bounded at those 128 characters and builds
    # the token with one slice, never per-character concatenation, so
    # no unbounded message text is ever walked or hashed.
    prefix = "Execution was interrupted by an unexpected exception: "
    if not isinstance(message, str) or not message.startswith(prefix):
        return None, None
    remainder = message[len(prefix) :]
    for class_name, label in (
        ("OSError", "exception_os_error"),
        ("TimeoutError", "exception_timeout_error"),
        ("RuntimeError", "exception_runtime_error"),
        ("ConnectionError", "exception_connection_error"),
        ("CancelledError", "exception_cancelled_error"),
        ("KeyboardInterrupt", "exception_keyboard_interrupt"),
        ("MemoryError", "exception_memory_error"),
        ("RecursionError", "exception_recursion_error"),
    ):
        if remainder.startswith(class_name + ": "):
            return label, None
    identifier_end = 0
    while identifier_end < 128 and identifier_end < len(remainder):
        character = remainder[identifier_end]
        if (
            character == "_"
            or "a" <= character <= "z"
            or "A" <= character <= "Z"
            or (identifier_end and "0" <= character <= "9")
        ):
            identifier_end += 1
        else:
            break
    if identifier_end and remainder[identifier_end : identifier_end + 2] == ": ":
        identifier = remainder[:identifier_end]
        return (
            "exception_unlisted",
            hashlib.sha256(identifier.encode("ascii")).hexdigest(),
        )
    return None, None


def _flow_crash_classification():
    # Safe crash classification on the already-isolated read-only
    # connection: only the ``message`` column of the newest three
    # CRASHED ``flow_run_state`` rows is selected, each message is
    # checked against the fixed pinned runner templates, the fixed
    # crashed-state and httpx server-contact templates, and then the
    # generic-exception template (allowlisted class or unlisted
    # well-formed class), then immediately discarded, and only the
    # closed-set category, at most three validated exit codes, and at
    # most three SHA-256 fingerprints of unlisted class identifiers
    # are returned — never a message, traceback, exception repr,
    # class name, suffix, url, state data, output, path, argv,
    # process detail, or secret. Every prior label keeps its exact
    # meaning: a uniform process-exit selection is process_exit, a
    # uniform start-failure selection is runner_start_failure, a
    # uniform selection of one fixed crashed-state or server-contact
    # template is that template's fixed label, an unmatched selection
    # is other_crash, and any partial match is mixed (mixed
    # selections still report any unlisted-class fingerprints
    # collected along the way); a selection uniform in one
    # allowlisted exception class is that class's fixed exception_*
    # label, and one uniform in unlisted classes — one or several
    # distinct unlisted classes, all sharing the one static label,
    # with each distinct class's fingerprint retained — is the static
    # exception_unlisted category, each with no exit codes.
    try:
        connection = _connect_read_only()
        try:
            rows = connection.execute(
                "select message from flow_run_state "
                "where type = 'CRASHED' "
                "order by timestamp desc limit 3"
            ).fetchall()
        finally:
            connection.close()
    except Exception:
        return "unavailable", [], []
    exit_codes = []
    labels = []
    class_hashes = []
    for row in rows:
        message = row[0]
        if not isinstance(message, str):
            return "unavailable", [], []
        code = _flow_crash_exit_code(message)
        if code is not None:
            exit_codes.append(code)
            labels.append("process_exit")
        elif _flow_crash_start_failure(message):
            labels.append("runner_start_failure")
        else:
            fixed_label = _flow_crash_fixed_message_label(message)
            if fixed_label is not None:
                labels.append(fixed_label)
            else:
                label, class_hash = _flow_crash_exception_label(message)
                labels.append(label)
                if class_hash is not None:
                    class_hashes.append(class_hash)
    if not rows:
        return "none", [], []
    if all(label == "process_exit" for label in labels):
        return "process_exit", exit_codes, []
    if all(label == "runner_start_failure" for label in labels):
        return "runner_start_failure", [], []
    if all(label is None for label in labels):
        return "other_crash", [], []
    if any(label is None for label in labels) or len(set(labels)) > 1:
        return "mixed", exit_codes, class_hashes
    return labels[0], [], class_hashes


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


async def _run_worker_once(worker, key):
    # The exact E3 one-shot contract: run_at_most strikes the single
    # queued key once; the context exits only when that key has
    # executed and been struck, which is the recurrence bound.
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


owned_group_census = {}


def _scan_owned_group():
    # Read-only /proc census of exactly this process's own process
    # group, exactly as in the frozen 05F executor: role and ownership
    # evidence only, never a kill-target discovery mechanism. Cmdlines
    # are truncated to a 160-byte prefix so no caller argument can ever
    # reach the payload, and this process's own entry is skipped.
    members = {}
    group_id = os.getpgrp()
    try:
        names = os.listdir("/proc")
    except OSError:
        return members
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open("/proc/" + name + "/stat", "rb") as handle:
                fields = (
                    handle.read()
                    .decode("utf-8", "replace")
                    .rpartition(")")[2]
                    .split()
                )
        except OSError:
            continue
        if len(fields) < 3 or int(fields[2]) != group_id:
            continue
        pid = int(name)
        if pid == os.getpid():
            continue
        argv = ""
        try:
            with open("/proc/" + name + "/cmdline", "rb") as handle:
                argv = " ".join(
                    part
                    for part in handle.read()
                    .decode("utf-8", "replace")
                    .split("\\0")
                    if part
                )[:160]
        except OSError:
            argv = ""
        members[pid] = {"state": fields[0] if fields else "?", "cmdline": argv}
    return members


async def _census_owned_group():
    deadline = time.monotonic() + 235
    while time.monotonic() < deadline:
        for pid, member in _scan_owned_group().items():
            owned_group_census.setdefault(pid, member)
        await asyncio.sleep(0.25)


def _digest(value):
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


_NAMESPACE_STUB_PACKAGES = (
    ("trader", ("trader",)),
    ("trader.application", ("trader", "application")),
    ("trader.persistence", ("trader", "persistence")),
)
_NAMESPACE_STUB_SENTINEL = "__v3_06a_namespace_stub__"


class _V3_06A_ForbiddenParentPackagePresent(Exception):
    # The one fixed fail-closed forbidden-parent-package blocker: a
    # non-stub version of any of the three stubbed package
    # initializers is already registered, and proceeding would
    # silently reuse the forbidden initializer surface.
    pass


def _install_v3_06a_namespace_stubs():
    # The exact Codex-approved source loading (ADR section "Codex
    # source-loading review"): register namespace-package stubs for the
    # three forbidden package initializers — ``trader`` (whose
    # initializer parses the repository dotenv credential file at
    # import time), ``trader.application``, and ``trader.persistence``
    # (both broad facades) — each stub's ``__path__`` pinned only to
    # its repository source directory, before the first import of any
    # of their submodules. The real pure ``trader.jobs`` package keeps
    # its own initializer; the real ``CandidateStore`` is imported only
    # from the exact module ``trader.persistence.store``. A non-stub
    # module already registered under any of the three names fails
    # closed instead of silently proceeding.
    for module_name, relative in _NAMESPACE_STUB_PACKAGES:
        existing = sys.modules.get(module_name)
        if existing is not None:
            if not getattr(existing, _NAMESPACE_STUB_SENTINEL, False):
                raise _V3_06A_ForbiddenParentPackagePresent
            continue
        stub = types.ModuleType(module_name)
        stub.__path__ = [
            os.path.join(repo_root, *relative)
        ]
        setattr(stub, _NAMESPACE_STUB_SENTINEL, True)
        sys.modules[module_name] = stub


_V3_JOB_ID = "job-v3-06a-1"
_V3_OCCURRENCE_ID = "occ-v3-06a-1"
_V3_IDEMPOTENCY_KEY = "idem-v3-06a-1"
_V3_INPUT_REF = "runs/run-v3-06a-1/inputs.json"
_V3_INPUT_HASH = "a" * 64
_V3_EVIDENCE_REF = "evidence://v3-06a/service-intent"
_V3_EVIDENCE_SHA = "d" * 64
_V3_LEASE_OWNER = "worker-v3-06a"
_V3_CLAIM_TOKEN = "token-v3-06a"
_V3_CREATED_AT = datetime(2026, 11, 2, 11, 55, tzinfo=UTC)
_V3_SCHEDULED_AT = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
_V3_CLAIMED_AT = datetime(2026, 11, 2, 12, 5, tzinfo=UTC)
_V3_OCCURRED_AT = datetime(2026, 11, 2, 12, 10, tzinfo=UTC)
_V3_LEASE_UNTIL = datetime(2026, 11, 2, 13, 0, tzinfo=UTC)
_V3_DEADLINE_AT = datetime(2026, 11, 2, 16, 0, tzinfo=UTC)

# The additive V3-06C pre-schedule manifest-seed literals: the exact
# mirrors of the fixture module's frozen synthetic mint identities
# (``_PERSIST_PREPARE_SOURCE_ID`` / ``_PERSIST_PREPARE_CANDIDATE_ID`` /
# ``_PERSIST_PREPARE_CODE_REVISION``), inlined verbatim per the child
# programs' shared-literal discipline. The fixture's own frozen static
# test pins its mint to the module's single ``json.dumps``; if these
# two copies ever drift, the verifier's replay-identity requirement
# rejects the proof and this row fails closed — the duplication can
# never silently pass.
_V3_06C_SEED_SOURCE_ID = "source-0"
_V3_06C_SEED_CANDIDATE_ID = "cand-0"
_V3_06C_SEED_CODE_REVISION = "e" * 40

# The one fixed missing-bundle rejection text mirrored verbatim from
# the frozen c3b module's absent-evidence fixed message (its only
# other use is the boolean equality below; the text is compared, never
# stored, logged, or rendered).
_V3_06C_ABSENT_EVIDENCE_TEXT = (
    "the bounded prepare effect evidence bundle is absent from this "
    "proof source; no prepare effect proof can be minted"
)

# The fixed opaque prefix of every service-minted completion
# idempotency key (the frozen c3c module's own literal, mirrored
# verbatim per the child programs' shared-literal discipline) for the
# in-child key-shape boolean below; the key value itself stays
# unexposed from this process.
_V3_06D_COMPLETION_KEY_PREFIX = "drspcik_"

# The fixed opaque prefix of every service-minted spawn-intent
# idempotency key (the frozen c4a module's own literal, mirrored
# verbatim per the child programs' shared-literal discipline) for the
# in-child key-shape boolean below; the key value itself stays
# unexposed from this process (the c4a module itself runs only inside
# the flow-run process).
_V3_06E_SPAWN_KEY_PREFIX = "drssik_"

# The fixed opaque prefix of every service-minted spawn-intent
# operation key (the frozen c4a module's own operation-key literal,
# mirrored verbatim per the child programs' shared-literal discipline)
# for the in-child row-aware key-shape boolean below — the c4a service
# mints a distinct operation key for the one sequence-3 SPAWN INTENT
# row, where the c3c completion service reused the persisted prepare
# operation key; the key value itself stays unexposed from this
# process (the c4a module itself runs only inside the flow-run
# process).
_V3_06E_SPAWN_OPERATION_KEY_PREFIX = "drssop_"


def _open_v3_store():
    _install_v3_06a_namespace_stubs()
    # The exact Codex-approved proof before the one store open: the
    # temporary V3 database path is resolved and proven to lie OUTSIDE
    # the repository checkout (the store requires an explicit path,
    # writes only that file, and its live-V2 guard compares the
    # supplied resolved path against a lexically constructed canonical
    # path without opening or statting it).
    resolved_store = os.path.realpath(os.fsdecode(v3_db_path))
    checkout_root = os.path.realpath(os.fsdecode(repo_root))
    if resolved_store == checkout_root or resolved_store.startswith(
        checkout_root + os.sep
    ):
        raise RuntimeError(
            "the V3-06A isolated store path is inside the repository "
            "checkout"
        )
    from trader.persistence.store import CandidateStore

    return CandidateStore.open(v3_db_path)


def _v3_setup_fixture():
    # The three exact namespace stubs FIRST (before this process's
    # first ``trader`` import), so the repository package initializer
    # never executes while the real pure ``trader.jobs`` contract
    # package loads.
    _install_v3_06a_namespace_stubs()
    from trader.jobs import (
        DAILY_REVIEW_SIDECAR_JOB_TYPE,
        DomainJob,
        JobIdentity,
        JobStatus,
        JobSubjectType,
        JobTransition,
        JobTransitionKind,
    )

    store = _open_v3_store()
    try:
        job = DomainJob(
            identity=JobIdentity(
                job_id=_V3_JOB_ID,
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id=_V3_OCCURRENCE_ID,
                idempotency_key=_V3_IDEMPOTENCY_KEY,
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=_V3_SCHEDULED_AT,
            deadline_at=_V3_DEADLINE_AT,
            attempt_count=0,
            max_attempts=3,
            input_ref=_V3_INPUT_REF,
            input_hash=_V3_INPUT_HASH,
            created_at=_V3_CREATED_AT,
        )
        store.job_repository().create(job)
        store.sidecar_repository().register(job)
        store.job_repository().apply_transition(
            _V3_JOB_ID,
            JobTransition(
                kind=JobTransitionKind.CLAIM,
                idempotency_key="claim-v3-06a-1",
                expected_attempt_count=0,
                occurred_at=_V3_CLAIMED_AT,
                lease_owner=_V3_LEASE_OWNER,
                claim_token=_V3_CLAIM_TOKEN,
                lease_until=_V3_LEASE_UNTIL,
            ),
        )
        store.job_repository().apply_transition(
            _V3_JOB_ID,
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-v3-06a-1",
                expected_attempt_count=1,
                occurred_at=_V3_CLAIMED_AT,
                claim_token=_V3_CLAIM_TOKEN,
            ),
        )
        if mode in (
            "persist-success",
            "persist-replay",
            "persist-invalid",
            "proof-success",
            "proof-rejection",
            "complete-success",
            "complete-fence",
            "spawn-success",
            "spawn-fence",
        ):
            # The additive V3-06B pre-schedule seed: once the RUNNING
            # job and occurrence exist, the persist-prepare, proof,
            # completion, and spawn rows append exactly one prepare
            # INTENT through the existing application service and the
            # same synthetic constants the typed request later
            # carries, so the persist, proof, completion, and spawn
            # boundaries read their exact already existing sequence-1
            # INTENT prefix. Every old mode skips this block untouched.
            from trader.application.sidecar_intent_issuance import (
                IssueSidecarNextIntentRequest,
                SidecarNextIntentIssuanceService,
            )
            from trader.jobs import SidecarEvidenceRef

            SidecarNextIntentIssuanceService(
                store.sidecar_repository()
            ).issue_next_intent(
                IssueSidecarNextIntentRequest(
                    occurrence_id=_V3_OCCURRENCE_ID,
                    expected_attempt_count=1,
                    occurred_at=_V3_OCCURRED_AT,
                    claim_token=_V3_CLAIM_TOKEN,
                    evidence=(
                        SidecarEvidenceRef(
                            ref=_V3_EVIDENCE_REF,
                            sha256=_V3_EVIDENCE_SHA,
                        ),
                    ),
                )
            )
            if mode in (
                "proof-success",
                "proof-rejection",
                "complete-success",
                "complete-fence",
                "spawn-success",
                "spawn-fence",
            ):
                # The additive V3-06C pre-schedule manifest seed: the
                # proof, completion, and spawn rows additionally
                # commit exactly one real c2b manifest BEFORE any
                # Prefect run exists, through the same genuine
                # producer/assembler/persistence-service chain the
                # 06B flow-run path uses and the same deterministic
                # synthetic capture the fixture mints — so the later
                # proof's replay (every such row mints its proof over
                # the identical bundle) reconstructs exactly this
                # committed manifest (whose absence the controlled
                # rejection row proves fail-closed). The bytes minted
                # here are synthetic test fixture data bound to the
                # exact durable scene; nothing here runs inside a
                # Prefect context.
                from trader.application.sidecar_prepare_assembler import (
                    DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION,
                    AssembleSidecarPrepareManifestRequest,
                    assemble_sidecar_prepare_manifest,
                )
                from trader.application.sidecar_prepare_fact_producer import (
                    DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
                    DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION,
                    PrepareCapturedSource,
                    PrepareSourceInventoryEntry,
                    ProduceDailyReviewPrepareFactsRequest,
                    produce_daily_review_prepare_facts,
                )
                from trader.application.sidecar_prepare_persistence import (
                    SidecarPreparePersistenceService,
                )

                repository = store.sidecar_repository()
                seeded_occurrence = repository.get(_V3_OCCURRENCE_ID)
                if seeded_occurrence is None:
                    raise RuntimeError(
                        "the V3-06C seed occurrence is absent"
                    )
                seeded_intent = seeded_occurrence.checkpoints[0]
                seeded_intent_at = seeded_intent.occurred_at
                seeded_capture = json.dumps(
                    {
                        "$schema": DAILY_REVIEW_PREPARE_CAPTURE_SCHEMA,
                        "source_id": _V3_06C_SEED_SOURCE_ID,
                        "occurrence_id": (
                            seeded_occurrence.occurrence_id
                        ),
                        "parent_job_fingerprint": (
                            seeded_occurrence.parent_job_fingerprint
                        ),
                        "intent_checkpoint_id": (
                            seeded_intent.checkpoint_id
                        ),
                        "intent_fingerprint": (
                            seeded_intent.semantic_fingerprint
                        ),
                        "candidate": {
                            "ordinal": 0,
                            "candidate_id": _V3_06C_SEED_CANDIDATE_ID,
                            "terminally_suppressed": False,
                            "decision_cutoff": (
                                seeded_intent_at + timedelta(hours=2)
                            ).isoformat(),
                            "deadline": (
                                seeded_occurrence.parent_job.deadline_at
                            ).isoformat(),
                            "research": {
                                "ranking": "home",
                                "confidence": "medium",
                                "evidence": [
                                    {
                                        "claim": "fixture claim",
                                        "source_url": (
                                            "https://example.test/report"
                                        ),
                                        "source_name": "Fixture Wire",
                                        "published_at": (
                                            seeded_intent_at
                                            + timedelta(hours=1)
                                        ).isoformat(),
                                        "supports": "home",
                                    }
                                ],
                            },
                        },
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                ).encode("utf-8")
                seeded_facts = produce_daily_review_prepare_facts(
                    ProduceDailyReviewPrepareFactsRequest(
                        producer_contract_version=(
                            DAILY_REVIEW_PREPARE_FACT_PRODUCER_CONTRACT_VERSION
                        ),
                        occurrence=seeded_occurrence,
                        source_inventory=(
                            PrepareSourceInventoryEntry(
                                source_id=_V3_06C_SEED_SOURCE_ID,
                                captured_sha256=hashlib.sha256(
                                    seeded_capture
                                ).hexdigest(),
                            ),
                        ),
                        captures=(
                            PrepareCapturedSource(
                                source_id=_V3_06C_SEED_SOURCE_ID,
                                content_bytes=seeded_capture,
                            ),
                        ),
                    )
                ).fact_set
                seeded_result = assemble_sidecar_prepare_manifest(
                    AssembleSidecarPrepareManifestRequest(
                        assembler_contract_version=(
                            DAILY_REVIEW_PREPARE_ASSEMBLER_CONTRACT_VERSION
                        ),
                        occurrence=seeded_occurrence,
                        facts=seeded_facts,
                        expected_attempt_count=1,
                        occurred_at=_V3_OCCURRED_AT,
                        claim_token=_V3_CLAIM_TOKEN,
                        code_revision=_V3_06C_SEED_CODE_REVISION,
                    )
                )
                SidecarPreparePersistenceService(repository).persist_prepare(
                    seeded_result
                )
    finally:
        store.close()


def _v3_observe():
    _install_v3_06a_namespace_stubs()
    from trader.application.sidecar_intent_issuance import (
        SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
        SIDECAR_INTENT_OPERATION_KEY_PREFIX,
    )
    from trader.jobs import project_daily_review_sidecar_continuation

    def _key_shape_ok(key, prefix):
        return (
            type(key) is str
            and key.startswith(prefix)
            and len(key) == len(prefix) + 64
            and set(key[len(prefix):]) <= set("0123456789abcdef")
        )

    store = _open_v3_store()
    try:
        occurrence = store.sidecar_repository().get(_V3_OCCURRENCE_ID)
        manifest_record = store.sidecar_repository().get_prepare_manifest(
            _V3_OCCURRENCE_ID
        )
    finally:
        store.close()
    if occurrence is None:
        raise RuntimeError("the V3-06A isolated sidecar occurrence is absent")
    projection = project_daily_review_sidecar_continuation(occurrence)
    parent = occurrence.parent_job
    return {
        "parent": {
            "job_id": parent.identity.job_id,
            "job_type": parent.identity.job_type,
            "subject_id": parent.identity.subject_id,
            "idempotency_key": parent.identity.idempotency_key,
            "status": parent.status.value,
            "attempt_count": parent.attempt_count,
            "max_attempts": parent.max_attempts,
            "lease_owner": parent.lease_owner,
            "lease_until": parent.lease_until.isoformat(),
            "deadline_at": parent.deadline_at.isoformat(),
            "input_ref": parent.input_ref,
            "input_hash": parent.input_hash,
        },
        "parent_digest": _digest(parent),
        "occurrence_digest": _digest(occurrence),
        "checkpoint_count": len(occurrence.checkpoints),
        "checkpoints": [
            {
                "sequence": record.sequence,
                "phase": record.phase.value,
                "kind": record.kind.value,
                "occurrence_id": record.occurrence_id,
                "parent_job_id": record.parent_job_id,
                "checkpoint_id": record.checkpoint_id,
                "semantic_fingerprint": record.semantic_fingerprint,
                "authorized_attempt_count": record.authorized_attempt_count,
                "occurred_at": record.occurred_at.isoformat(),
                "predecessor_checkpoint_id": record.predecessor_checkpoint_id,
                "predecessor_fingerprint": record.predecessor_fingerprint,
                "evidence": [
                    {"ref": item.ref, "sha256": item.sha256}
                    for item in record.evidence
                ],
                "idempotency_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
                ),
                "operation_key_shape_ok": _key_shape_ok(
                    record.operation_key,
                    (
                        _V3_06E_SPAWN_OPERATION_KEY_PREFIX
                        if (
                            record.sequence == 3
                            and record.phase.value == "spawn"
                            and record.kind.value == "intent"
                        )
                        else SIDECAR_INTENT_OPERATION_KEY_PREFIX
                    ),
                ),
                "completion_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    _V3_06D_COMPLETION_KEY_PREFIX,
                ),
                "spawn_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    _V3_06E_SPAWN_KEY_PREFIX,
                ),
            }
            for record in occurrence.checkpoints
        ],
        "continuation": {
            "action": projection.action.value,
            "phase": projection.phase.value,
            "progress": projection.progress.value,
            "prerequisite": projection.operational_prerequisite.value,
            "checkpoint_count": projection.checkpoint_count,
        },
        "manifest": {
            "present": manifest_record is not None,
            "manifest_id": (
                None
                if manifest_record is None
                else manifest_record.manifest.manifest_id
            ),
            "manifest_fingerprint": (
                None
                if manifest_record is None
                else manifest_record.manifest.manifest_fingerprint
            ),
        },
    }


def _write_request_file():
    # The one test-owned typed request file, written inside the
    # temporary state root. Its values — the synthetic ownership token
    # included — never reach any repr, payload, or output surface; only
    # the two fixed mode tokens are reported back as fixed labels.
    request = {
        # The two additive V3-06B persist-prepare mode rows carry
        # their own fixed port-mode tokens; every old mode keeps its
        # exact previous token pair below. The two additive V3-06D
        # completion rows and the two additive V3-06E spawn rows carry
        # their own tokens too, and ALL of them carry the same valid
        # leased instant as occurred_at: the port's lease-fence branch
        # derives that row's fence-target occurrence time from the
        # strictly read durable lease_until instead of trusting this
        # file, so the request text alone would have committed — the
        # fence outcome proves the durable-lease derivation.
        "port_mode": (
            "controlled_failure"
            if mode == "failure"
            else "persist_prepare"
            if mode == "persist-success"
            else "persist_prepare"
            if mode == "persist-replay"
            else "persist_prepare_invalid_result"
            if mode == "persist-invalid"
            else "verify_prepare_effect"
            if mode == "proof-success"
            else "verify_prepare_effect_missing_evidence"
            if mode == "proof-rejection"
            else "complete_prepare"
            if mode == "complete-success"
            else "complete_prepare_lease_fence"
            if mode == "complete-fence"
            else "issue_spawn_intent"
            if mode == "spawn-success"
            else "issue_spawn_intent_lease_fence"
            if mode == "spawn-fence"
            else "issue"
        ),
        "prefect_runtime": (
            "unavailable" if mode == "unavailable" else "available"
        ),
        "v3_store_path": str(v3_db_path),
        "occurrence_id": _V3_OCCURRENCE_ID,
        "expected_attempt_count": 1,
        "occurred_at": _V3_OCCURRED_AT.isoformat(),
        "claim_token": _V3_CLAIM_TOKEN,
        "evidence_ref": _V3_EVIDENCE_REF,
        "evidence_sha256": _V3_EVIDENCE_SHA,
    }
    with open(request_path, "w", encoding="utf-8") as handle:
        json.dump(request, handle, sort_keys=True)
    payload["request_mode"] = {
        "port_mode": request["port_mode"],
        "prefect_runtime": request["prefect_runtime"],
    }


async def _main():
    import prefect.server.api.server as prefect_server_module

    real_client = prefect_server_module.httpx.Client

    class _PatientPollClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault("timeout", 90.0)
            super().__init__(*args, **kwargs)

    prefect_server_module.httpx.Client = _PatientPollClient
    from docket import Docket, Worker
    from prefect.events.worker import EventsWorker
    from prefect.logging.handlers import APILogWorker
    from prefect.runner import Runner
    from prefect.server.api.server import SubprocessASGIServer
    from prefect.server.database import orm_models as prefect_orm_models
    from prefect.server.database import provide_database_interface
    from prefect.server.schemas.schedules import CronSchedule
    from prefect.server.services import scheduler as scheduler_module
    from prefect.settings import (
        PREFECT_API_DATABASE_CONNECTION_URL,
        PREFECT_API_URL,
        temporary_settings,
    )

    workers = (APILogWorker, EventsWorker)
    server_cls = SubprocessASGIServer
    held_server = None
    cycles = 2 if mode in ("replay", "persist-replay") else 1
    expected_terminal = (
        "COMPLETED"
        if mode in (
            "success",
            "replay",
            "persist-replay",
            "persist-success",
            "proof-success",
            # Both 06D rows end COMPLETED: the zero-write fence
            # rejection is a typed disposition RETURNED through the
            # port, never a raised failure.
            "complete-success",
            "complete-fence",
            # Both 06E rows end COMPLETED for the same reason: the
            # zero-write C4A fence rejection follows the genuine
            # preceding C3C sequence-2 write and is still a typed
            # disposition RETURNED through the port, never a raised
            # failure.
            "spawn-success",
            "spawn-fence",
        )
        else "FAILED"
    )
    try:
        payload["api_url"] = str(PREFECT_API_URL.value())
        payload["database_url"] = str(
            PREFECT_API_DATABASE_CONNECTION_URL.value()
        )
        assert payload["api_url"] == "None", payload["api_url"]
        assert payload["database_url"] == (
            "sqlite+aiosqlite:///" + str(db_path)
        ), payload["database_url"]

        # The one additive V3-06A boundary before any Prefect store
        # work: the isolated V3 CandidateStore is freshly initialized
        # through the three exact namespace stubs and the real
        # ``trader.persistence.store`` module, the synthetic parent job
        # and its sidecar occurrence are created through the REAL V3
        # repositories (create -> register -> claim -> start), the one
        # test-owned typed request is written inside the temporary
        # root, and the pre-call V3 truth is observed strictly.
        _enter_stage("v3-store-setup")
        _v3_setup_fixture()
        _write_request_file()
        payload["v3_before"] = _v3_observe()

        _enter_stage("db-fixture-setup")
        db = provide_database_interface()
        await db.create_db()
        engine = await db.engine()
        try:
            flow_id = uuid.uuid4()
            deployment_id = uuid.uuid4()
            schedule_id = uuid.uuid4()
            # Stage only the fixture beneath the deployment's path —
            # the runner's pull copies the staged file alone — while
            # the entrypoint keeps the repo-original absolute file so
            # the fixture's __file__-based repo resolution is
            # unchanged.
            fixture_relative_path = (
                "tests/fixtures/v3_06a_typed_sidecar_port_fixture.py"
            )
            fixture_source_parts = fixture_relative_path.split("/")
            flow_source_root = os.path.join(state_root, "flow-source")
            os.makedirs(
                os.path.join(flow_source_root, *fixture_source_parts[:-1]),
                exist_ok=True,
            )
            shutil.copyfile(
                os.path.join(repo_root, *fixture_source_parts),
                os.path.join(flow_source_root, *fixture_source_parts),
            )
            persist_mode = mode in (
                "persist-replay",
                "persist-invalid",
                "persist-success",
            )
            proof_mode = mode in ("proof-success", "proof-rejection")
            completion_mode = mode in ("complete-success", "complete-fence")
            spawn_mode = mode in ("spawn-success", "spawn-fence")
            entrypoint_attr = (
                "v3_06e_issue_spawn_intent_flow"
                if spawn_mode
                else "v3_06d_complete_prepare_flow"
                if completion_mode
                else "v3_06c_verify_prepare_effect_flow"
                if proof_mode
                else "v3_06b_persist_prepare_flow"
                if persist_mode
                else "v3_06a_typed_sidecar_flow"
            )
            fixture_flow_and_task_name = (
                "daily-review-sidecar-spawn-intent"
                if spawn_mode
                else "daily-review-sidecar-prepare-completion"
                if completion_mode
                else "daily-review-sidecar-prepare-effect-proof"
                if proof_mode
                else "daily-review-sidecar-prepare-persist"
                if persist_mode
                else "daily-review-sidecar"
            )
            entrypoint = (
                os.path.join(repo_root, *fixture_source_parts)
                + ":"
                + entrypoint_attr
            )
            # The one test-owned deployment schedule keeps the
            # deterministic-in-scope one-minute UTC cron: every
            # occurrence falls inside the pinned scheduler's PT5M
            # scheduled-time horizon, and the first scheduled time
            # stays strictly between the cycle-zero snapshot and its
            # unchanged 120 s materialization bound.
            async with db.session_context(
                begin_transaction=True
            ) as session:
                session.add(
                    prefect_orm_models.Flow(
                        id=flow_id,
                        name=fixture_flow_and_task_name,
                    )
                )
                session.add(
                    prefect_orm_models.Deployment(
                        id=deployment_id,
                        flow_id=flow_id,
                        name=(
                            "daily-review-sidecar-spawn-intent"
                            if spawn_mode
                            else "daily-review-sidecar-prepare-completion"
                            if completion_mode
                            else "daily-review-sidecar-prepare-effect-proof"
                            if proof_mode
                            else "daily-review-sidecar-prepare-persist"
                            if persist_mode
                            else "typed-sidecar-application-port-poc-06a"
                        ),
                        paused=False,
                        path=flow_source_root,
                        entrypoint=entrypoint,
                        work_queue_name="v3-06a-bounded-runner-queue",
                    )
                )
                session.add(
                    prefect_orm_models.DeploymentSchedule(
                        id=schedule_id,
                        deployment_id=deployment_id,
                        slug="v3-06a-sidecar-poc",
                        active=True,
                        schedule=CronSchedule(
                            cron="* * * * *",
                            timezone="UTC",
                            day_or=True,
                        ),
                    )
                )
                await session.commit()
            payload["fixture_ids"] = {
                "flow_id": str(flow_id),
                "deployment_id": str(deployment_id),
                "schedule_id": str(schedule_id),
            }
            payload["counts_after_fixture"] = _counts()
            assert payload["counts_after_fixture"] == {
                "flow": 1,
                "flow_run": 0,
                "task_run": 0,
                "deployment": 1,
                "deployment_schedule": 1,
            }, payload["counts_after_fixture"]

            async def _materialize_once(cycle):
                # The unchanged one-shot E3 Docket scheduler contract,
                # invoked once per bounded cycle: the raw pinned function
                # is the only registered task, one enqueue, one Worker
                # that runs it at most once and strikes the key, then
                # the bounded successor window. The enqueue passes no
                # key: pinned Docket mints a fresh key per ``add`` when
                # none is supplied, so each cycle's invocation is a
                # genuinely distinct enqueue.
                _enter_stage("docket-scheduler")
                schedule_deployments = scheduler_module.schedule_deployments
                if cycle == 0:
                    snapshot = datetime.now(UTC)
                    payload["snapshot_utc"] = snapshot.isoformat()
                async with Docket(url="memory://") as docket:
                    await _maybe_await(
                        docket.register(schedule_deployments)
                    )
                    enqueue = docket.add(schedule_deployments)
                    queued = await enqueue()
                    key = getattr(queued, "key", None)
                    if key is None:
                        raise RuntimeError(
                            "the queued execution carried no key for "
                            "the run_at_most bound"
                        )
                    if cycle == 0:
                        payload["queued_key"] = str(key)
                    else:
                        payload["second_queued_key"] = str(key)
                    worker = Worker(
                        docket,
                        concurrency=1,
                        schedule_automatic_tasks=False,
                    )
                    async with worker:
                        if cycle == 0:
                            payload["worker_concurrency"] = getattr(
                                worker, "concurrency", None
                            )
                        worker_task = asyncio.create_task(
                            _run_worker_once(worker, key)
                        )
                        done, pending = await asyncio.wait(
                            [worker_task], timeout=60
                        )
                        if pending:
                            worker_task.cancel()
                            with contextlib.suppress(BaseException):
                                await asyncio.wait(
                                    [worker_task], timeout=10
                                )
                            raise TimeoutError(
                                "the single run_at_most worker task "
                                "did not finish inside the bounded "
                                "60 s deadline"
                            )
                        assert worker_task.done()
                        worker_task.result()
                    payload["worker_closed"] = True
                    await asyncio.sleep(2)
                    payload["counts_after_successor_window"] = _counts()
                payload["docket_closed"] = True

            async def _consume_once():
                # One bounded Runner.start(run_once=True) consumer
                # cycle, the frozen 05F shape: a fresh test-owned
                # Runner (concurrency one, finite prefetch), the
                # existing deployment registered through the pinned
                # registry sink, and the one poll-submit cycle under
                # the scoped API URL. The pinned 3.8.8
                # ``Runner.__init__`` defaults ``pause_on_shutdown``
                # to True, and its ``__aexit__`` then pauses every
                # registered deployment — this test intentionally
                # reuses ONE synthetic deployment across its bounded
                # scheduler cycles (the replay row schedules the same
                # deployment twice), so a shutdown pause at cycle zero
                # would leave the shared deployment paused and the
                # pinned scheduler, which selects only deployments
                # whose ``paused`` flag is not true, would correctly
                # create no cycle-one row; the runner is therefore
                # constructed with ``pause_on_shutdown=False``, and
                # the cycle loop proves read-only, immediately before
                # the cycle-one materialization, that the deployment
                # remains unpaused. The only runner-boundary
                # instrumentation is the coarse construction label
                # plus the pinned scheduled-poller ``run_once``
                # marker: the ``run_once`` names of the pinned module
                # that defines ``Runner`` and of the pinned
                # scheduled-run-poller module — plus this subclass's
                # conditional ``run_once`` override — only advance
                # that one fixed label and return the pinned
                # callable's own result unchanged, and an installation
                # exposing no instrumentable ``run_once`` anywhere is
                # a boundary stop (fixed-class RuntimeError,
                # class-only surface).
                _enter_stage("runner-construction")
                pinned_runner_module = sys.modules[Runner.__module__]

                def _mark_poller_run_once(original):
                    @functools.wraps(original)
                    def marked(*args, **kwargs):
                        _enter_stage("runner-poller-run-once")
                        return original(*args, **kwargs)

                    return marked

                poller_boundary_instrumented = hasattr(Runner, "run_once")

                class _StageMarkedRunner(Runner):
                    if hasattr(Runner, "run_once"):

                        def run_once(self, *args, **kwargs):
                            _enter_stage("runner-poller-run-once")
                            return super().run_once(*args, **kwargs)

                pinned_poller_modules = [pinned_runner_module]
                try:
                    pinned_poller_modules.append(
                        importlib.import_module(
                            "prefect.runner._scheduled_run_poller"
                        )
                    )
                except ImportError:
                    pass
                for pinned_module in pinned_poller_modules:
                    module_run_once = pinned_module.__dict__.get("run_once")
                    if inspect.isfunction(module_run_once):
                        pinned_module.run_once = _mark_poller_run_once(
                            module_run_once
                        )
                        poller_boundary_instrumented = True
                    for attribute in list(pinned_module.__dict__.values()):
                        if not inspect.isclass(attribute):
                            continue
                        class_run_once = vars(attribute).get("run_once")
                        if inspect.isfunction(class_run_once):
                            attribute.run_once = _mark_poller_run_once(
                                class_run_once
                            )
                            # Instrumentable poller boundary.
                            poller_boundary_instrumented = True
                if not poller_boundary_instrumented:
                    raise RuntimeError(
                        "the pinned Prefect runner exposes no "
                        "instrumentable scheduled-poller run_once"
                    )
                runner = _StageMarkedRunner(
                    name="v3-06a-bounded-runner",
                    limit=1,
                    prefetch_seconds=300,
                    pause_on_shutdown=False,
                )
                runner_tmp_under_state_root = os.path.realpath(
                    os.fspath(runner._tmp_dir)
                ).startswith(
                    os.path.realpath(os.fspath(state_root)) + os.sep
                )
                assert runner_tmp_under_state_root, (
                    "the pinned Prefect Runner resolved its temporary "
                    "storage directory outside the scenario state root"
                )
                _enter_stage("runner-deployment-registration")
                registry = getattr(
                    runner, "_deployment_registry", None
                )
                register_existing = (
                    getattr(registry, "register_deployment", None)
                    if registry is not None
                    else None
                )
                if not callable(register_existing):
                    raise RuntimeError(
                        "the pinned Prefect Runner exposes no direct "
                        "existing-deployment registry registration"
                    )
                register_existing(
                    deployment_id,
                    (
                        "daily-review-sidecar-spawn-intent"
                        if spawn_mode
                        else "daily-review-sidecar-prepare-completion"
                        if completion_mode
                        else "daily-review-sidecar-prepare-effect-proof"
                        if proof_mode
                        else "daily-review-sidecar-prepare-persist"
                        if persist_mode
                        else "typed-sidecar-application-port-poc-06a"
                    ),
                )
                _enter_stage("runner-start")
                with temporary_settings(
                    {PREFECT_API_URL: runner_api_url}
                ):
                    payload["runner_scoped_api_url"] = str(
                        PREFECT_API_URL.value()
                    )
                    # Replay-only process-bootstrap probe window: the
                    # fixed sitecustomize directory is prefixed onto
                    # PYTHONPATH and the dedicated trace flag set for
                    # exactly this one Runner.start(run_once=True)
                    # window, so every process the runner starts inside
                    # it imports the probe, while the executor
                    # interpreter, the already-started API server, and
                    # every non-replay mode keep the previous
                    # environment values untouched.
                    replay_process_probe_window = mode == "replay"
                    replay_process_previous_trace = None
                    replay_process_previous_pythonpath = None
                    if replay_process_probe_window:
                        replay_process_previous_trace = os.environ.get(
                            "V3_06A_REPLAY_PROCESS_TRACE"
                        )
                        replay_process_previous_pythonpath = (
                            os.environ.get("PYTHONPATH")
                        )
                        os.environ["V3_06A_REPLAY_PROCESS_TRACE"] = "1"
                        replay_process_probe_prefix = os.path.join(
                            state_root, "v3_06a_replay_process_probe"
                        )
                        if replay_process_previous_pythonpath is None:
                            os.environ["PYTHONPATH"] = (
                                replay_process_probe_prefix
                            )
                        else:
                            os.environ["PYTHONPATH"] = (
                                replay_process_probe_prefix
                                + os.pathsep
                                + replay_process_previous_pythonpath
                            )
                    try:
                        runner_task = asyncio.create_task(
                            runner.start(run_once=True)
                        )
                        census_task = asyncio.create_task(
                            _census_owned_group()
                        )
                        try:
                            done, pending = await asyncio.wait(
                                [runner_task], timeout=240
                            )
                        finally:
                            census_task.cancel()
                            with contextlib.suppress(BaseException):
                                await asyncio.wait(
                                    [census_task], timeout=5
                                )
                        if pending:
                            runner_task.cancel()
                            with contextlib.suppress(BaseException):
                                await asyncio.wait(
                                    [runner_task], timeout=10
                                )
                            raise TimeoutError(
                                "Runner.start(run_once=True) did not "
                                "finish inside the bounded 240 s deadline"
                            )
                        assert runner_task.done()
                        runner_task.result()
                    finally:
                        if replay_process_probe_window:
                            if replay_process_previous_trace is None:
                                os.environ.pop(
                                    "V3_06A_REPLAY_PROCESS_TRACE", None
                                )
                            else:
                                os.environ[
                                    "V3_06A_REPLAY_PROCESS_TRACE"
                                ] = replay_process_previous_trace
                            if (
                                replay_process_previous_pythonpath is None
                            ):
                                os.environ.pop("PYTHONPATH", None)
                            else:
                                os.environ["PYTHONPATH"] = (
                                    replay_process_previous_pythonpath
                                )
                payload["api_url_after_scope"] = str(
                    PREFECT_API_URL.value()
                )
                assert payload["api_url_after_scope"] == "None", (
                    payload["api_url_after_scope"]
                )

            # The single test-owned API server, started BEFORE the
            # runner boundary from an OS-assigned loopback port (the
            # frozen 05F shape, ADR review appendix item 12): with
            # ``PREFECT_API_URL`` unset, the pinned ``Runner.__aenter__``
            # client construction would probe fixed loopback ports the
            # inherited guard correctly denies, so the executor probes
            # ``127.0.0.1:0`` itself, starts exactly one
            # ``SubprocessASGIServer`` on that port, retains it across
            # every bounded runner cycle, and scopes the API URL to it
            # around each cycle alone.
            _enter_stage("api-server-start")
            port_probe = socket.socket(
                socket.AF_INET, socket.SOCK_STREAM
            )
            try:
                port_probe.bind(("127.0.0.1", 0))
                probe_port = int(port_probe.getsockname()[1])
            finally:
                port_probe.close()
            held_server = server_cls(port=probe_port)
            held_server.start(timeout=90.0)
            runner_api_url = held_server.api_url
            payload["server_probe_port"] = probe_port
            payload["server_address"] = held_server.api_url
            payload["server_running_before_stop"] = bool(
                held_server.running
            )
            payload["server_process_pid"] = (
                held_server.server_process.pid
                if held_server.server_process is not None
                else None
            )
            assert runner_api_url == payload["server_address"], (
                runner_api_url
            )
            probe_address = urlsplit(str(runner_api_url))
            assert probe_address.hostname == "127.0.0.1", runner_api_url
            assert probe_address.port == probe_port, runner_api_url
            assert payload["server_running_before_stop"] is True
            assert payload["server_process_pid"] is not None

            # One bounded materialize-then-consume cycle per scheduled
            # run (the replay row's second cycle re-materializes and
            # re-consumes against the SAME isolated roots after the
            # first run fully completed, exactly as a second bounded
            # scheduled occurrence would).
            for cycle in range(cycles):
                if cycle == 1:
                    # This test intentionally reuses ONE synthetic
                    # deployment across its bounded scheduler cycles,
                    # and its runner is constructed with
                    # ``pause_on_shutdown=False`` (see the runner
                    # construction above) precisely because the
                    # pinned ``Runner.__aexit__`` would otherwise
                    # pause every registered deployment at the
                    # cycle-zero shutdown and the pinned scheduler
                    # would correctly create no cycle-one row. Prove
                    # read-only, immediately before the cycle-one
                    # materialization, that the deployment remains
                    # unpaused.
                    paused_connection = _connect_read_only()
                    try:
                        deployment_paused = (
                            paused_connection.execute(
                                "select paused from deployment"
                            ).fetchone()[0]
                        )
                    finally:
                        paused_connection.close()
                    assert not deployment_paused
                await _materialize_once(cycle)
                # One coarse scheduled-row observation per bounded
                # cycle: the exact expected counts as one bare
                # equality (no observed value on any failure
                # surface), the unchanged successor-window equality,
                # and the latest scheduled flow_run row with its
                # cycle-zero SCHEDULED and materialization-window
                # verification.
                _enter_stage("scheduled-row-observation")
                scheduled_counts = _counts()
                assert scheduled_counts == {
                    "flow": 1,
                    "flow_run": cycle + 1,
                    "task_run": cycle,
                    "deployment": 1,
                    "deployment_schedule": 1,
                }
                payload["counts_after_scheduler"] = scheduled_counts
                assert payload["counts_after_successor_window"] == (
                    scheduled_counts
                )
                connection = _connect_read_only()
                try:
                    rows = connection.execute(
                        "select id, state_type, expected_start_time from"
                        " flow_run order by expected_start_time"
                    ).fetchall()
                finally:
                    connection.close()
                (latest_run_id, latest_state, latest_time) = rows[-1]
                if cycle == 0:
                    payload["scheduled_run"] = {
                        "flow_run_id": str(latest_run_id),
                        "state_type": str(latest_state),
                        "scheduled_time_utc": str(latest_time),
                    }
                    assert payload["scheduled_run"]["state_type"] == (
                        "SCHEDULED"
                    ), payload["scheduled_run"]
                    snapshot = datetime.fromisoformat(
                        payload["snapshot_utc"]
                    )
                    scheduled = datetime.fromisoformat(str(latest_time))
                    if scheduled.tzinfo is None:
                        scheduled = scheduled.replace(tzinfo=UTC)
                    payload["scheduled_time_bounds_ok"] = (
                        snapshot < scheduled
                        and scheduled
                        <= snapshot + timedelta(seconds=120)
                    )
                    assert payload["scheduled_time_bounds_ok"] is True
                await _consume_once()
                _enter_stage("runner-run-once-complete")
                payload["runner_completed"] = True
                if mode in ("replay", "persist-replay") and cycle == 0:
                    # The replay row observes the durable V3 truth
                    # between its two bounded cycles: the first
                    # scheduled run appended the one prepare intent.
                    payload["v3_after_first_cycle"] = _v3_observe()

            payload["descendant_census"] = {
                str(pid): member
                for pid, member in sorted(owned_group_census.items())
            }
            _enter_stage("post-run-count-check")
            payload["counts_after_runner"] = _counts()
            if payload["counts_after_runner"] != {
                "flow": 1,
                "flow_run": cycles,
                "task_run": cycles,
                "deployment": 1,
                "deployment_schedule": 1,
            }:
                try:
                    _observed = payload["counts_after_runner"]
                    _allowed_states = {
                        "COMPLETED",
                        "CRASHED",
                        "FAILED",
                        "SCHEDULED",
                        "RUNNING",
                        "PENDING",
                    }
                    _flow_run_states = [
                        _state if _state in _allowed_states else "UNKNOWN"
                        for _state in _all_states("flow_run")
                    ]
                    _task_run_states = [
                        _state if _state in _allowed_states else "UNKNOWN"
                        for _state in _all_states("task_run")
                    ]
                    if (
                        all(
                            type(_count) is int and 0 <= _count <= 3
                            for _count in _observed.values()
                        )
                        and len(_flow_run_states) <= 3
                        and len(_task_run_states) <= 3
                    ):
                        (
                            _crash_category,
                            _crash_exit_codes,
                            _crash_class_hashes,
                        ) = _flow_crash_classification()
                        payload["post_run_diagnostic"] = {
                            "counts": {
                                "flow": _observed["flow"],
                                "flow_run": _observed["flow_run"],
                                "task_run": _observed["task_run"],
                                "deployment": _observed["deployment"],
                                "deployment_schedule": _observed[
                                    "deployment_schedule"
                                ],
                            },
                            "flow_run_states": _flow_run_states,
                            "task_run_states": _task_run_states,
                            "flow_crash_category": _crash_category,
                            "flow_crash_exit_codes": _crash_exit_codes,
                            "flow_crash_exception_class_hashes": (
                                _crash_class_hashes
                            ),
                        }
                except Exception:
                    pass
            assert payload["counts_after_runner"] == {
                "flow": 1,
                "flow_run": cycles,
                "task_run": cycles,
                "deployment": 1,
                "deployment_schedule": 1,
            }, payload["counts_after_runner"]

            _enter_stage("terminal-observation")
            payload["expected_terminal_state_type"] = expected_terminal
            payload["terminal_states"] = {
                "flow_run": _all_states("flow_run"),
                "task_run": _all_states("task_run"),
            }
            assert payload["terminal_states"]["flow_run"] == (
                [expected_terminal] * cycles
            ), payload["terminal_states"]
            assert payload["terminal_states"]["task_run"] == (
                [expected_terminal] * cycles
            ), payload["terminal_states"]
            if mode in ("proof-success", "proof-rejection"):
                # The one V3-06C operational observation window over
                # the terminal flow-run state — fetched through the
                # pinned client against this same held loopback server
                # while it still serves. The success row resolves the
                # persisted result and shape-checks the five fixed safe
                # identifiers; the rejection row resolves the persisted
                # failure data and verifies the ONE fixed missing-bundle
                # rejection classification — the c3b verifier's own
                # SidecarPrepareEffectProofRejection carrying the frozen
                # absent-evidence fixed text — observed ONLY as the
                # fixed exception class name plus one boolean equality
                # against the mirrored fixed literal. The exception
                # object, its message, and any other state data never
                # reach the payload or any log; the authoritative V3
                # truth below stays the strict store reads, and any
                # shape drift is a fixed-class stop.
                from prefect.client.orchestration import get_client

                with temporary_settings(
                    {PREFECT_API_URL: runner_api_url}
                ):
                    async with get_client() as client:
                        proof_flow_run = await client.read_flow_run(
                            uuid.UUID(
                                payload["scheduled_run"]["flow_run_id"]
                            )
                        )
                if mode == "proof-success":
                    proof_result = await proof_flow_run.state.result()
                    if (
                        type(proof_result) is not tuple
                        or len(proof_result) != 5
                        or any(
                            type(proof_item) is not str
                            for proof_item in proof_result
                        )
                    ):
                        raise RuntimeError(
                            "the V3-06C proof result is not the fixed "
                            "safe five-field identifier tuple"
                        )
                    (
                        proof_id,
                        proof_fingerprint,
                        proof_manifest_id,
                        proof_manifest_fingerprint,
                        proof_intent_checkpoint_id,
                    ) = proof_result
                    proof_hex64 = set("0123456789abcdef")
                    if (
                        not proof_id.startswith("drspepp_")
                        or len(proof_id) != len("drspepp_") + 64
                        or not set(
                            proof_id[len("drspepp_"):]
                        ) <= proof_hex64
                        or len(proof_fingerprint) != 64
                        or not set(proof_fingerprint) <= proof_hex64
                        or not proof_manifest_id
                        or len(proof_manifest_fingerprint) != 64
                        or not set(
                            proof_manifest_fingerprint
                        ) <= proof_hex64
                        or not proof_intent_checkpoint_id
                    ):
                        raise RuntimeError(
                            "a V3-06C proof identifier carries an "
                            "unexpected shape"
                        )
                    payload["proof_observation"] = {
                        "proof_id": proof_id,
                        "proof_fingerprint": proof_fingerprint,
                        "manifest_id": proof_manifest_id,
                        "manifest_fingerprint": (
                            proof_manifest_fingerprint
                        ),
                        "intent_checkpoint_id": proof_intent_checkpoint_id,
                    }
                else:
                    rejection_result = (
                        await proof_flow_run.state.result(
                            raise_on_failure=False
                        )
                    )
                    if (
                        type(rejection_result).__name__
                        != "SidecarPrepareEffectProofRejection"
                        or str(rejection_result)
                        != _V3_06C_ABSENT_EVIDENCE_TEXT
                    ):
                        raise RuntimeError(
                            "the V3-06C rejection classification is not "
                            "the fixed missing-evidence proof rejection"
                        )
                    payload["rejection_observation"] = {
                        "exception_class": (
                            type(rejection_result).__name__
                        ),
                        "message_matches_fixed_text": True,
                    }
            if mode in ("complete-success", "complete-fence"):
                # The one V3-06D operational observation window over
                # the terminal flow-run state — the same held-loopback
                # client read the proof rows use. Both 06D rows end
                # COMPLETED (the fence rejection is a typed
                # disposition RETURNED through the port, never a
                # raised failure), and the flow's one persisted result
                # is the fixed safe three-field classification tuple
                # the dedicated 06D flow persists through its explicit
                # result opt-in: the c3c typed disposition value plus,
                # exactly for the committed disposition, the committed
                # sequence-2 checkpoint id and semantic fingerprint —
                # the fixed absent literals for every zero-write
                # disposition. Nothing else about the minted proof,
                # the completion request, or the c3c result object is
                # ever observed, rendered, or carried; the
                # authoritative V3 truth stays the strict store reads,
                # and any shape drift is a fixed-class stop.
                from prefect.client.orchestration import get_client

                with temporary_settings(
                    {PREFECT_API_URL: runner_api_url}
                ):
                    async with get_client() as client:
                        completion_flow_run = await client.read_flow_run(
                            uuid.UUID(
                                payload["scheduled_run"]["flow_run_id"]
                            )
                        )
                completion_result = await completion_flow_run.state.result()
                if (
                    type(completion_result) is not tuple
                    or len(completion_result) != 3
                    or any(
                        type(completion_item) is not str
                        for completion_item in completion_result
                    )
                ):
                    raise RuntimeError(
                        "the V3-06D completion result is not the fixed "
                        "safe three-field classification tuple"
                    )
                (
                    completion_disposition,
                    completion_checkpoint_id,
                    completion_fingerprint,
                ) = completion_result
                completion_hex64 = set("0123456789abcdef")
                expected_completion_disposition = (
                    "committed"
                    if mode == "complete-success"
                    else "ownership_or_time_fence_rejected"
                )
                if completion_disposition != expected_completion_disposition:
                    raise RuntimeError(
                        "the V3-06D completion classification is not "
                        "the expected typed disposition"
                    )
                if mode == "complete-success":
                    if (
                        not completion_checkpoint_id
                        or len(completion_fingerprint) != 64
                        or not set(completion_fingerprint)
                        <= completion_hex64
                    ):
                        raise RuntimeError(
                            "a V3-06D committed identifier carries an "
                            "unexpected shape"
                        )
                else:
                    if (
                        completion_checkpoint_id != ""
                        or completion_fingerprint != ""
                    ):
                        raise RuntimeError(
                            "a V3-06D zero-write disposition carries an "
                            "unexpected non-empty identifier"
                        )
                payload["completion_observation"] = {
                    "disposition": completion_disposition,
                    "checkpoint_id": completion_checkpoint_id,
                    "semantic_fingerprint": completion_fingerprint,
                }
            if mode in ("spawn-success", "spawn-fence"):
                # The one V3-06E operational observation window over
                # the terminal flow-run state — the same held-loopback
                # client read the proof and completion rows use. Both
                # 06E rows end COMPLETED (the C4A fence rejection is
                # a typed disposition RETURNED through the port after
                # the genuine preceding C3C sequence-2 write, never a
                # raised failure), and the flow's one persisted result
                # is the fixed safe three-field classification tuple
                # the dedicated 06E flow persists through its explicit
                # result opt-in: the C4A typed disposition value plus,
                # exactly for the committed disposition, the committed
                # sequence-3 checkpoint id and semantic fingerprint —
                # the fixed absent literals for every zero-write
                # disposition. Nothing else about the minted proof,
                # the original completion object, the C4A request, or
                # the full C4A result object is ever observed,
                # rendered, or carried; the authoritative V3 truth
                # stays the strict store reads, and any shape drift is
                # a fixed-class stop.
                from prefect.client.orchestration import get_client

                with temporary_settings(
                    {PREFECT_API_URL: runner_api_url}
                ):
                    async with get_client() as client:
                        spawn_flow_run = await client.read_flow_run(
                            uuid.UUID(
                                payload["scheduled_run"]["flow_run_id"]
                            )
                        )
                spawn_result = await spawn_flow_run.state.result()
                if (
                    type(spawn_result) is not tuple
                    or len(spawn_result) != 3
                    or any(
                        type(spawn_item) is not str
                        for spawn_item in spawn_result
                    )
                ):
                    raise RuntimeError(
                        "the V3-06E spawn result is not the fixed "
                        "safe three-field classification tuple"
                    )
                (
                    spawn_disposition,
                    spawn_checkpoint_id,
                    spawn_fingerprint,
                ) = spawn_result
                spawn_hex64 = set("0123456789abcdef")
                expected_spawn_disposition = (
                    "committed"
                    if mode == "spawn-success"
                    else "ownership_or_time_fence_rejected"
                )
                if spawn_disposition != expected_spawn_disposition:
                    raise RuntimeError(
                        "the V3-06E spawn classification is not the "
                        "expected typed disposition"
                    )
                if mode == "spawn-success":
                    if (
                        not spawn_checkpoint_id
                        or len(spawn_fingerprint) != 64
                        or not set(spawn_fingerprint) <= spawn_hex64
                    ):
                        raise RuntimeError(
                            "a V3-06E committed identifier carries an "
                            "unexpected shape"
                        )
                else:
                    if spawn_checkpoint_id != "" or spawn_fingerprint != "":
                        raise RuntimeError(
                            "a V3-06E zero-write disposition carries an "
                            "unexpected non-empty identifier"
                        )
                payload["spawn_observation"] = {
                    "disposition": spawn_disposition,
                    "checkpoint_id": spawn_checkpoint_id,
                    "semantic_fingerprint": spawn_fingerprint,
                }
            payload["v3_after"] = _v3_observe()

            _enter_stage("server-teardown")
            assert held_server is not None
            payload["server_running_through_runner"] = bool(
                held_server.running
            )
            assert payload["server_running_through_runner"] is True
            payload["exit_code"] = 0
        finally:
            await engine.dispose()
            payload["engine_disposed"] = True
    finally:
        # The frozen 05E/05F teardown order, owned by the child: drain
        # the background workers while the ephemeral service still
        # serves them, then stop and reap that one retained service
        # handle. Only fixed safe exception class names are recorded.
        if workers is not None and server_cls is not None:
            try:
                for worker in workers:
                    worker.drain_all(timeout=10)
                server = (
                    held_server
                    if held_server is not None
                    else server_cls()
                )
                if payload.get("server_address") is None:
                    payload["server_address"] = server.api_url
                server.stop()
                payload["server_reaped"] = (
                    server.server_process is None
                    and server.running is False
                )
                payload["post_stop_server_running"] = bool(
                    server_cls().running
                )
            except BaseException as error:
                payload["server_reaped"] = False
                payload.setdefault("error", type(error).__name__)
                payload["exit_code"] = 1


try:
    asyncio.run(_main())
except BaseException as error:
    payload["error"] = type(error).__name__
    payload["exit_code"] = 1

payload["cwd_isolated"] = (
    os.path.normcase(os.getcwd()) == os.path.normcase(isolated_cwd)
)
payload["stage"] = _stage
payload["socket_destinations"] = sorted(set(socket_destinations))
payload["repo_opens"] = sorted(set(repo_opens))
text = json.dumps(payload, default=str)
if secret in text or "token-v3-06a" in text:
    print("V3-06A-EXECUTOR-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-06A-CHILD executor " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""


#: The one V3-06A V3 reader child program: a fresh process started only
#: after the executor child — and with it the ephemeral API, in-memory
#: Docket worker, runner, and flow-run process — has fully exited. It
#: imports no Prefect code at all, installs the same three exact
#: namespace-package stubs (never any of the three forbidden package
#: initializers), imports the real pure ``trader.jobs`` package and the
#: real ``CandidateStore`` only from the exact
#: ``trader.persistence.store`` module, proves the temporary V3
#: database path lies outside the repository checkout before the one
#: store open, reopens the exact
#: isolated V3 ``CandidateStore`` named on its argv, and performs
#: exactly two strict ``get`` reads of the one occurrence plus the pure
#: deterministic continuation projection — the only surfaces through
#: which the strictly decoded authoritative V3 truth is observed —
#: proving the two reads identical and the four observed V3 tables
#: unchanged across them through read-only SQLite URI counts. Its
#: payload exposes only fixed safe fields: the synthetic parent
#: identity/status/attempt/lease/input facts, the V3 typed
#: status/projection values, the checkpoint row's synthetic
#: identifiers, semantics, evidence refs, and content digests plus the
#: in-child service-minted key-shape booleans (the key values
#: themselves stay unexposed), bounded table
#: counts, and fixed boolean/cwd/env observations. No claim token, no
#: lease token, no parameter repr, no exception message, no log, no
#: Prefect state, and no V2 path is ever exposed; the interpreter
#: excepthook is replaced with a class-only abnormal-exit line and the
#: one payload line prints only after the child's own secret-marker AND
#: synthetic-claim-token check.
_V3_06A_V3_READER_CHILD_SOURCE = """
import hashlib
import json
import os
import pickle
import sqlite3
import sys
import types
from urllib.parse import parse_qsl, unquote, urlsplit


def _abnormal_exit(exc_type, exc_value, exc_tb):
    sys.stderr.write(
        "V3-06A-CHILD abnormal-exit role=v3-reader class="
        + exc_type.__name__
        + "\\n"
    )


sys.excepthook = _abnormal_exit

v3_db_path, state_root, isolated_cwd, repo_root, secret, occurrence_id = (
    sys.argv[1:7]
)

state_prefix = os.path.normcase(os.fsdecode(state_root)) + os.sep
repo_prefix = os.path.normcase(os.fsdecode(repo_root)) + os.sep

state_opens = []
repo_opens = []
socket_events = []


def _readonly_sqlite_path(target):
    # The 05F reader's fail-closed gate for the sqlite3.connect audit
    # event: only a strictly read-only ``file:`` URI counts as a state
    # read; anything else is simply not one.
    if not isinstance(target, str):
        return None
    try:
        split = urlsplit(target)
        params = parse_qsl(split.query, keep_blank_values=True)
        modes = [value for key, value in params if key == "mode"]
        if (
            split.scheme != "file"
            or split.netloc not in ("", "localhost")
            or modes != ["ro"]
            or not split.path
        ):
            return None
        return os.path.normcase(os.fsdecode(unquote(split.path)))
    except (TypeError, ValueError):
        return None


def _audit(event, args):
    if event == "open":
        target = args[0] if args else None
        if isinstance(target, (str, bytes, os.PathLike)):
            normalized = os.path.normcase(os.fsdecode(target))
            if normalized.startswith(state_prefix):
                state_opens.append(normalized)
            elif normalized.startswith(repo_prefix):
                repo_opens.append(normalized)
    elif event == "sqlite3.connect":
        target = args[0] if args else None
        normalized = _readonly_sqlite_path(target)
        if normalized is not None:
            if normalized.startswith(state_prefix):
                state_opens.append(normalized)
            elif normalized.startswith(repo_prefix):
                repo_opens.append(normalized)
    elif event in ("socket.connect", "socket.bind", "socket.listen"):
        socket_events.append(event)


sys.addaudithook(_audit)

payload = {"role": "v3-reader", "exit_code": 1}
for name in list(os.environ):
    if name.startswith("PREFECT_"):
        del os.environ[name]
credential_name_tokens = (
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "PASSPHRASE",
    "PRIVATE",
    "CREDENTIAL",
    "API_KEY",
    "APIKEY",
    "WALLET",
    "MNEMONIC",
    "SEED",
)
credential_names = sorted(
    name
    for name in os.environ
    if any(token in name.upper() for token in credential_name_tokens)
)
for name in credential_names:
    del os.environ[name]
payload["credential_names_scrubbed"] = credential_names
os.chdir(isolated_cwd)


def _digest(value):
    return hashlib.sha256(pickle.dumps(value, protocol=5)).hexdigest()


_NAMESPACE_STUB_PACKAGES = (
    ("trader", ("trader",)),
    ("trader.application", ("trader", "application")),
    ("trader.persistence", ("trader", "persistence")),
)
_NAMESPACE_STUB_SENTINEL = "__v3_06a_namespace_stub__"


class _V3_06A_ForbiddenParentPackagePresent(Exception):
    # The one fixed fail-closed forbidden-parent-package blocker (the
    # executor program's identical class, duplicated because each
    # child program is a self-contained plain string).
    pass


# The fixed opaque prefix of every service-minted completion
# idempotency key (the frozen c3c module's own literal, mirrored
# verbatim per the child programs' shared-literal discipline) for the
# in-child key-shape boolean inside the strict read below; the key
# value itself stays unexposed from this process.
_V3_06D_COMPLETION_KEY_PREFIX = "drspcik_"

# The fixed opaque prefix of every service-minted spawn-intent
# idempotency key (the frozen c4a module's own literal, mirrored
# verbatim per the child programs' shared-literal discipline) for the
# in-child key-shape boolean inside the strict read below; the key
# value itself stays unexposed from this process (this reader never
# imports the c4a module).
_V3_06E_SPAWN_KEY_PREFIX = "drssik_"

# The fixed opaque prefix of every service-minted spawn-intent
# operation key (the frozen c4a module's own operation-key literal,
# mirrored verbatim per the child programs' shared-literal discipline)
# for the in-child row-aware key-shape boolean inside the strict read
# below — the c4a service mints a distinct operation key for the one
# sequence-3 SPAWN INTENT row, where the c3c completion service reused
# the persisted prepare operation key; the key value itself stays
# unexposed from this process (this reader never imports the c4a
# module).
_V3_06E_SPAWN_OPERATION_KEY_PREFIX = "drssop_"


def _install_v3_06a_namespace_stubs():
    # The exact Codex-approved source loading (ADR section "Codex
    # source-loading review"): namespace stubs for the three forbidden
    # package initializers, each ``__path__`` pinned only to its
    # repository source directory, installed before the first import
    # of any of their submodules; the real pure ``trader.jobs`` keeps
    # its initializer and the real ``CandidateStore`` comes only from
    # ``trader.persistence.store``. A non-stub module already
    # registered under any of the three names fails closed.
    for module_name, relative in _NAMESPACE_STUB_PACKAGES:
        existing = sys.modules.get(module_name)
        if existing is not None:
            if not getattr(existing, _NAMESPACE_STUB_SENTINEL, False):
                raise _V3_06A_ForbiddenParentPackagePresent
            continue
        stub = types.ModuleType(module_name)
        stub.__path__ = [
            os.path.join(repo_root, *relative)
        ]
        setattr(stub, _NAMESPACE_STUB_SENTINEL, True)
        sys.modules[module_name] = stub


def _table_counts():
    connection = sqlite3.connect(
        "file:" + str(v3_db_path) + "?mode=ro", uri=True
    )
    try:
        return {
            table: int(
                connection.execute(
                    "select count(*) from " + table
                ).fetchone()[0]
            )
            for table in (
                "jobs",
                "job_transition_events",
                "daily_review_sidecar_occurrences",
                "daily_review_sidecar_checkpoints",
                "daily_review_sidecar_prepare_manifests",
            )
        }
    finally:
        connection.close()


def _strict_read():
    _install_v3_06a_namespace_stubs()
    # The exact Codex-approved proof before the one store open: the
    # temporary V3 database path is resolved and proven to lie OUTSIDE
    # the repository checkout.
    resolved_store = os.path.realpath(os.fsdecode(v3_db_path))
    checkout_root = os.path.realpath(os.fsdecode(repo_root))
    if resolved_store == checkout_root or resolved_store.startswith(
        checkout_root + os.sep
    ):
        raise RuntimeError(
            "the V3-06A isolated store path is inside the repository "
            "checkout"
        )
    from trader.application.sidecar_intent_issuance import (
        SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
        SIDECAR_INTENT_OPERATION_KEY_PREFIX,
    )
    from trader.jobs import project_daily_review_sidecar_continuation
    from trader.persistence.store import CandidateStore

    def _key_shape_ok(key, prefix):
        return (
            type(key) is str
            and key.startswith(prefix)
            and len(key) == len(prefix) + 64
            and set(key[len(prefix):]) <= set("0123456789abcdef")
        )

    store = CandidateStore.open(v3_db_path)
    try:
        occurrence = store.sidecar_repository().get(occurrence_id)
        manifest = store.sidecar_repository().get_prepare_manifest(
            occurrence_id
        )
    finally:
        store.close()
    if occurrence is None:
        raise RuntimeError("the V3-06A isolated sidecar occurrence is absent")
    projection = project_daily_review_sidecar_continuation(occurrence)
    parent = occurrence.parent_job
    return {
        "present": True,
        "parent": {
            "job_id": parent.identity.job_id,
            "job_type": parent.identity.job_type,
            "subject_id": parent.identity.subject_id,
            "idempotency_key": parent.identity.idempotency_key,
            "status": parent.status.value,
            "attempt_count": parent.attempt_count,
            "max_attempts": parent.max_attempts,
            "lease_owner": parent.lease_owner,
            "lease_until": parent.lease_until.isoformat(),
            "deadline_at": parent.deadline_at.isoformat(),
            "input_ref": parent.input_ref,
            "input_hash": parent.input_hash,
        },
        "parent_digest": _digest(parent),
        "occurrence_digest": _digest(occurrence),
        "checkpoint_count": len(occurrence.checkpoints),
        "checkpoints": [
            {
                "sequence": record.sequence,
                "phase": record.phase.value,
                "kind": record.kind.value,
                "occurrence_id": record.occurrence_id,
                "parent_job_id": record.parent_job_id,
                "checkpoint_id": record.checkpoint_id,
                "semantic_fingerprint": record.semantic_fingerprint,
                "authorized_attempt_count": record.authorized_attempt_count,
                "occurred_at": record.occurred_at.isoformat(),
                "predecessor_checkpoint_id": record.predecessor_checkpoint_id,
                "predecessor_fingerprint": record.predecessor_fingerprint,
                "evidence": [
                    {"ref": item.ref, "sha256": item.sha256}
                    for item in record.evidence
                ],
                "idempotency_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    SIDECAR_INTENT_IDEMPOTENCY_KEY_PREFIX,
                ),
                "operation_key_shape_ok": _key_shape_ok(
                    record.operation_key,
                    (
                        _V3_06E_SPAWN_OPERATION_KEY_PREFIX
                        if (
                            record.sequence == 3
                            and record.phase.value == "spawn"
                            and record.kind.value == "intent"
                        )
                        else SIDECAR_INTENT_OPERATION_KEY_PREFIX
                    ),
                ),
                "completion_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    _V3_06D_COMPLETION_KEY_PREFIX,
                ),
                "spawn_key_shape_ok": _key_shape_ok(
                    record.idempotency_key,
                    _V3_06E_SPAWN_KEY_PREFIX,
                ),
            }
            for record in occurrence.checkpoints
        ],
        "manifest": {
            "present": manifest is not None,
            "manifest_id": (
                manifest.manifest.manifest_id if manifest is not None else None
            ),
            "manifest_fingerprint": (
                manifest.manifest.manifest_fingerprint if manifest is not None
                else None
            ),
        },
        "continuation": {
            "action": projection.action.value,
            "phase": projection.phase.value,
            "progress": projection.progress.value,
            "prerequisite": projection.operational_prerequisite.value,
            "checkpoint_count": projection.checkpoint_count,
        },
    }


try:
    counts_before = _table_counts()
    first = _strict_read()
    second = _strict_read()
    counts_after = _table_counts()
    payload.update(first)
    payload["table_counts_before"] = counts_before
    payload["table_counts_after"] = counts_after
    payload["second_read_identical"] = first == second
    payload["exit_code"] = 0
except BaseException as error:
    payload["error"] = type(error).__name__
    payload["exit_code"] = 1

payload["cwd"] = os.getcwd()
payload["state_opens"] = sorted(set(state_opens))
payload["repo_opens"] = sorted(set(repo_opens))
payload["socket_events"] = sorted(set(socket_events))
text = json.dumps(payload, default=str)
if secret in text or "token-v3-06a" in text:
    print("V3-06A-V3-READER-SECRET-LEAK", flush=True)
    raise SystemExit(3)
print("V3-06A-CHILD v3-reader " + text, flush=True)
raise SystemExit(payload.get("exit_code", 1))
"""


_V3_06A_CHILD_RESULT_MARK = "V3-06A-CHILD "


#: The exact expected safe observation of the V3 parent DomainJob,
#: shared by the executor's own strict observations and the fresh V3
#: reader subprocess: the synthetic identity, the RUNNING status, the
#: attempt/lease facts, and the synthetic input binding, with the two
#: lease timestamps as their fixed ISO strings. The claim token is
#: deliberately absent (a digest of the whole parent — carried in the
#: children's payloads — covers it for equality without ever exposing
#: it), and NO parent-process ``trader.persistence`` import exists
#: anywhere in this section: the independent reopened-state evidence
#: is the fresh V3 reader subprocess alone (Codex blocker fix — the
#: former in-process ``from trader.persistence import CandidateStore``
#: read would have executed the broad facade initializer).
_V3_06A_EXPECTED_V3_PARENT = {
    "job_id": _V3_06A_JOB_ID,
    "job_type": DAILY_REVIEW_SIDECAR_JOB_TYPE,
    "subject_id": _V3_06A_OCCURRENCE_ID,
    "idempotency_key": _V3_06A_IDEMPOTENCY_KEY,
    "status": "running",
    "attempt_count": 1,
    "max_attempts": 3,
    "lease_owner": _V3_06A_LEASE_OWNER,
    "lease_until": _V3_06A_LEASE_UNTIL.isoformat(),
    "deadline_at": _V3_06A_DEADLINE_AT.isoformat(),
    "input_ref": _V3_06A_INPUT_REF,
    "input_hash": _V3_06A_INPUT_HASH,
}


def _v3_06a_expected_prefect_counts(cycles: int) -> dict:
    return {
        "flow": 1,
        "flow_run": cycles,
        "task_run": cycles,
        "deployment": 1,
        "deployment_schedule": 1,
    }


def _run_v3_06a_typed_port_scenario(
    *,
    state_root: Path,
    isolated_cwd: Path,
    reader_cwd: Path,
    executor_start: Path,
    db_path: Path,
    v3_db_path: Path,
    cleanup_proof: _V3_05FCleanupProof,
    mode: str,
    expected_terminal_state_type: str,
    cycles: int,
    expected_engine_processes: int,
    expected_listener_refusals: int,
) -> dict:
    """The complete shared V3-06A scenario body; the caller owns cleanup.

    Pinned order (the frozen 05F harness, extended only by the isolated
    V3 store and the fresh V3 reader): the test-owned executor child —
    fresh-root setup, the isolated V3 ``CandidateStore`` initialized
    through the exact Codex-approved loading (three namespace stubs,
    real pure ``trader.jobs``, real store from
    ``trader.persistence.store``) with the real V3 job/sidecar
    repositories, the one test-owned typed request file, the direct-ORM
    synthetic Prefect fixture, the one-shot E3 Docket/Worker
    ``run_at_most`` scheduler step (twice for the replay row), the
    single test-owned ephemeral API started from one test-owned
    OS-assigned-port ``127.0.0.1:0`` probe with ``PREFECT_API_URL``
    scoped to that exact server around each runner cycle alone, then
    one bounded ``Runner.start(run_once=True)`` cycle per scheduled run
    whose single flow-run process calls the typed application port
    exactly once — and only after that whole owned process tree has
    exited and the parent verified its exact owned processes gone, the
    fresh 05F Prefect-store reader and the fresh V3 reader subprocess
    run, the parent's two read-only Prefect-store count observations
    bracket them, and the parent then verifies the fresh V3 reader's
    safe serialized fields against the fixed expected synthetic values
    (``_V3_06A_EXPECTED_V3_PARENT`` and the frozen checkpoint/projection
    literals): the guarded fresh V3 reader subprocess — which strictly
    reopens the isolated V3 store twice through the exact approved
    source loading inside its own process — is the sole independent
    reopened-state evidence for the authoritative V3 truth, and no
    parent-process V3 store import exists anywhere in this section.
    Every 05F guard, ownership
    proof, secret boundary, and cleanup path runs unchanged; the only
    05F rule replaced — never weakened — is the executor-interpreter
    ``repo_opens == []`` observation, which becomes the exact
    approved-source allowlist (``_v3_06a_allowed_repo_open``): the real
    pure ``trader.jobs`` package, the ``trader.persistence`` subtree
    minus its initializer, the ``trader.agents`` and ``trader.domain``
    subtrees transitively required by the store's repositories, the
    exact direct application modules (intent issuance, the three
    additive 06C manifest-seed modules, and the c3b proof module the
    rejection row's executor-side classification observation
    unpickles the fixed typed rejection from), and
    ``trader/dbpaths.py``, while all three stub-bypassed
    package initializers, ``.env.local``, the repository ``data/``
    tree, and every V2 module stay refused.
    """

    guard_root = _v3_05f_prepare_scenario_guard(state_root)
    if mode == "replay":
        # Replay-only process-bootstrap probe: write the fixed
        # sitecustomize beneath the test-owned state root before the
        # executor is spawned; the executor prefixes its directory
        # onto PYTHONPATH only around its replay runner windows.
        _v3_06a_write_replay_process_probe(state_root)
    executor, executor_payload, executor_pid = _spawn_v3_05f_child(
        source=_V3_06A_EXECUTOR_CHILD_SOURCE,
        role="executor",
        arguments=[
            str(state_root),
            str(isolated_cwd),
            str(PROJECT_ROOT),
            str(db_path),
            FIXTURE_SECRET,
            mode,
            str(v3_db_path),
        ],
        spawn_cwd=executor_start,
        temp_root=state_root,
        deadline_seconds=_V3_06A_EXECUTOR_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
        guard_root=guard_root,
        result_mark=_V3_06A_CHILD_RESULT_MARK,
    )
    counts_after_executor = _read_only_schedule_store_counts(state_root)
    prefect_reader, prefect_reader_payload, _prefect_reader_pid = (
        _spawn_v3_05f_child(
            source=_V3_05F_READER_CHILD_SOURCE,
            role="reader",
            arguments=[
                str(db_path),
                str(state_root),
                str(reader_cwd),
                str(PROJECT_ROOT),
                FIXTURE_SECRET,
            ],
            spawn_cwd=reader_cwd,
            temp_root=state_root,
            deadline_seconds=_V3_05F_READER_DEADLINE_SECONDS,
            cleanup_proof=cleanup_proof,
        )
    )
    counts_after_prefect_reader = _read_only_schedule_store_counts(
        state_root
    )
    v3_reader, v3_reader_payload, _v3_reader_pid = _spawn_v3_05f_child(
        source=_V3_06A_V3_READER_CHILD_SOURCE,
        role="v3-reader",
        arguments=[
            str(v3_db_path),
            str(state_root),
            str(reader_cwd),
            str(PROJECT_ROOT),
            FIXTURE_SECRET,
            _V3_06A_OCCURRENCE_ID,
        ],
        spawn_cwd=reader_cwd,
        temp_root=state_root,
        deadline_seconds=_V3_05F_READER_DEADLINE_SECONDS,
        cleanup_proof=cleanup_proof,
        result_mark=_V3_06A_CHILD_RESULT_MARK,
    )

    expected_counts = _v3_06a_expected_prefect_counts(cycles)
    # No raw child output or process object on any failure surface (the
    # frozen 05F rule): every child's return code is cached as a plain
    # integer first, and each child-status assertion carries only fixed
    # bounded metadata.
    executor_returncode = executor.returncode
    prefect_reader_returncode = prefect_reader.returncode
    v3_reader_returncode = v3_reader.returncode
    if mode == "replay":
        # Replay-only stage-trace wiring: attach the bounded fixed-label
        # marker list read from the fixed trace path beneath the state
        # root to the executor child's collapsed post-run diagnostic
        # before its sanitized failure assertion renders it.
        _v3_06a_attach_replay_stage_markers(executor_payload, state_root)
        # The process-bootstrap sibling of the stage attachment above:
        # the bounded fixed-marker list read from the probe's own
        # trace file joins the collapsed post-run diagnostic before
        # the sanitized failure assertions below render it.
        _v3_06a_attach_replay_process_markers(executor_payload, state_root)
    assert executor_returncode != _V3_05F_GUARD_EVIDENCE_EXIT_CODE, (
        _v3_05f_child_status(
            "executor",
            executor_returncode,
            executor_payload,
            allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS,
        )
        + "; the inherited descendant guard failed closed because a "
        "guard event could not be recorded"
    )
    assert executor_returncode == 0, _v3_06a_child_status(
        "executor",
        executor_returncode,
        executor_payload,
    )
    assert prefect_reader_returncode == 0, _v3_05f_child_status(
        "reader", prefect_reader_returncode, prefect_reader_payload
    )
    assert v3_reader_returncode == 0, _v3_05f_child_status(
        "v3-reader", v3_reader_returncode, v3_reader_payload
    )
    assert executor_payload is not None, _v3_05f_child_status(
        "executor",
        executor_returncode,
        executor_payload,
        allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS,
    )
    assert prefect_reader_payload is not None, _v3_05f_child_status(
        "reader", prefect_reader_returncode, prefect_reader_payload
    )
    assert v3_reader_payload is not None, _v3_05f_child_status(
        "v3-reader", v3_reader_returncode, v3_reader_payload
    )
    assert "error" not in executor_payload, executor_payload.get("error")
    assert "error" not in prefect_reader_payload, (
        prefect_reader_payload.get("error")
    )
    assert "error" not in v3_reader_payload, (
        v3_reader_payload.get("error")
    )
    # A successful executor traversed every boundary and ended on the
    # final one (boolean-only operand, the frozen 05F rule).
    executor_final_stage_ok = (
        executor_payload.get("stage") == _V3_06A_FINAL_PAYLOAD_STAGE
    )
    assert executor_final_stage_ok, _v3_05f_child_status(
        "executor",
        executor_returncode,
        executor_payload,
        allowed_stages=_V3_06A_PAYLOAD_STAGE_LABELS,
    )

    # Store-level shape, proven independently by the parent across the
    # fresh Prefect reader: one flow, one deployment, one schedule,
    # exactly ``cycles`` executed flow-run rows with exactly ``cycles``
    # task-run rows (no retry rows), and no reader mutation of any
    # table.
    assert counts_after_executor == expected_counts, counts_after_executor
    assert counts_after_prefect_reader == counts_after_executor

    # Executor isolation, boundedness, and teardown: the frozen 05F
    # observation set, with the executor's repository opens confined to
    # the isolated V3 application allowlist.
    assert executor_payload["mode"] == mode
    assert executor_payload["api_url"] == "None"
    assert executor_payload["database_url"] == (
        "sqlite+aiosqlite:///" + str(db_path)
    )
    address = urlsplit(executor_payload["server_address"])
    assert address.hostname == "127.0.0.1", address
    assert address.port is not None and address.port > 0
    server_port = address.port
    assert executor_payload["server_probe_port"] == server_port, (
        executor_payload["server_probe_port"],
        server_port,
    )
    scoped_url = executor_payload["runner_scoped_api_url"]
    assert scoped_url == executor_payload["server_address"], (
        executor_payload["server_address"]
    )
    scoped_address = urlsplit(scoped_url)
    assert scoped_address.hostname == "127.0.0.1", scoped_url
    assert scoped_address.port == server_port, (scoped_url, server_port)
    assert executor_payload["credential_names_scrubbed"] == []
    for host in executor_payload["socket_destinations"]:
        assert (
            host in _LOOPBACK_CHILD_HOSTS or str(host).startswith("127.")
        ), host
    assert executor_payload["server_running_before_stop"] is True
    assert isinstance(executor_payload["server_process_pid"], int)
    assert executor_payload["server_process_pid"] > 0
    server_pid = executor_payload["server_process_pid"]
    assert executor_payload["post_stop_server_running"] is False
    assert executor_payload["server_reaped"] is True
    assert executor_payload["cwd_isolated"] is True
    _v3_06a_assert_allowed_repo_opens(executor_payload["repo_opens"])
    assert executor_payload["worker_concurrency"] == 1
    assert executor_payload["run_at_most_form"] in {
        "async-context-manager",
        "coroutine",
    }
    assert executor_payload["run_at_most_exited"] is True
    assert executor_payload["worker_closed"] is True
    assert executor_payload["docket_closed"] is True
    assert executor_payload["engine_disposed"] is True
    # Presence-only enqueue checks: pinned Docket mints a fresh key
    # per ``add`` when none is supplied, so each bounded cycle's
    # queued key proves its scheduler enqueue really happened; the
    # key values themselves stay unasserted and unexposed.
    assert executor_payload["queued_key"]
    if cycles > 1:
        assert executor_payload["second_queued_key"]
    assert executor_payload["scheduled_time_bounds_ok"] is True
    assert executor_payload["scheduled_run"]["state_type"] == "SCHEDULED"
    assert executor_payload["counts_after_fixture"] == {
        "flow": 1,
        "flow_run": 0,
        "task_run": 0,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert executor_payload["counts_after_scheduler"] == {
        "flow": 1,
        "flow_run": cycles,
        "task_run": cycles - 1,
        "deployment": 1,
        "deployment_schedule": 1,
    }
    assert executor_payload["counts_after_successor_window"] == (
        executor_payload["counts_after_scheduler"]
    )
    assert executor_payload["runner_completed"] is True
    assert executor_payload["counts_after_runner"] == expected_counts
    assert executor_payload["api_url_after_scope"] == "None", (
        executor_payload["api_url_after_scope"]
    )
    assert executor_payload["server_running_through_runner"] is True
    assert executor_payload["expected_terminal_state_type"] == (
        expected_terminal_state_type
    )
    assert executor_payload["terminal_states"] == {
        "flow_run": [expected_terminal_state_type] * cycles,
        "task_run": [expected_terminal_state_type] * cycles,
    }

    # The authoritative V3 truth, observed strictly by the executor
    # itself before and after the scheduled execution (and between the
    # two bounded cycles of the replay row): the pre-call parent is the
    # exact synthetic RUNNING attempt-one lease holder, the checkpoint
    # prefix starts empty on the legacy 06A rows while the
    # persist-success/persist-replay/persist-invalid rows start from
    # the preseeded sequence-1 (prepare, intent) row, and after the
    # row the prefix is exactly the one sequence-1 (prepare, intent)
    # row — or exactly unchanged on the controlled-failure and
    # Prefect-unavailable rows — with success intent issuance
    # appending its one row, persistence/rejection preserving the
    # existing row, and the Kernel continuation projection exactly as
    # frozen (the 06E spawn rows additionally prove their own
    # three-row and C3C-prefix-2 outcomes below). The synthetic claim
    # token never appears on any payload surface.
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    if mode not in (
        "persist-success",
        "persist-replay",
        "persist-invalid",
        "proof-success",
        "proof-rejection",
        "complete-success",
        "complete-fence",
        "spawn-success",
        "spawn-fence",
    ):
        assert v3_before["checkpoint_count"] == 0
        assert v3_before["checkpoints"] == []
        assert v3_before["continuation"] == _V3_06A_PROJECTION_BEFORE_INTENT
    else:
        assert v3_before["checkpoint_count"] == 1
        (v3_row,) = v3_before["checkpoints"]
        assert v3_row["sequence"] == 1
        assert v3_row["phase"] == "prepare"
        assert v3_row["kind"] == "intent"
        assert v3_before["continuation"] == _V3_06A_PROJECTION_AFTER_INTENT
        if mode in (
            "proof-success",
            "proof-rejection",
            "complete-success",
            "complete-fence",
            "spawn-success",
            "spawn-fence",
        ):
            # The additive V3-06C pre-schedule seed: the proof,
            # completion, and spawn rows start from the already-issued
            # sequence-1 (prepare, intent) row AND its one
            # already-committed real c2b manifest.
            assert v3_before["manifest"]["present"] is True
            assert isinstance(v3_before["manifest"]["manifest_id"], str)
            assert v3_before["manifest"]["manifest_id"]
            assert len(v3_before["manifest"]["manifest_fingerprint"]) == 64
            assert set(v3_before["manifest"]["manifest_fingerprint"]) <= set(
                "0123456789abcdef"
            )
        else:
            assert v3_before["manifest"]["present"] is False
    assert v3_before["parent"] == _V3_06A_EXPECTED_V3_PARENT
    expect_intent = expected_terminal_state_type == (
        _V3_06A_TERMINAL_STATE_TYPE
    )
    if mode == "complete-success":
        # The V3-06D completion success row: exactly two checkpoints —
        # the unchanged sequence-1 (prepare, intent) row plus exactly
        # one legal sequence-2 (prepare, completed) append bound to
        # that original intent through the exact predecessor
        # id/fingerprint pair, the attempt-one authorization, and the
        # fixed UTC occurrence time — carrying the persisted PREPARE
        # operation-key shape, the service-minted completion
        # idempotency-key shape, and the fixed three-entry evidence
        # whose manifest entry is exactly the one unchanged committed
        # manifest (the first entry names the genuine proof by its
        # fixed id shape; the third the committed work plan). Never a
        # second manifest, never a sequence-3 or later row: the
        # Kernel continuation projection is exactly the deterministic
        # prefix-2 cell (prepare completed; next boundary the spawn
        # intent) while the checkpoint count stays exactly two. The
        # parent DomainJob keeps its exact identity/attempt/lease
        # facts (the global parent equality below), the semantic
        # outcome stays absent (never GREEN), and the flow's only
        # exposure — the fixed safe classification tuple — binds
        # exactly the durable sequence-2 checkpoint id and semantic
        # fingerprint.
        assert v3_after["checkpoint_count"] == 2
        intent_row, completed_row = v3_after["checkpoints"]
        assert intent_row == v3_before["checkpoints"][0]
        assert completed_row["sequence"] == 2
        assert completed_row["phase"] == "prepare"
        assert completed_row["kind"] == "completed"
        assert completed_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert completed_row["parent_job_id"] == _V3_06A_JOB_ID
        assert completed_row["authorized_attempt_count"] == 1
        assert completed_row["occurred_at"] == _V3_06A_OCCURRED_AT.isoformat()
        assert completed_row["predecessor_checkpoint_id"] == (
            intent_row["checkpoint_id"]
        )
        assert completed_row["predecessor_fingerprint"] == (
            intent_row["semantic_fingerprint"]
        )
        assert completed_row["operation_key_shape_ok"] is True
        assert completed_row["completion_key_shape_ok"] is True
        assert completed_row["checkpoint_id"]
        assert len(completed_row["semantic_fingerprint"]) == 64
        assert set(completed_row["semantic_fingerprint"]) <= set(
            "0123456789abcdef"
        )
        completed_evidence = completed_row["evidence"]
        assert len(completed_evidence) == 3
        assert completed_evidence[0]["ref"].startswith(
            _V3_06C_PROOF_ID_PREFIX
        )
        assert len(completed_evidence[0]["ref"]) == (
            len(_V3_06C_PROOF_ID_PREFIX) + 64
        )
        assert set(completed_evidence[0]["ref"][
            len(_V3_06C_PROOF_ID_PREFIX):
        ]) <= set("0123456789abcdef")
        assert len(completed_evidence[0]["sha256"]) == 64
        assert set(completed_evidence[0]["sha256"]) <= set(
            "0123456789abcdef"
        )
        assert completed_evidence[1] == {
            "ref": v3_after["manifest"]["manifest_id"],
            "sha256": v3_after["manifest"]["manifest_fingerprint"],
        }
        assert completed_evidence[2]["ref"]
        assert len(completed_evidence[2]["sha256"]) == 64
        assert set(completed_evidence[2]["sha256"]) <= set(
            "0123456789abcdef"
        )
        assert v3_after["manifest"] == v3_before["manifest"]
        assert v3_after["manifest"]["present"] is True
        assert v3_after["continuation"] == _V3_06D_PROJECTION_AFTER_COMPLETION
        completion_observation = executor_payload["completion_observation"]
        assert set(completion_observation) == {
            "disposition",
            "checkpoint_id",
            "semantic_fingerprint",
        }
        assert completion_observation["disposition"] == (
            _V3_06D_COMMITTED_DISPOSITION
        )
        assert completion_observation["checkpoint_id"] == (
            completed_row["checkpoint_id"]
        )
        assert completion_observation["semantic_fingerprint"] == (
            completed_row["semantic_fingerprint"]
        )
    elif mode == "spawn-success":
        # The V3-06E spawn-intent success row: exactly three
        # checkpoints — the unchanged sequence-1 (prepare, intent) row,
        # the one legal sequence-2 (prepare, completed) row the real
        # C3C service appended INSIDE the same task process (the
        # genuine prerequisite write), and exactly one legal sequence-3
        # (spawn, intent) append by the real C4A service over that
        # exact original completion object. The sequence-3 row binds
        # its sequence-2 predecessor through the exact predecessor
        # id/fingerprint pair, carries the attempt-one authorization
        # and the request's fixed UTC occurrence time, both minted key
        # shapes, and the fixed five-entry evidence in order: the
        # sequence-2 completion record id/fingerprint (exactly the
        # durable sequence-2 row), the genuine proof entry exactly
        # equal to that sequence-2 row's own proof entry, the one
        # unchanged committed manifest (never a second manifest), the
        # committed work-plan entry exactly equal to that sequence-2
        # row's own work-plan entry, and the derived
        # spawn-descriptor id/fingerprint (the descriptor derivation
        # contract the c4a service itself re-proves). Never a
        # sequence-4 or later row: the Kernel continuation projection
        # is exactly the deterministic prefix-3 cell. The parent
        # DomainJob keeps its exact identity/attempt/lease facts (the
        # global parent equality below), the semantic outcome stays
        # absent (never GREEN), and the flow's only exposure — the
        # fixed safe classification tuple — binds exactly the durable
        # sequence-3 checkpoint id and semantic fingerprint.
        assert v3_after["checkpoint_count"] == 3
        intent_row, completed_row, spawn_row = v3_after["checkpoints"]
        assert intent_row == v3_before["checkpoints"][0]
        assert completed_row["sequence"] == 2
        assert completed_row["phase"] == "prepare"
        assert completed_row["kind"] == "completed"
        assert completed_row["predecessor_checkpoint_id"] == (
            intent_row["checkpoint_id"]
        )
        assert completed_row["predecessor_fingerprint"] == (
            intent_row["semantic_fingerprint"]
        )
        assert completed_row["operation_key_shape_ok"] is True
        assert completed_row["completion_key_shape_ok"] is True
        assert completed_row["checkpoint_id"]
        completed_evidence = completed_row["evidence"]
        assert len(completed_evidence) == 3
        assert completed_evidence[1] == {
            "ref": v3_after["manifest"]["manifest_id"],
            "sha256": v3_after["manifest"]["manifest_fingerprint"],
        }
        assert spawn_row["sequence"] == 3
        assert spawn_row["phase"] == "spawn"
        assert spawn_row["kind"] == "intent"
        assert spawn_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert spawn_row["parent_job_id"] == _V3_06A_JOB_ID
        assert spawn_row["authorized_attempt_count"] == 1
        assert spawn_row["occurred_at"] == _V3_06A_OCCURRED_AT.isoformat()
        assert spawn_row["predecessor_checkpoint_id"] == (
            completed_row["checkpoint_id"]
        )
        assert spawn_row["predecessor_fingerprint"] == (
            completed_row["semantic_fingerprint"]
        )
        assert spawn_row["operation_key_shape_ok"] is True
        assert spawn_row["spawn_key_shape_ok"] is True
        assert spawn_row["checkpoint_id"]
        assert len(spawn_row["semantic_fingerprint"]) == 64
        assert set(spawn_row["semantic_fingerprint"]) <= set(
            "0123456789abcdef"
        )
        spawn_evidence = spawn_row["evidence"]
        assert len(spawn_evidence) == 5
        assert spawn_evidence[0] == {
            "ref": completed_row["checkpoint_id"],
            "sha256": completed_row["semantic_fingerprint"],
        }
        assert spawn_evidence[1]["ref"].startswith(_V3_06C_PROOF_ID_PREFIX)
        assert len(spawn_evidence[1]["ref"]) == (
            len(_V3_06C_PROOF_ID_PREFIX) + 64
        )
        assert set(spawn_evidence[1]["ref"][
            len(_V3_06C_PROOF_ID_PREFIX):
        ]) <= set("0123456789abcdef")
        assert len(spawn_evidence[1]["sha256"]) == 64
        assert set(spawn_evidence[1]["sha256"]) <= set("0123456789abcdef")
        assert spawn_evidence[1] == completed_evidence[0]
        assert spawn_evidence[2] == {
            "ref": v3_after["manifest"]["manifest_id"],
            "sha256": v3_after["manifest"]["manifest_fingerprint"],
        }
        assert spawn_evidence[3]["ref"]
        assert len(spawn_evidence[3]["sha256"]) == 64
        assert set(spawn_evidence[3]["sha256"]) <= set("0123456789abcdef")
        assert spawn_evidence[3] == completed_evidence[2]
        assert spawn_evidence[4]["ref"].startswith(_V3_06E_DESCRIPTOR_ID_PREFIX)
        assert len(spawn_evidence[4]["ref"]) == (
            len(_V3_06E_DESCRIPTOR_ID_PREFIX) + 64
        )
        assert set(spawn_evidence[4]["ref"][
            len(_V3_06E_DESCRIPTOR_ID_PREFIX):
        ]) <= set("0123456789abcdef")
        assert len(spawn_evidence[4]["sha256"]) == 64
        assert set(spawn_evidence[4]["sha256"]) <= set("0123456789abcdef")
        assert v3_after["manifest"] == v3_before["manifest"]
        assert v3_after["manifest"]["present"] is True
        assert v3_after["continuation"] == _V3_06E_PROJECTION_AFTER_SPAWN_INTENT
        spawn_observation = executor_payload["spawn_observation"]
        assert set(spawn_observation) == {
            "disposition",
            "checkpoint_id",
            "semantic_fingerprint",
        }
        assert spawn_observation["disposition"] == (
            _V3_06E_COMMITTED_DISPOSITION
        )
        assert spawn_observation["checkpoint_id"] == (
            spawn_row["checkpoint_id"]
        )
        assert spawn_observation["semantic_fingerprint"] == (
            spawn_row["semantic_fingerprint"]
        )
    elif mode == "spawn-fence":
        # The zero-write V3-06E C4A fence row, with the distinction
        # explicit: the durable chain ends at exactly TWO rows because
        # the sequence-2 (prepare, completed) row is the genuine
        # preceding write the real C3C service made INSIDE the same
        # task process over the same genuine c3b proof — the C4A
        # issuance itself made ZERO writes. The unchanged sequence-1
        # intent row, the legal C3C sequence-2 shape (the exact
        # predecessor pair, attempt-one authorization, both minted key
        # shapes, and the fixed three-entry evidence whose manifest
        # entry is exactly the one committed manifest), the one
        # committed manifest identity, and the Kernel continuation
        # projection — exactly the deterministic prefix-2 cell — all
        # stand as the C4A baseline; the flow's only exposure is the
        # fixed safe classification tuple carrying exactly the C4A
        # ``ownership_or_time_fence_rejected`` disposition with the
        # two fixed absent-identifier literals (no sequence-3
        # checkpoint exists to name). The port derived this row's C4A
        # occurrence time from the strictly read durable lease_until,
        # so the unchanged real repository fence inside the unchanged
        # real c4a service alone rejected at the lease boundary with
        # no grace window; Prefect COMPLETED is operational evidence
        # only.
        assert v3_after["checkpoint_count"] == 2
        intent_row, completed_row = v3_after["checkpoints"]
        assert intent_row == v3_before["checkpoints"][0]
        assert completed_row["sequence"] == 2
        assert completed_row["phase"] == "prepare"
        assert completed_row["kind"] == "completed"
        assert completed_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert completed_row["parent_job_id"] == _V3_06A_JOB_ID
        assert completed_row["authorized_attempt_count"] == 1
        assert completed_row["occurred_at"] == _V3_06A_OCCURRED_AT.isoformat()
        assert completed_row["predecessor_checkpoint_id"] == (
            intent_row["checkpoint_id"]
        )
        assert completed_row["predecessor_fingerprint"] == (
            intent_row["semantic_fingerprint"]
        )
        assert completed_row["operation_key_shape_ok"] is True
        assert completed_row["completion_key_shape_ok"] is True
        assert completed_row["checkpoint_id"]
        assert len(completed_row["semantic_fingerprint"]) == 64
        assert set(completed_row["semantic_fingerprint"]) <= set(
            "0123456789abcdef"
        )
        completed_evidence = completed_row["evidence"]
        assert len(completed_evidence) == 3
        assert completed_evidence[1] == {
            "ref": v3_after["manifest"]["manifest_id"],
            "sha256": v3_after["manifest"]["manifest_fingerprint"],
        }
        assert v3_after["manifest"] == v3_before["manifest"]
        assert v3_after["manifest"]["present"] is True
        assert v3_after["continuation"] == _V3_06D_PROJECTION_AFTER_COMPLETION
        spawn_observation = executor_payload["spawn_observation"]
        assert set(spawn_observation) == {
            "disposition",
            "checkpoint_id",
            "semantic_fingerprint",
        }
        assert spawn_observation["disposition"] == (
            _V3_06E_FENCE_DISPOSITION
        )
        assert spawn_observation["checkpoint_id"] == (
            _V3_06E_ABSENT_IDENTIFIER
        )
        assert spawn_observation["semantic_fingerprint"] == (
            _V3_06E_ABSENT_IDENTIFIER
        )
    elif expect_intent:
        assert v3_after["checkpoint_count"] == 1
        (v3_row,) = v3_after["checkpoints"]
        assert v3_row["sequence"] == 1
        assert v3_row["phase"] == "prepare"
        assert v3_row["kind"] == "intent"
        assert v3_row["checkpoint_id"]
        assert len(v3_row["semantic_fingerprint"]) == 64
        assert set(v3_row["semantic_fingerprint"]) <= set(
            "0123456789abcdef"
        )
        assert v3_after["continuation"] == _V3_06A_PROJECTION_AFTER_INTENT
        if mode in ("persist-success", "persist-replay"):
            assert v3_after["manifest"]["present"] is True
            assert isinstance(v3_after["manifest"]["manifest_id"], str)
            assert v3_after["manifest"]["manifest_id"]
            assert len(v3_after["manifest"]["manifest_fingerprint"]) == 64
            assert set(v3_after["manifest"]["manifest_fingerprint"]) <= set(
                "0123456789abcdef"
            )
        if mode == "proof-success":
            # The read-only V3-06C proof boundary: the strictly observed
            # durable truth is COMPLETELY unchanged across the proof
            # flow — the whole strictly decoded occurrence digest, the
            # exact checkpoint list, the Kernel continuation projection,
            # and the committed manifest identity are identical before
            # and after — and the flow's only exposure, the five fixed
            # safe identifiers, binds exactly that durable manifest and
            # intent. No second manifest, checkpoint, or attempt
            # appears, and the proof minted no durable change.
            assert v3_after["manifest"] == v3_before["manifest"]
            assert v3_after["occurrence_digest"] == (
                v3_before["occurrence_digest"]
            )
            assert v3_after["checkpoints"] == v3_before["checkpoints"]
            assert v3_after["continuation"] == v3_before["continuation"]
            proof_observation = executor_payload["proof_observation"]
            assert set(proof_observation) == {
                "proof_id",
                "proof_fingerprint",
                "manifest_id",
                "manifest_fingerprint",
                "intent_checkpoint_id",
            }
            assert proof_observation["manifest_id"] == (
                v3_after["manifest"]["manifest_id"]
            )
            assert proof_observation["manifest_fingerprint"] == (
                v3_after["manifest"]["manifest_fingerprint"]
            )
            assert proof_observation["intent_checkpoint_id"] == (
                v3_after["checkpoints"][0]["checkpoint_id"]
            )
            assert proof_observation["proof_id"].startswith(
                _V3_06C_PROOF_ID_PREFIX
            )
            assert len(proof_observation["proof_id"]) == (
                len(_V3_06C_PROOF_ID_PREFIX) + 64
            )
            assert set(proof_observation["proof_id"][
                len(_V3_06C_PROOF_ID_PREFIX):
            ]) <= set("0123456789abcdef")
            assert len(proof_observation["proof_fingerprint"]) == 64
            assert set(proof_observation["proof_fingerprint"]) <= set(
                "0123456789abcdef"
            )
        if mode == "complete-fence":
            # The zero-write V3-06D lease-fence row: the durable truth
            # is COMPLETELY unchanged across the fenced completion
            # flow — the whole strictly decoded occurrence digest, the
            # exact unchanged sequence-1 checkpoint prefix, the Kernel
            # continuation projection, and the one committed manifest
            # identity — while the flow's only exposure is the fixed
            # safe classification tuple carrying exactly the c3c
            # ``ownership_or_time_fence_rejected`` disposition with
            # the two fixed absent-identifier literals (no checkpoint
            # exists to name). The port derived this row's occurrence
            # time from the strictly read durable lease_until, so the
            # unchanged real repository fence inside the unchanged
            # real service alone rejected at the lease boundary with
            # no grace window; Prefect COMPLETED is operational
            # evidence only.
            assert v3_after["checkpoints"] == v3_before["checkpoints"]
            assert v3_after["occurrence_digest"] == (
                v3_before["occurrence_digest"]
            )
            assert v3_after["manifest"] == v3_before["manifest"]
            assert v3_after["continuation"] == v3_before["continuation"]
            completion_observation = executor_payload["completion_observation"]
            assert set(completion_observation) == {
                "disposition",
                "checkpoint_id",
                "semantic_fingerprint",
            }
            assert completion_observation["disposition"] == (
                _V3_06D_FENCE_DISPOSITION
            )
            assert completion_observation["checkpoint_id"] == (
                _V3_06D_ABSENT_IDENTIFIER
            )
            assert completion_observation["semantic_fingerprint"] == (
                _V3_06D_ABSENT_IDENTIFIER
            )
        if cycles > 1:
            v3_first = executor_payload["v3_after_first_cycle"]
            assert v3_first["checkpoint_count"] == 1
            assert v3_first["checkpoints"] == v3_after["checkpoints"]
            assert v3_first["occurrence_digest"] == (
                v3_after["occurrence_digest"]
            )
            assert v3_first["continuation"] == v3_after["continuation"]
            if mode == "persist-replay":
                assert v3_first["manifest"] == v3_after["manifest"]
    elif mode == "persist-invalid":
        # The typed controlled rejection: the preseeded sequence-1
        # (prepare, intent) row is exactly unchanged, no manifest was
        # persisted, and the whole strictly decoded occurrence is
        # digest-identical to the exact pre-call truth — the rejection
        # left no durable change after the preseeded intent.
        assert v3_after["checkpoint_count"] == 1
        assert v3_after["checkpoints"] == v3_before["checkpoints"]
        assert v3_after["continuation"] == _V3_06A_PROJECTION_AFTER_INTENT
        assert v3_after["manifest"]["present"] is False
        assert v3_after["occurrence_digest"] == v3_before["occurrence_digest"]
    elif mode == "proof-rejection":
        # The read-only V3-06C missing-evidence rejection row: the real
        # verifier failed closed on its existing absent-evidence path
        # and the rejection propagated to terminal FAILED — and the
        # durable truth is COMPLETELY unchanged across the rejected
        # proof flow: the whole strictly decoded occurrence digest, the
        # exact checkpoint list, the Kernel continuation projection,
        # and the one committed manifest identity are identical before
        # and after. The flow's only failure-surface observation is the
        # one fixed missing-bundle rejection classification — the fixed
        # exception class name plus the boolean fixed-text equality,
        # never the exception object or message. No second manifest,
        # checkpoint, or attempt appears, and Prefect FAILED is
        # operational evidence only.
        assert v3_after["checkpoint_count"] == 1
        assert v3_after["checkpoints"] == v3_before["checkpoints"]
        assert v3_after["continuation"] == v3_before["continuation"]
        assert v3_after["manifest"] == v3_before["manifest"]
        assert v3_after["manifest"]["present"] is True
        assert v3_after["occurrence_digest"] == (
            v3_before["occurrence_digest"]
        )
        rejection_observation = executor_payload["rejection_observation"]
        assert set(rejection_observation) == {
            "exception_class",
            "message_matches_fixed_text",
        }
        assert rejection_observation["exception_class"] == (
            _V3_06C_REJECTION_EXCEPTION_CLASS
        )
        assert rejection_observation["message_matches_fixed_text"] is True
    else:
        assert v3_after["checkpoint_count"] == 0
        assert v3_after["checkpoints"] == []
        assert v3_after["continuation"] == _V3_06A_PROJECTION_BEFORE_INTENT
        # The whole strictly decoded occurrence — registration, parent
        # projection, complete transition chain, and empty checkpoint
        # prefix — is digest-identical to the exact pre-call truth.
        assert v3_after["occurrence_digest"] == (
            v3_before["occurrence_digest"]
        )
    assert v3_after["parent"] == v3_before["parent"]
    assert v3_after["parent_digest"] == v3_before["parent_digest"]
    assert v3_after["parent"]["job_id"] == _V3_06A_JOB_ID
    assert v3_after["parent"]["status"] == "running"
    assert v3_after["parent"]["attempt_count"] == 1
    if mode not in ("proof-success", "proof-rejection"):
        # Only the proof rows ever carry a proof-surface observation;
        # every other mode's executor payload never exposes any.
        assert "proof_observation" not in executor_payload
        assert "rejection_observation" not in executor_payload
    elif mode == "proof-success":
        assert "rejection_observation" not in executor_payload
    else:
        assert "proof_observation" not in executor_payload
    if mode not in ("complete-success", "complete-fence"):
        # Only the 06D completion rows ever carry a completion-surface
        # observation; every other mode's executor payload never
        # exposes one.
        assert "completion_observation" not in executor_payload
    if mode not in ("spawn-success", "spawn-fence"):
        # Only the 06E spawn rows ever carry a spawn-surface
        # observation; every other mode's executor payload never
        # exposes one.
        assert "spawn_observation" not in executor_payload

    # The fresh post-exit Prefect reader: the frozen 05F safe surface
    # over this row's operational store — identity, names, terminal
    # state types and names, run counts, identical repeated read, no
    # network event, no credential-bearing name, only the exact
    # temporary Prefect store opened, and no repository file opened.
    prefect_records = prefect_reader_payload["records"]
    assert prefect_reader_payload["counts_before"] == expected_counts
    assert prefect_reader_payload["counts_after"] == expected_counts
    assert prefect_reader_payload["second_read_identical"] is True
    assert prefect_reader_payload["socket_events"] == []
    assert prefect_reader_payload["credential_names_scrubbed"] == []
    expected_flow_task_name = (
        _V3_06E_FLOW_AND_TASK_NAME
        if mode in ("spawn-success", "spawn-fence")
        else _V3_06D_FLOW_AND_TASK_NAME
        if mode in ("complete-success", "complete-fence")
        else _V3_06C_FLOW_AND_TASK_NAME
        if mode in ("proof-success", "proof-rejection")
        else "daily-review-sidecar-prepare-persist"
        if mode in ("persist-success", "persist-replay", "persist-invalid")
        else _V3_06A_FLOW_AND_TASK_NAME
    )
    assert prefect_records["flow_names"] == [expected_flow_task_name]
    assert len(prefect_records["flow_runs"]) == cycles
    assert len(prefect_records["task_runs"]) == cycles
    expected_state_name = (
        _V3_06A_COMPLETED_STATE_NAME
        if expect_intent
        else _V3_06A_FAILED_STATE_NAME
    )
    flow_run_ids = set()
    for flow_run in prefect_records["flow_runs"]:
        assert set(flow_run) == {
            "flow_run_id",
            "name",
            "state_type",
            "state_name",
            "expected_start_time_utc",
            "run_count",
        }
        assert flow_run["state_type"] == expected_terminal_state_type
        assert flow_run["state_name"] == expected_state_name
        assert flow_run["run_count"] == 1
        flow_run_ids.add(flow_run["flow_run_id"])
    for task_run in prefect_records["task_runs"]:
        assert set(task_run) == {
            "task_run_id",
            "name",
            "state_type",
            "state_name",
            "flow_run_id",
            "run_count",
        }
        assert task_run["name"] == expected_flow_task_name
        assert task_run["state_type"] == expected_terminal_state_type
        assert task_run["state_name"] == expected_state_name
        assert task_run["run_count"] == 1
        assert task_run["flow_run_id"] in flow_run_ids
    scheduled_run = executor_payload["scheduled_run"]
    assert scheduled_run["flow_run_id"] in flow_run_ids
    assert any(
        flow_run["flow_run_id"] == scheduled_run["flow_run_id"]
        and flow_run["expected_start_time_utc"]
        == scheduled_run["scheduled_time_utc"]
        for flow_run in prefect_records["flow_runs"]
    )
    assert Path(prefect_reader_payload["cwd"]).resolve() == (
        reader_cwd.resolve()
    )
    assert prefect_reader_payload["repo_opens"] == []
    assert prefect_reader_payload["state_opens"], prefect_reader_payload
    prefect_unexpected_opens = [
        path
        for path in prefect_reader_payload["state_opens"]
        if not path.startswith(os.path.normcase(str(db_path)))
    ]
    assert prefect_unexpected_opens == [], prefect_unexpected_opens

    # The fresh post-exit V3 reader: the strictly reopened occurrence
    # agrees with the executor's own strict observation on every safe
    # field (parent identity/status/attempt, both digests, the exact
    # checkpoint row identities, and the continuation projection), the
    # two strict reads are identical, the four observed V3 tables are
    # unchanged across them, and the reader touched no socket, no
    # credential name, and no repository file outside the isolated V3
    # application allowlist.
    assert v3_reader_payload["present"] is True
    assert v3_reader_payload["parent"] == v3_after["parent"]
    assert v3_reader_payload["parent_digest"] == v3_after["parent_digest"]
    assert v3_reader_payload["occurrence_digest"] == (
        v3_after["occurrence_digest"]
    )
    assert v3_reader_payload["checkpoint_count"] == (
        v3_after["checkpoint_count"]
    )
    assert v3_reader_payload["checkpoints"] == v3_after["checkpoints"]
    assert v3_reader_payload["continuation"] == v3_after["continuation"]
    assert v3_reader_payload["manifest"] == v3_after["manifest"]
    assert v3_reader_payload["second_read_identical"] is True
    assert v3_reader_payload["table_counts_before"] == (
        v3_reader_payload["table_counts_after"]
    )
    assert v3_reader_payload["table_counts_before"]["jobs"] == 1
    assert v3_reader_payload["table_counts_before"][
        "daily_review_sidecar_occurrences"
    ] == 1
    assert v3_reader_payload["table_counts_before"][
        "daily_review_sidecar_checkpoints"
    ] == v3_after["checkpoint_count"]
    assert v3_reader_payload["table_counts_before"][
        "daily_review_sidecar_prepare_manifests"
    ] == (
        1
        if mode in (
            "persist-success",
            "persist-replay",
            "proof-success",
            "proof-rejection",
            "complete-success",
            "complete-fence",
            "spawn-success",
            "spawn-fence",
        )
        else 0
    )
    assert v3_reader_payload["socket_events"] == []
    assert v3_reader_payload["credential_names_scrubbed"] == []
    _v3_06a_assert_allowed_repo_opens(v3_reader_payload["repo_opens"])
    v3_unexpected_opens = [
        path
        for path in v3_reader_payload["state_opens"]
        if not path.startswith(os.path.normcase(str(v3_db_path)))
    ]
    assert v3_unexpected_opens == [], v3_unexpected_opens
    assert Path(v3_reader_payload["cwd"]).resolve() == reader_cwd.resolve()

    # Exact descendant ownership, on the inherited guard's evidence:
    # the frozen 05F assertions with this row's expected counts —
    # exactly ``expected_engine_processes`` flow-run engine processes
    # (one per bounded cycle), exactly ``expected_listener_refusals``
    # pinned control-channel refusals (one per Runner context entry)
    # from the executor pid alone, and the single test-owned API
    # listener at the exact reported pid/port.
    census = executor_payload["descendant_census"]
    assert census, census
    server_member = census.get(str(server_pid))
    assert server_member is not None, census
    assert "uvicorn" in server_member["cmdline"], server_member
    guard_records, guard_text = _read_v3_05f_guard_records(guard_root)
    guard_text_secret_leak = FIXTURE_SECRET in guard_text
    assert not guard_text_secret_leak, (
        "the V3-06A guard evidence text contained a forbidden secret "
        "marker; the evidence surface is suppressed"
    )
    guard_token_leak = _V3_06A_CLAIM_TOKEN in guard_text
    assert not guard_token_leak, (
        "the V3-06A guard evidence text contained the synthetic claim "
        "token; the evidence surface is suppressed"
    )
    guard_starts = {
        record["pid"]: record.get("argv")
        for record in guard_records
        if record.get("event") == "start"
    }
    guard_start_times = {
        record["pid"]: record.get("start_time_ticks")
        for record in guard_records
        if record.get("event") == "start"
    }
    assert set(guard_start_times) == set(guard_starts)
    assert all(
        isinstance(ticks, int) and not isinstance(ticks, bool)
        for ticks in guard_start_times.values()
    )
    engine_guard_pids = [
        pid
        for pid, argv in guard_starts.items()
        if argv and "prefect.engine" in argv
    ]
    assert len(engine_guard_pids) == expected_engine_processes, sorted(
        guard_starts.items()
    )
    assert executor_pid in guard_starts, sorted(guard_starts.items())
    server_argv = guard_starts.get(server_pid)
    assert server_argv is not None and "uvicorn" in server_argv, (
        sorted(guard_starts.items())
    )
    guard_violations = [
        record
        for record in guard_records
        if record.get("event") == "network_violation"
    ]
    guard_errors = [
        record
        for record in guard_records
        if record.get("event") == "guard_error"
    ]
    guard_expected_refusals = [
        record
        for record in guard_records
        if record.get("event") == "expected_listener_refusal"
    ]
    guard_binds = [
        record
        for record in guard_records
        if record.get("event") == "bind"
    ]
    guard_listens = [
        record
        for record in guard_records
        if record.get("event") == "listen"
    ]
    assert guard_violations == [], guard_violations
    assert guard_errors == [], guard_errors
    assert len(guard_expected_refusals) == expected_listener_refusals, (
        guard_expected_refusals
    )
    for expected_listener_refusal in guard_expected_refusals:
        assert set(expected_listener_refusal) == {
            "event",
            "pid",
            "ppid",
            "host",
        }, expected_listener_refusal
        assert expected_listener_refusal["pid"] == executor_pid, (
            expected_listener_refusal
        )
        assert _v3_05f_is_loopback_host(
            expected_listener_refusal["host"]
        ), expected_listener_refusal
    assert len(guard_listens) == 1, guard_listens
    (api_listener,) = guard_listens
    assert api_listener["pid"] == server_pid, api_listener
    assert api_listener["host"] == "127.0.0.1", api_listener
    assert api_listener["port"] == server_port, (api_listener, server_port)
    for record in guard_binds:
        assert record["pid"] in guard_starts, record
        assert _v3_05f_is_loopback_host(record["host"]), record
        assert record["pid"] in {executor_pid, server_pid}, record
    assert any(
        record["pid"] == server_pid and record["port"] == server_port
        for record in guard_binds
    ), guard_binds
    expected_guard_processes = (
        {executor_pid, server_pid}
        | {int(pid) for pid in census}
        | set(engine_guard_pids)
    )
    assert set(guard_starts) == expected_guard_processes, (
        sorted(guard_starts.items()),
        sorted(expected_guard_processes),
    )

    # The independent fresh-process strict verification of the exact
    # authoritative V3 truth: the fresh V3 reader's strictly reopened
    # occurrence — two identical strict reads over unchanged tables,
    # already proven equal to the executor's own strict observation on
    # every shared field — carries exactly the synthetic parent
    # identity/status/attempt/lease/input facts
    # (``_V3_06A_EXPECTED_V3_PARENT``) and, for the appended rows, the
    # exact sequence-1 ``(prepare, intent)`` record semantics with the
    # service-minted key shapes — plus, for the one 06D completion
    # success row, the exact legal sequence-2 ``(prepare, completed)``
    # record bound to that intent — and, for the two 06E spawn rows,
    # the exact two-row C3C baseline or the exact three-row prefix
    # whose sequence-3 ``(spawn, intent)`` record binds that
    # completion — so nothing the former in-process facade read
    # checked is lost. This module's 06A section holds no
    # parent-process ``trader.persistence`` import of any kind.
    assert v3_reader_payload["parent"] == _V3_06A_EXPECTED_V3_PARENT
    if mode == "complete-success":
        # The 06D success row's strict reader agrees on the exact
        # two-row prefix: the unchanged sequence-1 intent row (the
        # same fixed semantics as the single-row modes below) plus the
        # one legal sequence-2 completion bound to it — the exact
        # predecessor pair, attempt/time semantics, both minted key
        # shapes, and the fixed three-entry evidence whose manifest
        # entry is exactly the one committed manifest the reader
        # itself observed.
        (
            reader_intent_row,
            reader_completed_row,
        ) = v3_reader_payload["checkpoints"]
        assert reader_intent_row["sequence"] == 1
        assert reader_intent_row["phase"] == "prepare"
        assert reader_intent_row["kind"] == "intent"
        assert reader_intent_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert reader_intent_row["parent_job_id"] == _V3_06A_JOB_ID
        assert reader_intent_row["authorized_attempt_count"] == 1
        assert reader_intent_row["occurred_at"] == (
            _V3_06A_OCCURRED_AT.isoformat()
        )
        assert reader_intent_row["predecessor_checkpoint_id"] is None
        assert reader_intent_row["predecessor_fingerprint"] is None
        assert reader_intent_row["evidence"] == [
            {
                "ref": _V3_06A_EVIDENCE_REF,
                "sha256": _V3_06A_EVIDENCE_SHA256,
            }
        ]
        assert reader_intent_row["idempotency_key_shape_ok"] is True
        assert reader_intent_row["operation_key_shape_ok"] is True
        assert reader_intent_row["checkpoint_id"] == (
            v3_after["checkpoints"][0]["checkpoint_id"]
        )
        assert reader_intent_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][0]["semantic_fingerprint"]
        )
        assert reader_completed_row["sequence"] == 2
        assert reader_completed_row["phase"] == "prepare"
        assert reader_completed_row["kind"] == "completed"
        assert reader_completed_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert reader_completed_row["parent_job_id"] == _V3_06A_JOB_ID
        assert reader_completed_row["authorized_attempt_count"] == 1
        assert reader_completed_row["occurred_at"] == (
            _V3_06A_OCCURRED_AT.isoformat()
        )
        assert reader_completed_row["predecessor_checkpoint_id"] == (
            reader_intent_row["checkpoint_id"]
        )
        assert reader_completed_row["predecessor_fingerprint"] == (
            reader_intent_row["semantic_fingerprint"]
        )
        assert reader_completed_row["operation_key_shape_ok"] is True
        assert reader_completed_row["completion_key_shape_ok"] is True
        assert reader_completed_row["checkpoint_id"] == (
            v3_after["checkpoints"][1]["checkpoint_id"]
        )
        assert reader_completed_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][1]["semantic_fingerprint"]
        )
        reader_completed_evidence = reader_completed_row["evidence"]
        assert len(reader_completed_evidence) == 3
        assert reader_completed_evidence[0]["ref"].startswith(
            _V3_06C_PROOF_ID_PREFIX
        )
        assert reader_completed_evidence[1] == {
            "ref": v3_reader_payload["manifest"]["manifest_id"],
            "sha256": v3_reader_payload["manifest"]["manifest_fingerprint"],
        }
    elif mode == "spawn-success":
        # The 06E success row's strict reader agrees on the exact
        # three-row prefix: the unchanged sequence-1 intent row (the
        # same fixed semantics as the single-row modes below), the one
        # legal C3C sequence-2 completion bound to it, and the one
        # legal C4A sequence-3 (spawn, intent) row bound to that
        # completion — the exact sequence-2 predecessor pair, the
        # attempt/time semantics, both minted key shapes, and the
        # fixed five-entry evidence in order: the sequence-2
        # completion record, the genuine proof (exactly the sequence-2
        # row's own proof entry), the one committed manifest the
        # reader itself observed, the committed work plan (exactly the
        # sequence-2 row's own work-plan entry), and the derived spawn
        # descriptor (the descriptor derivation contract the c4a
        # service itself re-proves at every boundary it owns) — with
        # the complete five-entry evidence tuple read back exactly and
        # in order, equal entry-for-entry to the parent-side observed
        # spawn evidence, so the descriptor id/fingerprint at index 4
        # is read back exactly as the durable row carries it.
        (
            reader_intent_row,
            reader_completed_row,
            reader_spawn_row,
        ) = v3_reader_payload["checkpoints"]
        assert reader_intent_row["sequence"] == 1
        assert reader_intent_row["phase"] == "prepare"
        assert reader_intent_row["kind"] == "intent"
        assert reader_intent_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert reader_intent_row["parent_job_id"] == _V3_06A_JOB_ID
        assert reader_intent_row["authorized_attempt_count"] == 1
        assert reader_intent_row["occurred_at"] == (
            _V3_06A_OCCURRED_AT.isoformat()
        )
        assert reader_intent_row["predecessor_checkpoint_id"] is None
        assert reader_intent_row["predecessor_fingerprint"] is None
        assert reader_intent_row["evidence"] == [
            {
                "ref": _V3_06A_EVIDENCE_REF,
                "sha256": _V3_06A_EVIDENCE_SHA256,
            }
        ]
        assert reader_intent_row["idempotency_key_shape_ok"] is True
        assert reader_intent_row["operation_key_shape_ok"] is True
        assert reader_completed_row["sequence"] == 2
        assert reader_completed_row["phase"] == "prepare"
        assert reader_completed_row["kind"] == "completed"
        assert reader_completed_row["predecessor_checkpoint_id"] == (
            reader_intent_row["checkpoint_id"]
        )
        assert reader_completed_row["predecessor_fingerprint"] == (
            reader_intent_row["semantic_fingerprint"]
        )
        assert reader_completed_row["operation_key_shape_ok"] is True
        assert reader_completed_row["completion_key_shape_ok"] is True
        assert reader_spawn_row["sequence"] == 3
        assert reader_spawn_row["phase"] == "spawn"
        assert reader_spawn_row["kind"] == "intent"
        assert reader_spawn_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert reader_spawn_row["parent_job_id"] == _V3_06A_JOB_ID
        assert reader_spawn_row["authorized_attempt_count"] == 1
        assert reader_spawn_row["occurred_at"] == (
            _V3_06A_OCCURRED_AT.isoformat()
        )
        assert reader_spawn_row["predecessor_checkpoint_id"] == (
            reader_completed_row["checkpoint_id"]
        )
        assert reader_spawn_row["predecessor_fingerprint"] == (
            reader_completed_row["semantic_fingerprint"]
        )
        assert reader_spawn_row["operation_key_shape_ok"] is True
        assert reader_spawn_row["spawn_key_shape_ok"] is True
        assert reader_spawn_row["checkpoint_id"] == (
            v3_after["checkpoints"][2]["checkpoint_id"]
        )
        assert reader_spawn_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][2]["semantic_fingerprint"]
        )
        reader_spawn_evidence = reader_spawn_row["evidence"]
        assert len(reader_spawn_evidence) == 5
        assert reader_spawn_evidence[0] == {
            "ref": reader_completed_row["checkpoint_id"],
            "sha256": reader_completed_row["semantic_fingerprint"],
        }
        assert reader_spawn_evidence[1]["ref"].startswith(
            _V3_06C_PROOF_ID_PREFIX
        )
        assert reader_spawn_evidence[2] == {
            "ref": v3_reader_payload["manifest"]["manifest_id"],
            "sha256": v3_reader_payload["manifest"]["manifest_fingerprint"],
        }
        assert len(reader_spawn_evidence[3]["sha256"]) == 64
        assert set(reader_spawn_evidence[3]["sha256"]) <= set(
            "0123456789abcdef"
        )
        assert reader_spawn_evidence[4]["ref"].startswith(
            _V3_06E_DESCRIPTOR_ID_PREFIX
        )
        assert len(reader_spawn_evidence[4]["ref"]) == (
            len(_V3_06E_DESCRIPTOR_ID_PREFIX) + 64
        )
        assert len(reader_spawn_evidence[4]["sha256"]) == 64
        assert set(reader_spawn_evidence[4]["sha256"]) <= set(
            "0123456789abcdef"
        )
        reader_completed_evidence = reader_completed_row["evidence"]
        assert len(reader_completed_evidence) == 3
        assert reader_spawn_evidence[1] == reader_completed_evidence[0]
        assert reader_spawn_evidence[3] == reader_completed_evidence[2]
        assert reader_spawn_evidence == spawn_evidence
    elif mode == "spawn-fence":
        # The 06E fence row's strict reader agrees on the exact
        # two-row prefix with the same explicit distinction: the
        # sequence-2 (prepare, completed) row is the genuine preceding
        # C3C write inside the task process, and the C4A issuance made
        # zero writes — no sequence-3 or later row exists.
        (
            reader_intent_row,
            reader_completed_row,
        ) = v3_reader_payload["checkpoints"]
        assert reader_intent_row["sequence"] == 1
        assert reader_intent_row["phase"] == "prepare"
        assert reader_intent_row["kind"] == "intent"
        assert reader_intent_row["checkpoint_id"] == (
            v3_after["checkpoints"][0]["checkpoint_id"]
        )
        assert reader_intent_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][0]["semantic_fingerprint"]
        )
        assert reader_completed_row["sequence"] == 2
        assert reader_completed_row["phase"] == "prepare"
        assert reader_completed_row["kind"] == "completed"
        assert reader_completed_row["predecessor_checkpoint_id"] == (
            reader_intent_row["checkpoint_id"]
        )
        assert reader_completed_row["predecessor_fingerprint"] == (
            reader_intent_row["semantic_fingerprint"]
        )
        assert reader_completed_row["operation_key_shape_ok"] is True
        assert reader_completed_row["completion_key_shape_ok"] is True
        assert reader_completed_row["checkpoint_id"] == (
            v3_after["checkpoints"][1]["checkpoint_id"]
        )
        assert reader_completed_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][1]["semantic_fingerprint"]
        )
    elif expect_intent or mode in ("persist-invalid", "proof-rejection"):
        (reader_row,) = v3_reader_payload["checkpoints"]
        assert reader_row["sequence"] == 1
        assert reader_row["phase"] == "prepare"
        assert reader_row["kind"] == "intent"
        assert reader_row["occurrence_id"] == _V3_06A_OCCURRENCE_ID
        assert reader_row["parent_job_id"] == _V3_06A_JOB_ID
        assert reader_row["authorized_attempt_count"] == 1
        assert reader_row["occurred_at"] == _V3_06A_OCCURRED_AT.isoformat()
        assert reader_row["predecessor_checkpoint_id"] is None
        assert reader_row["predecessor_fingerprint"] is None
        assert reader_row["evidence"] == [
            {
                "ref": _V3_06A_EVIDENCE_REF,
                "sha256": _V3_06A_EVIDENCE_SHA256,
            }
        ]
        assert reader_row["idempotency_key_shape_ok"] is True
        assert reader_row["operation_key_shape_ok"] is True
        assert reader_row["checkpoint_id"] == (
            v3_after["checkpoints"][0]["checkpoint_id"]
        )
        assert reader_row["semantic_fingerprint"] == (
            v3_after["checkpoints"][0]["semantic_fingerprint"]
        )
    else:
        assert v3_reader_payload["checkpoints"] == []

    # Cross-layer invariance and the no-secret/no-semantic-claim rules
    # (boolean-first assertions only, the frozen 05F rule): no surface
    # carries the forbidden GREEN semantic token, the fixture secret,
    # or the synthetic claim token.
    scenario_surfaces = (
        executor.stdout
        + executor.stderr
        + prefect_reader.stdout
        + prefect_reader.stderr
        + v3_reader.stdout
        + v3_reader.stderr
        + json.dumps(executor_payload)
        + json.dumps(prefect_reader_payload)
        + json.dumps(v3_reader_payload)
        + guard_text
    )
    for banned, label in (
        ("GREEN", "GREEN semantic token"),
        (FIXTURE_SECRET, "secret marker"),
        (_V3_06A_CLAIM_TOKEN, "synthetic claim token"),
    ):
        marker_present = banned in scenario_surfaces
        assert not marker_present, (
            "a V3-06A scenario surface carried the forbidden " + label
            + "; the full surface is suppressed"
        )
    assert Path.cwd() == _MODULE_IMPORT_CWD

    return {
        "executor": executor_payload,
        "prefect_reader": prefect_reader_payload,
        "v3_reader": v3_reader_payload,
    }


def _v3_06a_scenario_root_setup(
    tmp_path, name: str
) -> tuple:
    """The frozen fresh-root setup of every V3-06A row; caller cleans up.

    Returns ``(state_root, isolated_cwd, reader_cwd, executor_start,
    db_path, v3_db_path)`` after proving the physical store separation
    on resolved paths only (the 05B rule): inside the OS temp
    directory, outside the checkout — disjoint from the repo ``data/``
    tree and the domain DB without enumerating, statting, or opening
    anything inside them.
    """

    state_root = tmp_path / name
    state_root.mkdir()
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(
        Path(tempfile.gettempdir()).resolve()
    ), resolved_state_root
    assert not resolved_state_root.is_relative_to(
        PROJECT_ROOT.resolve()
    ), resolved_state_root
    (state_root / _TEST_PROFILE_FILE_NAME).write_text(
        _TEST_PROFILE_FILE_BODY, encoding="utf-8"
    )
    isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
    isolated_cwd.mkdir()
    reader_cwd = state_root / "reader-cwd"
    reader_cwd.mkdir()
    executor_start = tmp_path / (name + "-executor-start")
    executor_start.mkdir()
    fixture_path = PROJECT_ROOT / _V3_06A_FIXTURE_RELATIVE_PATH
    assert fixture_path.is_file(), fixture_path
    db_path = state_root / _V3_05F_DB_FILE_NAME
    v3_db_path = state_root / _V3_06A_V3_DB_FILE_NAME
    return (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    )


@requires_prefect_poc
def test_v3_06a_typed_sidecar_port_success_appends_one_prepare_intent(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06A success row, complete: one fresh temporary Prefect
    # root/SQLite/profile/empty cwd plus one freshly initialized
    # isolated V3 SQLite store; one synthetic ``daily-review-sidecar``
    # flow/deployment/schedule; exactly one scheduled run materialized
    # inside the bounded window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle whose single flow-run
    # process calls the injected typed application port exactly once —
    # reconstructing only the exact isolated V3 ``CandidateStore`` the
    # test-owned request names and invoking the existing
    # ``SidecarNextIntentIssuanceService.issue_next_intent`` once
    # through the strict ``DailyReviewSidecarRepository`` port. The
    # authoritative V3 result: the strictly reopened occurrence keeps
    # the same parent DomainJob identity, status RUNNING, and
    # attempt/lease; the checkpoint prefix advances exactly from 0 to
    # the one sequence-1 (prepare, intent) row; the Kernel continuation
    # projection is reconcile_or_prove_current_phase_effect for
    # prepare; and the semantic outcome remains absent/UNKNOWN — never
    # GREEN — with nothing executing PREPARE, publishing a manifest,
    # appending a completed checkpoint, or continuing to another phase.
    # The DomainJob stays RUNNING under its pre-established isolated
    # test owner the whole time. Nothing here claims or infers any
    # semantic outcome from Prefect's terminal COMPLETED states.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06A typed Prefect sidecar application-port execution is "
            "Linux-only (requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "typed-port-success-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="success",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "issue",
        "prefect_runtime": "available",
    }
    assert executor_payload["v3_before"]["parent_digest"] == (
        executor_payload["v3_after"]["parent_digest"]
    )


@requires_prefect_poc
def test_v3_06b_prefect_run_persists_one_prepare_manifest(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06B prepare-manifest persistence row: the identical bounded
    # scheduled one-cycle path of the V3-06A success row — one fresh
    # temporary Prefect root/SQLite/profile/empty cwd plus one freshly
    # initialized isolated V3 SQLite store, one synthetic
    # ``daily-review-sidecar-prepare-persist`` flow/deployment/schedule,
    # and exactly one scheduled run materialized inside the bounded
    # window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — but
    # with the typed request asking the injected application port to
    # persist the one prepare manifest behind the already-issued
    # sequence-1 (prepare, intent) checkpoint. The authoritative V3
    # result proven here: the strictly observed pre-run manifest is
    # absent, the post-run manifest is present, and the parent DomainJob
    # digest is exactly unchanged — persistence appends its manifest
    # without rewriting any parent identity/status/attempt fact. The
    # shared scenario helper already proves the strict reader equality,
    # checkpoint/table-count, terminal-state, and no-leak invariants
    # for this mode.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06B Prefect prepare-manifest persistence is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-manifest-persist-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="persist-success",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "persist_prepare",
        "prefect_runtime": "available",
    }
    assert executor_payload["v3_before"]["manifest"]["present"] is False
    assert executor_payload["v3_after"]["manifest"]["present"] is True
    assert executor_payload["v3_before"]["parent_digest"] == (
        executor_payload["v3_after"]["parent_digest"]
    )


@requires_prefect_poc
def test_v3_06b_prefect_replay_keeps_one_prepare_manifest(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06B prepare-manifest replay/idempotence row: the identical
    # bounded scheduled two-cycle path of the V3-06A replay row — a
    # second one-shot scheduler materialization and a second bounded
    # ``Runner.start(run_once=True)`` cycle against the same isolated
    # Prefect root and the same isolated V3 store — with the typed
    # request asking the injected application port to persist the one
    # prepare manifest behind the already-issued sequence-1 (prepare,
    # intent) checkpoint. The authoritative V3 result proven here: the
    # manifest strictly observed between the two cycles equals the
    # manifest observed after them — the same manifest identity and
    # fingerprint, never a second manifest — and the parent DomainJob
    # digest is exactly unchanged across the whole replay. The shared
    # scenario helper already proves the one manifest table row, the
    # fresh reader agreement, and every other replay invariant for
    # this mode.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06B Prefect prepare-manifest replay is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-manifest-replay-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="persist-replay",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=2,
            expected_engine_processes=2,
            expected_listener_refusals=2,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "persist_prepare",
        "prefect_runtime": "available",
    }
    v3_after = executor_payload["v3_after"]
    v3_after_first_cycle = executor_payload["v3_after_first_cycle"]
    assert v3_after_first_cycle["manifest"] == v3_after["manifest"]
    assert executor_payload["v3_before"]["parent_digest"] == (
        executor_payload["v3_after"]["parent_digest"]
    )


@requires_prefect_poc
def test_v3_06b_invalid_assembly_result_rejects_without_persisting(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06B controlled-rejection row: the identical bounded
    # scheduled one-cycle path of the V3-06B persistence row — one
    # fresh temporary Prefect root/SQLite/profile/empty cwd plus one
    # freshly initialized isolated V3 SQLite store, one synthetic
    # ``daily-review-sidecar-prepare-persist`` flow/deployment/schedule,
    # and exactly one scheduled run materialized inside the bounded
    # window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — but with the typed request
    # asking the injected
    # application port to persist a prepare manifest assembled from a
    # controlled invalid result. The port rejects the invalid
    # assembly: the flow and its sole task become terminal FAILED,
    # and the authoritative V3 result proven here is that nothing is
    # persisted from the rejected result — the strictly observed
    # checkpoint list and occurrence digest are exactly unchanged,
    # the parent DomainJob digest is exactly unchanged, and the
    # prepare manifest stays absent both before and after the
    # rejected attempt. No business failure and no semantic outcome
    # is inferred from the terminal FAILED states. The shared
    # scenario helper already proves the FAILED state is operational
    # only, the one sequence-1 (prepare, intent) row remains the only
    # checkpoint, the fresh strict reader agrees, and the manifest
    # table row count stays zero for this mode.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06B Prefect prepare-manifest invalid-assembly "
            "rejection is Linux-only (requires sys.platform == "
            "'linux'; got " + repr(sys.platform) + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-manifest-invalid-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="persist-invalid",
            expected_terminal_state_type=(
                _V3_06A_TERMINAL_FAILURE_STATE_TYPE
            ),
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "persist_prepare_invalid_result",
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["checkpoints"] == v3_after["checkpoints"]
    assert v3_before["occurrence_digest"] == v3_after["occurrence_digest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]
    assert v3_before["manifest"]["present"] is False
    assert v3_after["manifest"]["present"] is False


@requires_prefect_poc
def test_v3_06c_prefect_prepare_effect_proof_succeeds_without_mutation(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06C prepare-effect-proof success row: the identical bounded
    # scheduled one-cycle path of the V3-06B persistence row — one fresh
    # temporary Prefect root/SQLite/profile/empty cwd plus one freshly
    # initialized isolated V3 SQLite store, one synthetic
    # ``daily-review-sidecar-prepare-effect-proof`` flow/deployment/
    # schedule, and exactly one scheduled run materialized inside the
    # bounded window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — but the executor's
    # pre-schedule seed issues the sequence-1 (prepare, intent) row AND
    # commits exactly one real c2b manifest through the genuine
    # producer/assembler/persistence-service chain before any Prefect
    # run exists, and the typed request then asks the injected
    # read-only application port to verify that committed prepare
    # effect: the real c3b ``SidecarPrepareEffectVerifier`` runs inside
    # the port over a narrow source whose occurrence and manifest reads
    # come from the real isolated repository and whose only synthetic
    # input is the one immutable evidence bundle bound to that exact
    # durable INTENT. The authoritative V3 result proven here: the
    # whole durable truth — parent DomainJob digest, complete
    # occurrence digest, exact checkpoint list, Kernel continuation
    # projection, and the committed manifest identity — is completely
    # unchanged before/after the proof flow (the shared scenario
    # helper proves every equality plus the fresh strict reader's
    # agreement), and the flow's only exposure is the five fixed safe
    # identifiers — proof id, proof fingerprint, and the verified
    # manifest/intent binding — which the executor observes through the
    # one terminal flow-run result and cross-checks against the durable
    # store. The synthetic evidence bytes are test fixture data only;
    # they are never a production source or a new persistence
    # authority, and the proof appends no checkpoint, completes no
    # phase, and infers no semantic outcome: Prefect COMPLETED is
    # operational evidence only.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06C Prefect prepare-effect-proof success is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-effect-proof-success-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="proof-success",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06C_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["occurrence_digest"] == v3_after["occurrence_digest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]


@requires_prefect_poc
def test_v3_06c_missing_evidence_rejection_fails_closed_without_mutation(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06C missing-evidence rejection row: the identical bounded
    # scheduled one-cycle path and pre-schedule seed of the 06C success
    # row — one fresh temporary Prefect root/SQLite/profile/empty cwd
    # plus one freshly initialized isolated V3 SQLite store carrying
    # the valid sequence-1 (prepare, intent) row and exactly one real
    # c2b-persisted manifest, one synthetic
    # ``daily-review-sidecar-prepare-effect-proof`` flow/deployment/
    # schedule, and exactly one scheduled run materialized inside the
    # bounded window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — but the typed request
    # carries the one controlled missing-evidence mode: the narrow
    # source's evidence read returns the controlled missing bundle only
    # for the exact bound intent (every occurrence/manifest read stays
    # a real durable read), the real unchanged c3b verifier is called
    # exactly once, and its existing
    # ``SidecarPrepareEffectProofRejection`` propagates so the flow and
    # its sole task terminate FAILED with no retry. The authoritative
    # V3 result proven here: the one fixed missing-bundle rejection
    # classification is verified shape-safely — only the fixed
    # exception class name plus one boolean fixed-text equality, never
    # the exception message or any arbitrary result — and the whole
    # durable truth (parent DomainJob digest, complete occurrence
    # digest, exact checkpoint list, Kernel continuation projection,
    # and the one committed manifest identity) is completely unchanged
    # before/after the rejected proof, with the fresh strict reader in
    # agreement. No business failure and no semantic outcome is
    # inferred from the terminal FAILED states; Prefect FAILED is
    # operational evidence only.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06C Prefect prepare-effect-proof rejection is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-effect-proof-rejection-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="proof-rejection",
            expected_terminal_state_type=(
                _V3_06A_TERMINAL_FAILURE_STATE_TYPE
            ),
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06C_MISSING_EVIDENCE_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["checkpoints"] == v3_after["checkpoints"]
    assert v3_before["occurrence_digest"] == v3_after["occurrence_digest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]


@requires_prefect_poc
def test_v3_06d_prefect_prepare_completion_commits_one_legal_sequence2_row(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06D prepare-completion success row: the identical bounded
    # scheduled one-cycle path and pre-schedule seed of the 06C success
    # row — one fresh temporary Prefect root/SQLite/profile/empty cwd
    # plus one freshly initialized isolated V3 SQLite store carrying
    # the valid sequence-1 (prepare, intent) row and exactly one real
    # c2b-persisted manifest, one synthetic
    # ``daily-review-sidecar-prepare-completion`` flow/deployment/
    # schedule, and exactly one scheduled run materialized inside the
    # bounded window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — with the typed request
    # asking the injected proof-gated application port to complete the
    # prepare phase: inside the one task's process the real c3b
    # verifier mints the genuine proof over the same narrow read-only
    # source, and the exact in-memory minted proof plus the
    # ownership/time capability go straight to the real c3c
    # ``SidecarPrepareCompletionService.complete_prepare`` through the
    # open store's strict repository port. The authoritative V3 result
    # proven here: exactly two checkpoints — the unchanged sequence-1
    # intent row plus exactly one legal sequence-2 (prepare,
    # completed) append bound to the original intent through the exact
    # predecessor pair, attempt-one authorization, fixed occurrence
    # time, both minted key shapes, and the fixed three-entry evidence
    # whose manifest entry is exactly the one unchanged committed
    # manifest (never a second manifest) — the DomainJob keeps its
    # exact identity/attempt/lease facts, the semantic outcome stays
    # absent (never GREEN), the Kernel continuation projection is
    # exactly the deterministic prefix-2 cell with NO sequence-3 or
    # later row ever created, and the flow's only exposure — the fixed
    # safe classification tuple the dedicated 06D flow persists —
    # binds exactly the durable sequence-2 checkpoint id and semantic
    # fingerprint. The fresh strict post-exit V3 reader agrees on the
    # whole two-row prefix (the shared scenario helper proves every
    # equality), and Prefect COMPLETED is operational evidence only:
    # the minted proof, its verifier capability, the completion
    # request, and the full c3c result never cross Prefect
    # serialization — only the fixed safe tuple does.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06D Prefect prepare-completion success is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-completion-success-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="complete-success",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06D_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]
    assert v3_after["parent"]["attempt_count"] == 1
    assert v3_after["parent"]["lease_until"] == (
        _V3_06A_LEASE_UNTIL.isoformat()
    )
    assert v3_after["parent"]["status"] == "running"


@requires_prefect_poc
def test_v3_06d_lease_fence_completion_rejects_zero_write_with_completed_states(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06D lease-fence rejection row: the identical bounded
    # scheduled one-cycle path and pre-schedule seed of the 06D success
    # row, with the typed request carrying the one lease-fence mode.
    # The port derives this row's occurrence time from the strictly
    # read durable ``lease_until`` of the occurrence's parent job
    # (never the request file's own valid leased instant — that value
    # alone would have committed), so the unchanged real repository
    # fence inside the unchanged real c3c service alone yields the
    # existing ``ownership_or_time_fence_rejected`` disposition
    # (equality at the lease boundary, no grace window). The
    # authoritative V3 result proven here: the zero-write outcome —
    # the checkpoint prefix stays exactly the unchanged sequence-1
    # (prepare, intent) row, the one committed manifest, the whole
    # strictly decoded occurrence digest, the Kernel continuation
    # projection, and the DomainJob identity/attempt/lease facts are
    # all identical before/after — and the flow's only exposure is the
    # fixed safe classification tuple carrying exactly the fence
    # disposition with the two fixed absent-identifier literals. The
    # rejection is a typed disposition RETURNED through the port,
    # never a raised failure: both the flow run and its sole task are
    # operationally terminal COMPLETED (one attempt each), the fresh
    # strict post-exit V3 reader agrees on the unchanged durable truth
    # (the shared scenario helper proves every equality), and no
    # business failure and no semantic outcome is inferred from the
    # COMPLETED states.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06D Prefect prepare-completion lease fence is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "prepare-completion-lease-fence-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="complete-fence",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06D_FENCE_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["checkpoints"] == v3_after["checkpoints"]
    assert v3_before["occurrence_digest"] == v3_after["occurrence_digest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]
    assert v3_after["parent"]["attempt_count"] == 1
    assert v3_after["parent"]["lease_until"] == (
        _V3_06A_LEASE_UNTIL.isoformat()
    )
    assert v3_after["parent"]["status"] == "running"


@requires_prefect_poc
def test_v3_06e_prefect_spawn_intent_commits_one_legal_sequence3_row(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06E spawn-intent success row: the identical bounded
    # scheduled one-cycle path and pre-schedule seed of the 06C/06D
    # rows — one fresh temporary Prefect root/SQLite/profile/empty cwd
    # plus one freshly initialized isolated V3 SQLite store carrying
    # the valid sequence-1 (prepare, intent) row and exactly one real
    # c2b-persisted manifest, one synthetic
    # ``daily-review-sidecar-spawn-intent`` flow/deployment/schedule,
    # and exactly one scheduled run materialized inside the bounded
    # window and consumed by exactly one bounded
    # ``Runner.start(run_once=True)`` cycle — with the typed request
    # asking the injected proof-gated application port to issue the
    # spawn intent: inside the one task's process the real c3b
    # verifier mints the genuine proof over the same narrow read-only
    # source, the real c3c ``complete_prepare`` makes exactly one
    # genuine sequence-2 PREPARE COMPLETED write, the port strictly
    # observes that legal sequence-2 checkpoint as the C4A baseline,
    # and the exact original in-memory completion object goes straight
    # to the real c4a
    # ``SidecarSpawnIntentIssuanceService.issue_spawn_intent`` through
    # the open store's strict repository port — the whole chain never
    # crossing any Prefect parameter, result, or state payload. The
    # authoritative V3 result proven here: exactly three checkpoints —
    # the unchanged sequence-1 intent row, the C3C sequence-2
    # completion, and exactly one legal sequence-3 (spawn, intent)
    # append bound to that completion through the exact predecessor
    # pair, attempt-one authorization, fixed occurrence time, both
    # minted key shapes, and the fixed five-entry ordered evidence
    # (completion record, genuine proof, the one unchanged committed
    # manifest, work plan, derived descriptor) — the DomainJob keeps
    # its exact identity/attempt/lease facts, the semantic outcome
    # stays absent (never GREEN), the Kernel continuation projection is
    # exactly the deterministic prefix-3 cell with NO sequence-4 or
    # later row ever created, and the flow's only exposure — the fixed
    # safe classification tuple the dedicated 06E flow persists —
    # binds exactly the durable sequence-3 checkpoint id and semantic
    # fingerprint. The fresh strict post-exit V3 reader agrees on the
    # whole three-row prefix, and Prefect COMPLETED is operational
    # evidence only.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06E Prefect spawn-intent success is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "spawn-intent-success-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="spawn-success",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06E_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]
    assert v3_after["parent"]["attempt_count"] == 1
    assert v3_after["parent"]["lease_until"] == (
        _V3_06A_LEASE_UNTIL.isoformat()
    )
    assert v3_after["parent"]["status"] == "running"


@requires_prefect_poc
def test_v3_06e_lease_fence_spawn_intent_rejects_zero_write_after_c3c_sequence2(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06E C4A lease-fence rejection row: the identical bounded
    # scheduled one-cycle path and pre-schedule seed of the 06E success
    # row, with the typed request carrying the one lease-fence mode.
    # The port first establishes and strictly observes the same real
    # prefix-2+manifest baseline via the real c3b verifier and exactly
    # one real c3c ``complete_prepare`` call (the genuine preceding
    # sequence-2 write, made with the request's valid leased instant),
    # then passes the exact original completion object — with the C4A
    # occurrence time derived from the strictly read durable
    # ``lease_until`` of the parent job — to the unchanged real c4a
    # service, whose unchanged real repository fence alone yields the
    # existing ``ownership_or_time_fence_rejected`` zero-write
    # classification (equality at the lease boundary, no grace
    # window). The authoritative V3 result proven here, with the
    # distinction explicit: the durable chain ends at exactly TWO rows
    # because sequence-2 is the preceding C3C write made inside the
    # same task process — the C4A issuance itself made ZERO writes —
    # so the checkpoint prefix, the one committed manifest, the Kernel
    # continuation projection (exactly the deterministic prefix-2
    # cell), and the DomainJob identity/attempt/lease facts stand as
    # the C4A baseline, and the flow's only exposure is the fixed safe
    # classification tuple carrying exactly the fence disposition with
    # the two fixed absent-identifier literals. The rejection is a
    # typed disposition RETURNED through the port, never a raised
    # failure: both the flow run and its sole task are operationally
    # terminal COMPLETED (one attempt each), the fresh strict post-exit
    # V3 reader agrees on the durable truth, and no business failure
    # and no semantic outcome is inferred from the COMPLETED states.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06E Prefect spawn-intent lease fence is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "spawn-intent-lease-fence-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="spawn-fence",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag means an exact owned process could
        # not be proven reaped: the scenario has already failed with
        # fixed PID/state facts, and this temporary root is
        # deliberately preserved as evidence instead of being removed
        # while possibly still in use.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": _V3_06E_FENCE_PORT_MODE,
        "prefect_runtime": "available",
    }
    v3_before = executor_payload["v3_before"]
    v3_after = executor_payload["v3_after"]
    assert v3_before["manifest"]["present"] is True
    assert v3_after["manifest"] == v3_before["manifest"]
    assert v3_before["parent_digest"] == v3_after["parent_digest"]
    assert v3_after["parent"]["attempt_count"] == 1
    assert v3_after["parent"]["lease_until"] == (
        _V3_06A_LEASE_UNTIL.isoformat()
    )
    assert v3_after["parent"]["status"] == "running"


@requires_prefect_poc
def test_v3_06a_typed_sidecar_port_controlled_failure_leaves_v3_unchanged(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06A controlled application-failure row: the identical
    # bounded scheduled path in its own fresh temporary Prefect root
    # and isolated V3 store, with the one fixed, non-sensitive,
    # test-owned controlled failure raised by the typed port before any
    # store reconstruction or service call. The flow and its sole task
    # become terminal FAILED with no operational retry (exactly one
    # task-run row, run_count 1), and the V3 store reopens with the
    # exact pre-call DomainJob, transition chain, checkpoint prefix,
    # continuation projection, and semantic projection unchanged — no
    # business failure and no semantic outcome is inferred from the
    # terminal FAILED states.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06A typed Prefect sidecar application-port controlled "
            "failure is Linux-only (requires sys.platform == 'linux'; "
            "got " + repr(sys.platform) + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "typed-port-failure-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="failure",
            expected_terminal_state_type=(
                _V3_06A_TERMINAL_FAILURE_STATE_TYPE
            ),
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag preserves the temporary root as
        # evidence for the retained owned process.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "controlled_failure",
        "prefect_runtime": "available",
    }


@requires_prefect_poc
def test_v3_06a_typed_sidecar_port_replay_returns_the_exact_existing_intent(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06A replay/idempotence row: the same typed request is
    # invoked again under a second bounded scheduled run — a second
    # one-shot scheduler materialization and a second bounded
    # ``Runner.start(run_once=True)`` cycle against the same isolated
    # Prefect root and the same isolated V3 store — and Prefect reports
    # its own second operational completion (two flow-run rows and two
    # task-run rows, both terminal COMPLETED, one attempt each, two
    # engine children, two control-channel refusals). The
    # service/repository idempotency contract holds: the strictly
    # reopened occurrence still carries exactly one checkpoint row,
    # with the same checkpoint id and semantic fingerprint observed
    # between the two cycles and after them, the same occurrence
    # digest, and the unchanged DomainJob/checkpoint/continuation
    # truth — no second intent and no business attempt appears. This is
    # exact-replay operational evidence only, never a claimed/RUNNING
    # crash-recovery or cadence claim.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06A typed Prefect sidecar application-port replay is "
            "Linux-only (requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "typed-port-replay-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="replay",
            expected_terminal_state_type=_V3_06A_TERMINAL_STATE_TYPE,
            cycles=2,
            expected_engine_processes=2,
            expected_listener_refusals=2,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag preserves the temporary root as
        # evidence for the retained owned process.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "issue",
        "prefect_runtime": "available",
    }
    v3_after = executor_payload["v3_after"]
    v3_first = executor_payload["v3_after_first_cycle"]
    assert v3_after["occurrence_digest"] == v3_first["occurrence_digest"]
    assert v3_after["checkpoints"][0]["checkpoint_id"] == (
        v3_first["checkpoints"][0]["checkpoint_id"]
    )
    assert v3_after["checkpoints"][0]["semantic_fingerprint"] == (
        v3_first["checkpoints"][0]["semantic_fingerprint"]
    )


@requires_prefect_poc
def test_v3_06a_typed_sidecar_port_prefect_unavailable_fails_closed_before_invocation(
    tmp_path,
    data_open_guard,
    repo_tree_sentinel,
) -> None:
    # The V3-06A Prefect-unavailable row: a test-controlled
    # missing/unavailable Prefect runtime (the request's controlled
    # runtime marker) is reported as the one fixed fail-closed
    # operational blocker — raised by the typed port's availability
    # guard BEFORE any application-port invocation: no store
    # reconstruction, no service call, and no fallback direct
    # invocation exists anywhere in the adapter (proven statically in
    # ``test_v3_06a_fixture_module_boundary_is_frozen``: the guard
    # precedes the single service-invocation call site, and the module
    # holds exactly one service construction and one ``issue_next_intent``
    # call). The flow and its sole task become terminal FAILED, the V3
    # SQLite store and all projections are unchanged, and no Prefect
    # state is used to synthesize business truth.
    if sys.platform != "linux":
        pytest.skip(
            "V3-06A typed Prefect sidecar application-port "
            "Prefect-unavailable fail-closed row is Linux-only "
            "(requires sys.platform == 'linux'; got "
            + repr(sys.platform)
            + ")"
        )

    (
        state_root,
        isolated_cwd,
        reader_cwd,
        executor_start,
        db_path,
        v3_db_path,
    ) = _v3_06a_scenario_root_setup(
        tmp_path, "typed-port-unavailable-state-root"
    )
    cleanup_proof = _V3_05FCleanupProof()
    try:
        scenario = _run_v3_06a_typed_port_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=db_path,
            v3_db_path=v3_db_path,
            cleanup_proof=cleanup_proof,
            mode="unavailable",
            expected_terminal_state_type=(
                _V3_06A_TERMINAL_FAILURE_STATE_TYPE
            ),
            cycles=1,
            expected_engine_processes=1,
            expected_listener_refusals=1,
        )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
        # A false root_released flag preserves the temporary root as
        # evidence for the retained owned process.
    executor_payload = scenario["executor"]
    assert executor_payload["request_mode"] == {
        "port_mode": "issue",
        "prefect_runtime": "unavailable",
    }
