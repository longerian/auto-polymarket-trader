"""The two read-only fixture tasks for the scheduled V3-07H observation."""

import importlib.util
import os
import sys
from pathlib import Path

from prefect import flow, task
from prefect.states import Failed

_BINDING_MISMATCH = "BackupBindingMismatch"


def _load_backup_fixture():
    # The engine loads this entrypoint from a file, with the guard alone on
    # PYTHONPATH. Load its exact sibling without changing that path.
    path = Path(__file__).with_name("v3_07g_maintenance_backup_fixture.py")
    spec = importlib.util.spec_from_file_location("_v3_07h_backup_fixture", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("maintenance fixture entry is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_backup_fixture = _load_backup_fixture()


def _input_path(name: str) -> Path:
    home = Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
    temp_root = Path(os.environ["TMPDIR"]).resolve(strict=True)
    path = home / "maintenance-inputs" / name
    if home != temp_root or path.resolve(strict=True) != path:
        raise RuntimeError("maintenance fixture path escaped its test root")
    return path


@task(
    name="maintenance-read-scratch",
    task_run_name="maintenance-read-scratch",
    retries=0,
    persist_result=False,
)
def _verify_scratch_backup() -> None:
    conclusion = _backup_fixture.inspect_backup(
        _input_path("scratch.db"), _backup_fixture.EXPECTED_BINDING
    )
    expected = _backup_fixture.BackupReadConclusion(
        sqlite_quick_check_ok=True, fixture_binding_verified=True
    )
    if conclusion != expected:
        raise RuntimeError("unexpected maintenance fixture conclusion")


@task(
    name="maintenance-read-other",
    task_run_name="maintenance-read-other",
    retries=0,
    persist_result=False,
)
def _reject_mismatched_backup():
    try:
        _backup_fixture.inspect_backup(
            _input_path("other.db"), _backup_fixture.EXPECTED_BINDING
        )
    except _backup_fixture.BackupReadError as error:
        if (
            error.args == ("fixture_binding_mismatch",)
            and error.__cause__ is None
            and error.__context__ is None
        ):
            return Failed(name=_BINDING_MISMATCH)
    raise RuntimeError("expected the fixed maintenance binding rejection")


@flow(name="daily-review-sidecar", retries=0, persist_result=False, log_prints=False)
def maintenance_read_flow():
    _verify_scratch_backup()
    rejected = _reject_mismatched_backup(return_state=True)
    if not rejected.is_failed() or rejected.name != _BINDING_MISMATCH:
        raise RuntimeError("unexpected maintenance task state")
    return Failed()
