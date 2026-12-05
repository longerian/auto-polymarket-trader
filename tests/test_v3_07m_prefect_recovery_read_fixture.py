"""V3-07M recovery selector boundary and scheduled readback fixture.

The module isolates itself at collection time when the checkout root has a
``.env.local`` node: the optional Prefect cases here skip with one fixed
reason BEFORE the shared harness — and through it the trader package, whose
initializer reads and retains checkout-root ``.env.local`` values — is
imported, so an unrelated developer checkout never has its global pytest
collection blocked by this module. The independent scheduled-child refusal
and its canary coverage below are unchanged by that collection handling.
"""

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_ENV_LOCAL_COLLECTION_SKIP_REASON = (
    "V3-07M recovery readback checkout isolation: the checkout root has a "
    ".env.local node (or its presence cannot be verified), so this optional "
    "Prefect module skips before importing the shared harness or the trader "
    "package"
)


def _env_local_collection_skip_reason() -> str | None:
    # The shared harness imports trader modules at collection time. Apply the
    # same strict-root/lstat check before that import can touch checkout
    # config, but isolate this module by skipping instead of raising so an
    # unrelated checkout .env.local node cannot fail global collection.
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


def test_collection_with_env_local_skips_only_this_module(
    tmp_path: Path,
) -> None:
    # Regression coverage for the collection guard at the top of this
    # module: it once raised recovery_entrypoint_refused from module scope,
    # so any checkout with an arbitrary root .env.local node failed GLOBAL
    # pytest collection instead of skipping these optional Prefect cases.
    # A synthetic checkout with a harmless canary must collect an unrelated
    # test normally, skip exactly this module with the fixed reason before
    # any harness/trader import, and never open the canary. The shared
    # harness is deliberately absent from the synthetic checkout, so any
    # guard regression would fail the child collection as well; the audit
    # hook records canary opens and a first meta-path finder records
    # harness/trader import attempts, even when an attempt would fail.
    # Positive controls prove both observations are active.
    checkout = tmp_path / "07m collection guard checkout #%"
    checkout.mkdir()
    canary = checkout / ".env.local"
    canary_body = "INERT_V3_07M_COLLECTION_CANARY=1\n"
    canary.write_text(canary_body, encoding="utf-8")
    # Pin the child's rootdir and config inside the checkout so nothing is
    # inherited from any pytest configuration above the temporary tree.
    (checkout / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    # Mirror the real checkout layout — this module lives one directory
    # below the root — so the copied guard's parents[1] resolution lands
    # on the synthetic checkout root that holds the canary.
    tests_directory = checkout / "tests"
    tests_directory.mkdir()
    (tests_directory / "test_unrelated.py").write_text(
        "def test_unrelated_collects_normally() -> None:\n"
        "    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )
    shutil.copy(Path(__file__), tests_directory / Path(__file__).name)
    audit_log = tmp_path / "07m collection guard audit.log"
    (checkout / "conftest.py").write_text(
        "import importlib\n"
        "import os\n"
        "import sys\n"
        "\n"
        f"_audit_fd = os.open({str(audit_log)!r},"
        " os.O_WRONLY | os.O_CREAT | os.O_APPEND)\n"
        f"_canary = {str(canary)!r}\n"
        "_canary_names = {\n"
        "    os.path.normcase(os.path.abspath(_canary)),\n"
        "    os.path.normcase(os.path.realpath(_canary)),\n"
        "}\n"
        "_positive_events = []\n"
        "_record_to_audit_log = False\n"
        "\n"
        "\n"
        "def _record(event):\n"
        "    if _record_to_audit_log:\n"
        "        os.write(_audit_fd, (event + \"\\n\").encode())\n"
        "    else:\n"
        "        _positive_events.append(event)\n"
        "\n"
        "\n"
        "def _audit(event, args):\n"
        "    # Record canary opens, including byte paths. os.write raises no\n"
        "    # open event, so writing these observations does not recurse.\n"
        "    try:\n"
        '        if event == "open":\n'
        "            path = os.path.normcase(\n"
        "                os.path.abspath(os.fsdecode(args[0]))\n"
        "            )\n"
        "            if path in _canary_names:\n"
        '                _record("open " + path)\n'
        "    except Exception:\n"
        "        pass\n"
        "\n"
        "\n"
        "class _WatchedImportFinder:\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if (\n"
        '            fullname == "test_v3_sidecar_prefect_poc"\n'
        '            or fullname == "trader"\n'
        '            or fullname.startswith("trader.")\n'
        "        ):\n"
        '            _record("import " + fullname)\n'
        "            raise ModuleNotFoundError(\n"
        '                "synthetic observer blocked " + fullname, name=fullname\n'
        "            )\n"
        "        return None\n"
        "\n"
        "\n"
        "sys.addaudithook(_audit)\n"
        "sys.meta_path.insert(0, _WatchedImportFinder())\n"
        "\n"
        "# Positive controls prove byte-path opens and failed imports are seen.\n"
        "sys.audit(\"open\", os.fsencode(_canary), \"r\", 0)\n"
        "for _module in (\"test_v3_sidecar_prefect_poc\", \"trader\"):\n"
        "    try:\n"
        "        importlib.import_module(_module)\n"
        "    except ModuleNotFoundError:\n"
        "        pass\n"
        "assert any(event.startswith(\"open \") for event in _positive_events)\n"
        'assert "import test_v3_sidecar_prefect_poc" in _positive_events\n'
        'assert "import trader" in _positive_events\n'
        "_record_to_audit_log = True\n",
        encoding="utf-8",
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("PYTEST_", "COV"))
        and name
        not in (
            "PYTHONPATH",
            "PYTHONHOME",
            "PYTHONSTARTUP",
            "PYTHONWARNINGS",
            "AUTO_POLYMARKET_DB_PATH",
        )
    }
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-rs",
            "-v",
            "-p",
            "no:cacheprovider",
            "tests/test_unrelated.py",
            f"tests/{Path(__file__).name}",
        ],
        cwd=checkout,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    combined = result.stdout + result.stderr
    assert result.returncode == 0, combined
    # The unrelated test collected and ran normally; this module — and only
    # this module — skipped, with the fixed reason, as one collection-level
    # skip.
    assert (
        "tests/test_unrelated.py::test_unrelated_collects_normally PASSED"
        in combined
    ), combined
    assert f"SKIPPED [1] tests/{Path(__file__).name}" in combined, combined
    assert _ENV_LOCAL_COLLECTION_SKIP_REASON in combined, combined
    assert "collected 1 item / 1 skipped" in combined, combined
    passed = re.search(r"(\d+) passed", combined)
    skipped = re.search(r"(\d+) skipped", combined)
    errored = re.search(r"(\d+) errored?", combined)
    assert passed is not None and passed.group(1) == "1", combined
    assert skipped is not None and skipped.group(1) == "1", combined
    assert errored is None, combined
    # The sentinel was never opened and the shared harness / trader package
    # was never even import-attempted by the child collection.
    audit_attempts = audit_log.read_text(encoding="utf-8")
    assert audit_attempts == "", audit_attempts
    assert canary.read_text(encoding="utf-8") == canary_body


def test_collection_guard_skips_when_checkout_root_cannot_resolve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unresolved_root(self: Path, *args, **kwargs) -> Path:
        raise RuntimeError("synthetic symlink loop")

    monkeypatch.setattr(Path, "resolve", unresolved_root)

    assert _env_local_collection_skip_reason() == _ENV_LOCAL_COLLECTION_SKIP_REASON
