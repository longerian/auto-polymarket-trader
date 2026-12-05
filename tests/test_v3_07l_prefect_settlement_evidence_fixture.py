"""Verify the 07K settlement evidence readback under a real schedule."""

import hashlib
import importlib.util
import sys
import tempfile
from pathlib import Path

import pytest
from test_v3_sidecar_prefect_poc import (
    _ISOLATED_RUN_CWD_DIR_NAME,
    _TEST_PROFILE_FILE_BODY,
    _TEST_PROFILE_FILE_NAME,
    _V3_05F_DB_FILE_NAME,
    _V3_05F_TERMINAL_FAILURE_STATE_TYPE,
    PROJECT_ROOT,
    _remove_two_process_state_root,
    _run_v3_05f_bounded_execution_scenario,
    _V3_05FCleanupProof,
    _v3_07l_inputs_snapshot,
    data_open_auditor,  # noqa: F401  (fixture dependency of data_open_guard)
    data_open_guard,  # noqa: F401  (pytest fixture, used by parameter name)
    repo_tree_sentinel,  # noqa: F401  (pytest fixture, used by parameter name)
    requires_prefect_poc,
)


@requires_prefect_poc
@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux 05F process ownership")
@pytest.mark.usefixtures("data_open_guard", "repo_tree_sentinel")
def test_scheduled_settlement_evidence_read_check(tmp_path: Path) -> None:
    from fixtures.v3_07k_settlement_evidence_fixture import write_settlement_fixture

    state_root = tmp_path / "settlement-read-state-root"
    state_root.mkdir()
    resolved_state_root = state_root.resolve()
    assert resolved_state_root.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert not resolved_state_root.is_relative_to(PROJECT_ROOT.resolve())
    cleanup_proof = _V3_05FCleanupProof()

    try:
        (state_root / _TEST_PROFILE_FILE_NAME).write_text(
            _TEST_PROFILE_FILE_BODY, encoding="utf-8"
        )
        isolated_cwd = state_root / _ISOLATED_RUN_CWD_DIR_NAME
        reader_cwd = state_root / "reader-cwd"
        executor_start = tmp_path / "settlement-executor-start"
        for directory in (isolated_cwd, reader_cwd, executor_start):
            directory.mkdir()

        # The closed 07K synthetic settlement fixture: the producer
        # writes its fixed records and closes before any scheduled
        # process exists, and write_settlement_fixture creates the
        # inputs directory itself.
        inputs = state_root / "settlement-inputs"
        write_settlement_fixture(inputs)
        before = _v3_07l_inputs_snapshot(inputs)
        try:
            _run_v3_05f_bounded_execution_scenario(
                state_root=state_root,
                isolated_cwd=isolated_cwd,
                reader_cwd=reader_cwd,
                executor_start=executor_start,
                db_path=state_root / _V3_05F_DB_FILE_NAME,
                cleanup_proof=cleanup_proof,
                mode="settlement-read",
                expected_terminal_state_type=_V3_05F_TERMINAL_FAILURE_STATE_TYPE,
                settlement_inputs_before=before,
            )
        finally:
            if cleanup_proof.root_released:
                settlement_inputs_unchanged = (
                    _v3_07l_inputs_snapshot(inputs) == before
                )
                assert settlement_inputs_unchanged, (
                    "the scheduled read changed settlement fixture files"
                )
    finally:
        if cleanup_proof.root_released:
            _remove_two_process_state_root(state_root)


@requires_prefect_poc
def test_settlement_entrypoint_refuses_env_local_before_any_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fixtures.v3_07l_prefect_settlement_read_fixture import (
        SettlementEntrypointRefused,
        _load_settlement_fixture,
    )

    # An inert canary stands in for the credential file the trader
    # initializer would otherwise read, parse, and retain inside the
    # scheduled engine process: the entrypoint must refuse on the
    # node's presence alone, before any 07K/trader import and without
    # ever opening it.
    canary_root = tmp_path / "settlement entrypoint canary #07l %"
    canary_root.mkdir()
    canary = canary_root / ".env.local"
    canary.write_text("INERT_V3_07L_CANARY=1\n", encoding="utf-8")
    before = canary.read_bytes()
    before_hash = hashlib.sha256(before).hexdigest()

    canary_open_attempts = 0
    unguarded_open = Path.open

    def refuse_canary_read(self, *args, **kwargs):
        # AssertionError, not OSError: the loader converts OSError to
        # its fixed refusal, which must never mask an attempted read.
        nonlocal canary_open_attempts
        if self == canary:
            canary_open_attempts += 1
            raise AssertionError(
                "the entrypoint guard attempted to open the .env.local canary"
            )
        return unguarded_open(self, *args, **kwargs)

    def fail_spec_load(*args, **kwargs):
        pytest.fail("a module spec was loaded before the .env.local refusal")

    unguarded_spec_load = importlib.util.spec_from_file_location
    monkeypatch.setattr(Path, "open", refuse_canary_read)
    monkeypatch.setattr(
        importlib.util, "spec_from_file_location", fail_spec_load
    )
    try:
        # Both refusals are armed for the loader call alone.
        with pytest.raises(SettlementEntrypointRefused) as refusal:
            _load_settlement_fixture(checkout_root=canary_root)
    finally:
        monkeypatch.setattr(Path, "open", unguarded_open)
        monkeypatch.setattr(
            importlib.util, "spec_from_file_location", unguarded_spec_load
        )

    assert refusal.value.args == ("settlement_entrypoint_refused",)
    # Not just a blocked read: no attempt to open the canary may exist.
    assert canary_open_attempts == 0
    # The byte/hash comparison runs only after the guard is disabled.
    after = canary.read_bytes()
    assert after == before
    assert hashlib.sha256(after).hexdigest() == before_hash
