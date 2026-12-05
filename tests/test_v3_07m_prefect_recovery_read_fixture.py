"""V3-07M recovery selector boundary and scheduled readback fixture."""

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest


def _refuse_checkout_env_local() -> None:
    # The shared harness imports trader modules at collection time. Apply the
    # same strict-root/lstat refusal before that import can touch checkout config.
    try:
        root = Path(__file__).resolve().parents[1].resolve(strict=True)
    except OSError:
        raise RuntimeError("recovery_entrypoint_refused") from None
    try:
        os.lstat(root / ".env.local")
    except FileNotFoundError:
        return
    except OSError:
        raise RuntimeError("recovery_entrypoint_refused") from None
    raise RuntimeError("recovery_entrypoint_refused")


_refuse_checkout_env_local()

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


def _fixture_snapshot(root: Path) -> dict[str, str]:
    assert not root.is_symlink() and root.is_dir()
    entries = {path.name: path for path in root.iterdir()}
    assert entries.keys() == {"retries.db"}
    assert all(path.is_file() and not path.is_symlink() for path in entries.values())
    return {
        name: hashlib.sha256(path.read_bytes()).hexdigest()
        for name, path in entries.items()
    }


@requires_prefect_poc
def test_due_selector_is_read_only_and_enforces_due_kind_and_lease(
    tmp_path: Path,
) -> None:
    from fixtures.v3_07m_prefect_recovery_read_fixture import (
        _DUE_IDS,
        _EXCLUDED_IDS,
        _read_due_ids,
        write_recovery_fixture,
    )

    state_root = tmp_path / "direct-selector-root"
    state_root.mkdir()
    inputs = state_root / "recovery-inputs"
    write_recovery_fixture(inputs)
    before = _fixture_snapshot(inputs)
    observed = _read_due_ids(inputs)

    assert "v3-07m-base-due-a" in observed
    assert "v3-07m-base-due-b" in observed
    assert observed == _DUE_IDS
    for identifier in _EXCLUDED_IDS:
        assert identifier not in observed
    assert _fixture_snapshot(inputs) == before


@requires_prefect_poc
@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux 05F process ownership")
@pytest.mark.usefixtures("data_open_guard", "repo_tree_sentinel")
def test_scheduled_recovery_read_matches_direct_selector(tmp_path: Path) -> None:
    from fixtures.v3_07m_prefect_recovery_read_fixture import (
        _DUE_IDS,
        _read_due_ids,
        write_recovery_fixture,
    )
    state_root = tmp_path / "recovery-read-state-root"
    state_root.mkdir()
    assert state_root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert not state_root.resolve().is_relative_to(PROJECT_ROOT.resolve())
    cleanup_proof = _V3_05FCleanupProof()
    inputs = state_root / "recovery-inputs"
    write_recovery_fixture(inputs)
    before = _fixture_snapshot(inputs)
    direct_ids = _read_due_ids(inputs)

    try:
        (state_root / _TEST_PROFILE_FILE_NAME).write_text(
            _TEST_PROFILE_FILE_BODY, encoding="utf-8"
        )
        isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
        reader_cwd = state_root / "reader-cwd"
        executor_start = tmp_path / "recovery-executor-start"
        for directory in (isolated_cwd, reader_cwd, executor_start):
            directory.mkdir()

        _run_v3_05f_bounded_execution_scenario(
            state_root=state_root,
            isolated_cwd=isolated_cwd,
            reader_cwd=reader_cwd,
            executor_start=executor_start,
            db_path=state_root / _V3_05F_DB_FILE_NAME,
            cleanup_proof=cleanup_proof,
            mode="recovery-read",
            expected_terminal_state_type="COMPLETED",
            recovery_inputs_before=before,
        )

        observation_path = state_root / "recovery-observation.json"
        observation = json.loads(observation_path.read_text(encoding="utf-8"))
        assert observation == {
            "state": "scheduled_read_complete",
            "due_ids": list(direct_ids),
        }
        assert direct_ids == _DUE_IDS
        assert "v3-07m-base-due-a" in observation["due_ids"]
        assert "v3-07m-base-due-b" in observation["due_ids"]
        for identifier in (
            "v3-07m-base-future",
            "v3-07m-base-leased",
            "v3-07m-t2-passive",
        ):
            assert identifier not in observation["due_ids"]
        # The helper returned only after its actual scheduled run and fresh
        # read-only Prefect store observation completed.
        assert _fixture_snapshot(inputs) == before
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)


@requires_prefect_poc
def test_recovery_entrypoint_refuses_env_local_before_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins

    from fixtures.v3_07m_prefect_recovery_read_fixture import (
        RecoveryEntrypointRefused,
        _load_recovery_selector,
    )

    canary_root = tmp_path / "recovery entrypoint canary #07m %"
    canary_root.mkdir()
    canary = canary_root / ".env.local"
    canary.write_text("INERT_V3_07M_CANARY=1\n", encoding="utf-8")
    before = canary.read_bytes()
    before_hash = hashlib.sha256(before).hexdigest()
    canary_open_attempts = 0
    trader_import_attempts = 0
    original_open = Path.open
    original_spec_load = importlib.util.spec_from_file_location
    original_import = builtins.__import__

    def refuse_canary_read(self, *args, **kwargs):
        nonlocal canary_open_attempts
        if self == canary:
            canary_open_attempts += 1
            raise AssertionError("credential canary read was attempted")
        return original_open(self, *args, **kwargs)

    def fail_spec_load(*args, **kwargs):
        pytest.fail("module spec loaded before credential refusal")

    def refuse_trader_import(name, *args, **kwargs):
        nonlocal trader_import_attempts
        if name == "trader" or name.startswith("trader."):
            trader_import_attempts += 1
            raise AssertionError("trader import attempted before refusal")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse_canary_read)
    monkeypatch.setattr(importlib.util, "spec_from_file_location", fail_spec_load)
    monkeypatch.setattr(builtins, "__import__", refuse_trader_import)
    try:
        with pytest.raises(RecoveryEntrypointRefused) as refusal:
            _load_recovery_selector(checkout_root=canary_root)
    finally:
        monkeypatch.setattr(Path, "open", original_open)
        monkeypatch.setattr(
            importlib.util, "spec_from_file_location", original_spec_load
        )
        monkeypatch.setattr(builtins, "__import__", original_import)

    assert refusal.value.args == ("recovery_entrypoint_refused",)
    assert canary_open_attempts == 0
    assert trader_import_attempts == 0
    after = canary.read_bytes()
    assert after == before
    assert hashlib.sha256(after).hexdigest() == before_hash
