"""V3-07N fixed-time Base-slot characterization through one Prefect run."""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

_ENV_LOCAL_COLLECTION_SKIP_REASON = (
    "V3-07N Base slot fixture checkout isolation: the checkout root has a "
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
    PROJECT_ROOT,
    _remove_two_process_state_root,
    _run_v3_05f_bounded_execution_scenario,
    _V3_05FCleanupProof,
    data_open_auditor,  # noqa: F401
    data_open_guard,  # noqa: F401
    repo_tree_sentinel,  # noqa: F401
    requires_prefect_poc,
)

_EXPECTED = (
    {
        "input_utc": "2026-12-05T15:59:59Z",
        "slot_utc": "2026-12-05T12:00:00Z",
        "next_slot_utc": "2026-12-06T00:00:00Z",
    },
    {
        "input_utc": "2026-12-05T16:00:01Z",
        "slot_utc": "2026-12-05T12:00:00Z",
        "next_slot_utc": "2026-12-06T00:00:00Z",
    },
    {
        "input_utc": "2026-12-05T23:59:59Z",
        "slot_utc": "2026-12-05T12:00:00Z",
        "next_slot_utc": "2026-12-06T00:00:00Z",
    },
    {
        "input_utc": "2026-12-06T00:00:01Z",
        "slot_utc": "2026-12-06T00:00:00Z",
        "next_slot_utc": "2026-12-06T12:00:00Z",
    },
    {
        "input_utc": "2026-12-06T11:59:59Z",
        "slot_utc": "2026-12-06T00:00:00Z",
        "next_slot_utc": "2026-12-06T12:00:00Z",
    },
    {
        "input_utc": "2026-12-06T12:00:01Z",
        "slot_utc": "2026-12-06T12:00:00Z",
        "next_slot_utc": "2026-12-07T00:00:00Z",
    },
)


def _assert_expected_rows(rows: list[dict[str, str]]) -> None:
    assert len(rows) == len(_EXPECTED)
    assert all(
        set(row) == {"input_utc", "slot_utc", "next_slot_utc", "run_id"}
        for row in rows
    )
    for row, expected in zip(rows, _EXPECTED, strict=True):
        assert {key: row[key] for key in expected} == expected
        assert row["run_id"].startswith("base-")
    run_ids = [row["run_id"] for row in rows]
    assert run_ids[0] == run_ids[1] == run_ids[2]
    assert run_ids[3] == run_ids[4]
    assert run_ids[5] != run_ids[4]
    assert len({run_ids[0], run_ids[3], run_ids[5]}) == 3


@requires_prefect_poc
def test_base_slot_helpers_match_fixed_utc_expectations() -> None:
    import inspect

    from fixtures.v3_07n_prefect_base_slot_fixture import (
        base_slot_flow,
        observe_base_slots,
    )

    assert not inspect.signature(base_slot_flow).parameters
    rows = observe_base_slots()
    _assert_expected_rows(rows)


@requires_prefect_poc
def test_base_slot_entrypoint_refuses_env_local_before_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins
    import io

    from fixtures.v3_07n_prefect_base_slot_fixture import (
        BaseSlotEntrypointRefused,
        _load_base_helpers,
    )

    canary_root = tmp_path / "base slot entrypoint canary #07n %"
    canary_root.mkdir()
    canary = canary_root / ".env.local"
    canary.write_text("INERT_V3_07N_CANARY=1\n", encoding="utf-8")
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
        with pytest.raises(BaseSlotEntrypointRefused) as refusal:
            _load_base_helpers(checkout_root=canary_root)
    assert str(refusal.value) == "base_slot_entrypoint_refused"
    assert canary_open_attempts == 0
    assert trader_import_attempts == 0
    assert hashlib.sha256(canary.read_bytes()).hexdigest() == before_hash
    assert canary.read_bytes() == before


@requires_prefect_poc
@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux 05F process ownership")
@pytest.mark.usefixtures("data_open_guard", "repo_tree_sentinel")
def test_scheduled_base_slot_fixture_matches_direct_helpers(
    tmp_path: Path,
) -> None:
    from fixtures.v3_07n_prefect_base_slot_fixture import observe_base_slots

    direct_rows = observe_base_slots()
    _assert_expected_rows(direct_rows)
    state_root = tmp_path / "base-slot-state-root"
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
        executor_start = tmp_path / "base-slot-executor-start"
        for directory in (isolated_cwd, reader_cwd, executor_start):
            directory.mkdir()

        _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=state_root / _V3_05F_DB_FILE_NAME,
            cleanup_proof=cleanup_proof,
            mode="base-slot",
            expected_terminal_state_type="COMPLETED",
        )

        scheduled_rows = json.loads(
            (state_root / "base-slot-observation.json").read_text(encoding="utf-8")
        )
        assert scheduled_rows == direct_rows
        _assert_expected_rows(scheduled_rows)
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)
