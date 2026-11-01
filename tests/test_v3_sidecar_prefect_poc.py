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
