"""Verify the 07K settlement evidence readback under a real schedule."""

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
