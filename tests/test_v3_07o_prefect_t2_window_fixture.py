"""V3-07O kickoff-relative T-2 window characterization through Prefect."""

import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

_ENV_LOCAL_COLLECTION_SKIP_REASON = (
    "V3-07O T-2 window fixture checkout isolation: the checkout root has a "
    ".env.local node (or its presence cannot be verified), so this optional "
    "Prefect module skips before importing the shared harness or trader package"
)


def _env_local_collection_skip_reason() -> str | None:
    try:
        root = Path(__file__).resolve().parents[1].resolve(strict=True)
    except (OSError, RuntimeError):
        return _ENV_LOCAL_COLLECTION_SKIP_REASON
    try:
        os.lstat(root / ".env.local")
    except FileNotFoundError:
        return None
    except OSError:
        return _ENV_LOCAL_COLLECTION_SKIP_REASON
    return _ENV_LOCAL_COLLECTION_SKIP_REASON


_collection_skip_reason = _env_local_collection_skip_reason()
if _collection_skip_reason is not None:
    pytest.skip(_collection_skip_reason, allow_module_level=True)

from test_v3_sidecar_prefect_poc import (  # noqa: E402
    _ISOLATED_RUN_CWD_DIR_NAME,
    _TEST_PROFILE_FILE_BODY,
    _TEST_PROFILE_FILE_NAME,
    _V3_05F_DB_FILE_NAME,
    _V3_05F_FLOW_NAME,
    _V3_05F_TASK_NAME,
    PROJECT_ROOT,
    _remove_two_process_state_root,
    _run_v3_05f_bounded_execution_scenario,
    _V3_05FCleanupProof,
    data_open_auditor,  # noqa: F401
    data_open_guard,  # noqa: F401
    repo_tree_sentinel,  # noqa: F401
    requires_prefect_poc,
)

# Independently declared window edges for the fixed synthetic kickoff
# batch: every expected timestamp below is a literal, never derived by
# the same kickoff - 2h / kickoff - 60s arithmetic under observation.
# The last two rows carry ONE instant in two equivalent aware
# representations (UTC and Beijing +08:00) whose UTC-day rollover both
# window edges cross backwards at midnight.
_EXPECTED = (
    {
        "kickoff_input": "2026-12-06T12:00:00Z",
        "kickoff_utc": "2026-12-06T12:00:00Z",
        "scheduled_for_utc": "2026-12-06T10:00:00Z",
        "usable_until_utc": "2026-12-06T11:59:00Z",
    },
    {
        "kickoff_input": "2026-12-06T16:30:45-05:00",
        "kickoff_utc": "2026-12-06T21:30:45Z",
        "scheduled_for_utc": "2026-12-06T19:30:45Z",
        "usable_until_utc": "2026-12-06T21:29:45Z",
    },
    {
        "kickoff_input": "2026-12-07T00:00:00Z",
        "kickoff_utc": "2026-12-07T00:00:00Z",
        "scheduled_for_utc": "2026-12-06T22:00:00Z",
        "usable_until_utc": "2026-12-06T23:59:00Z",
    },
    {
        "kickoff_input": "2026-12-07T08:00:00+08:00",
        "kickoff_utc": "2026-12-07T00:00:00Z",
        "scheduled_for_utc": "2026-12-06T22:00:00Z",
        "usable_until_utc": "2026-12-06T23:59:00Z",
    },
)

_ROW_KEYS = frozenset(_EXPECTED[0])


def _assert_expected_rows(rows: list[dict[str, str]]) -> None:
    assert len(rows) == len(_EXPECTED)
    assert all(set(row) == _ROW_KEYS for row in rows)
    for row in rows:
        # Bounded synthetic time strings only: every observed value is
        # one fixed-length aware ISO 8601 timestamp.
        for value in row.values():
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            assert parsed.tzinfo is not None and parsed.utcoffset() is not None
    for row, expected in zip(rows, _EXPECTED, strict=True):
        assert row == expected
    # The equivalent UTC and non-UTC aware kickoff representations of
    # one instant observe identical window edges.
    assert rows[2] != rows[3]
    assert rows[2]["kickoff_utc"] == rows[3]["kickoff_utc"]
    assert rows[2]["scheduled_for_utc"] == rows[3]["scheduled_for_utc"]
    assert rows[2]["usable_until_utc"] == rows[3]["usable_until_utc"]


@requires_prefect_poc
def test_t2_window_helpers_match_fixed_utc_expectations() -> None:
    import inspect

    from fixtures.v3_07o_prefect_t2_window_fixture import (
        observe_t2_windows,
        t2_window_flow,
    )

    assert not inspect.signature(t2_window_flow).parameters
    rows = observe_t2_windows()
    _assert_expected_rows(rows)


@requires_prefect_poc
def test_t2_window_helpers_refuse_naive_kickoff() -> None:
    from fixtures.v3_07o_prefect_t2_window_fixture import _load_t2_helpers

    t2_scheduled_for, t2_usable_until = _load_t2_helpers()
    naive = datetime(2026, 12, 7, 0, 0, 0)
    with pytest.raises(ValueError, match="kickoff must be timezone-aware"):
        t2_scheduled_for(naive)
    with pytest.raises(ValueError, match="kickoff must be timezone-aware"):
        t2_usable_until(naive)


@requires_prefect_poc
def test_t2_window_entrypoint_refuses_env_local_before_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins
    import io

    from fixtures.v3_07o_prefect_t2_window_fixture import (
        T2WindowEntrypointRefused,
        _load_t2_helpers,
    )

    canary_root = tmp_path / "t2 window entrypoint canary #07o %"
    canary_root.mkdir()
    canary = canary_root / ".env.local"
    canary.write_text("INERT_V3_07O_CANARY=1\n", encoding="utf-8")
    before = canary.read_bytes()
    before_hash = hashlib.sha256(before).hexdigest()
    canary_open_attempts = 0
    trader_import_attempts = 0
    original_import = builtins.__import__
    original_builtin_open = builtins.open
    original_io_open = io.open
    original_os_open = os.open

    def refuse_canary_read(target, *args, **kwargs):
        nonlocal canary_open_attempts
        if os.path.abspath(os.fsdecode(target)) == os.path.abspath(str(canary)):
            canary_open_attempts += 1
            raise AssertionError("credential canary read was attempted")
        return original_io_open(target, *args, **kwargs)

    def refuse_builtin_open(target, *args, **kwargs):
        nonlocal canary_open_attempts
        if os.path.abspath(os.fsdecode(target)) == os.path.abspath(str(canary)):
            canary_open_attempts += 1
            raise AssertionError("credential canary read was attempted")
        return original_builtin_open(target, *args, **kwargs)

    def refuse_os_open(target, *args, **kwargs):
        nonlocal canary_open_attempts
        if os.path.abspath(os.fsdecode(target)) == os.path.abspath(str(canary)):
            canary_open_attempts += 1
            raise AssertionError("credential canary read was attempted")
        return original_os_open(target, *args, **kwargs)

    def refuse_trader_import(name, *args, **kwargs):
        nonlocal trader_import_attempts
        if name == "trader" or name.startswith("trader."):
            trader_import_attempts += 1
            raise AssertionError("trader import attempted before refusal")
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as guard:
        guard.setattr(Path, "open", refuse_canary_read)
        guard.setattr(io, "open", refuse_canary_read)
        guard.setattr(builtins, "open", refuse_builtin_open)
        guard.setattr(os, "open", refuse_os_open)
        guard.setattr(builtins, "__import__", refuse_trader_import)
        # An unverifiable checkout root is the same fixed refusal.
        with pytest.raises(T2WindowEntrypointRefused) as missing:
            _load_t2_helpers(checkout_root=canary_root / "missing")
        with pytest.raises(T2WindowEntrypointRefused) as refusal:
            _load_t2_helpers(checkout_root=canary_root)
    assert str(missing.value) == "t2_window_entrypoint_refused"
    assert str(refusal.value) == "t2_window_entrypoint_refused"
    assert canary_open_attempts == 0
    assert trader_import_attempts == 0
    assert hashlib.sha256(canary.read_bytes()).hexdigest() == before_hash
    assert canary.read_bytes() == before


@requires_prefect_poc
@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux 05F process ownership")
@pytest.mark.usefixtures("data_open_guard", "repo_tree_sentinel")
def test_scheduled_t2_window_fixture_matches_direct_helpers(
    tmp_path: Path,
) -> None:
    from fixtures.v3_07o_prefect_t2_window_fixture import observe_t2_windows

    direct_rows = observe_t2_windows()
    _assert_expected_rows(direct_rows)
    state_root = tmp_path / "t2-window-state-root"
    state_root.mkdir()
    assert state_root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert not state_root.resolve().is_relative_to(PROJECT_ROOT.resolve())
    cleanup_proof = _V3_05FCleanupProof()
    try:
        (state_root / _TEST_PROFILE_FILE_NAME).write_text(
            _TEST_PROFILE_FILE_BODY, encoding="utf-8"
        )
        isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
        reader_cwd = state_root / "reader-cwd"
        executor_start = tmp_path / "t2-window-executor-start"
        for directory in (isolated_cwd, reader_cwd, executor_start):
            directory.mkdir()

        reader_payload = _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=state_root / _V3_05F_DB_FILE_NAME,
            cleanup_proof=cleanup_proof,
            mode="t2-window",
            expected_terminal_state_type="COMPLETED",
        )

        # The existing harness's fresh independent reader observed the
        # one scheduled scenario run: the frozen flow name, exactly one
        # flow run and its single observation task, both terminal
        # COMPLETED, and the task row belonging to that flow run.
        records = reader_payload["records"]
        assert records["flow_names"] == [_V3_05F_FLOW_NAME]
        (reader_flow_run,) = records["flow_runs"]
        (reader_task_run,) = records["task_runs"]
        assert reader_flow_run["state_type"] == "COMPLETED"
        assert reader_task_run["name"] == _V3_05F_TASK_NAME
        assert reader_task_run["state_type"] == "COMPLETED"
        assert reader_task_run["flow_run_id"] == reader_flow_run["flow_run_id"]

        scheduled_rows = json.loads(
            (state_root / "t2-window-observation.json").read_text(encoding="utf-8")
        )
        assert scheduled_rows == direct_rows
        _assert_expected_rows(scheduled_rows)
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
