"""The two read-only fixture tasks for the scheduled V3-07L observation."""

import importlib.util
import os
import sys
from pathlib import Path

from prefect import flow, task
from prefect.states import Failed

_PAIR_MISMATCH = "SettlementPairMismatch"
_ENV_LOCAL_NAME = ".env.local"


class SettlementEntrypointRefused(Exception):
    """Fixed refusal before any 07K/trader import or path change."""


def _refuse_env_local(checkout_root: Path) -> None:
    # Fail closed BEFORE any 07K/trader import: the 07K reader imports
    # the trader package, whose initializer reads, parses, and retains
    # a checkout-root ``.env.local`` when one is present, and no
    # executor-side file auditor covers the scheduled engine process.
    # Any ``.env.local`` node — regular file, symlink, or directory —
    # is refused by lstat alone: the node is never opened or read, and
    # the refusal carries one fixed token, never node contents.
    try:
        os.lstat(checkout_root / _ENV_LOCAL_NAME)
    except FileNotFoundError:
        return
    except OSError:
        raise SettlementEntrypointRefused(
            "settlement_entrypoint_refused"
        ) from None
    raise SettlementEntrypointRefused("settlement_entrypoint_refused")


def _load_settlement_fixture(checkout_root: Path | None = None):
    # The optional checkout root exists only so a test can point the
    # .env.local refusal at its own scratch root; the scheduled process
    # always uses the real checkout root that contains this entrypoint.
    # Resolve the supplied or default root strictly BEFORE the lstat
    # check or any module loading: a missing or redirected root is the
    # same fixed refusal, never an alternative path to load from.
    try:
        supplied = (
            Path(__file__).resolve().parents[2]
            if checkout_root is None
            else Path(checkout_root)
        )
        root = supplied.resolve(strict=True)
    except OSError:
        raise SettlementEntrypointRefused(
            "settlement_entrypoint_refused"
        ) from None
    _refuse_env_local(root)
    # The engine loads this entrypoint from a file, with the guard alone
    # on PYTHONPATH. Load the exact 07K sibling without changing that
    # path. Unlike the 07G sibling the 07H entrypoint loads, the 07K
    # reader imports the trader package — the existing canonical final
    # lineage selector lives there — so make this entrypoint's own
    # repository root importable for that import, and nothing else.
    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    path = Path(__file__).with_name("v3_07k_settlement_evidence_fixture.py")
    spec = importlib.util.spec_from_file_location("_v3_07l_settlement_fixture", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("settlement fixture entry is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_settlement_fixture = _load_settlement_fixture()

_EXPECTED_RECORD = _settlement_fixture.RecordedSettlement(
    market_id="resolved",
    strategy_id="selected",
    resolved_at="2026-08-20T18:00:00Z",
    winning_outcome="away",
    execution_status="not_executed",
)


def _input_root() -> Path:
    home = Path(os.environ["PREFECT_HOME"]).resolve(strict=True)
    temp_root = Path(os.environ["TMPDIR"]).resolve(strict=True)
    root = home / "settlement-inputs"
    if home != temp_root or root.resolve(strict=True) != root:
        raise RuntimeError("settlement fixture path escaped its test root")
    return root


@task(
    name="settlement-read-exact",
    task_run_name="settlement-read-exact",
    retries=0,
    persist_result=False,
)
def _verify_recorded_pair() -> None:
    evidence = _settlement_fixture.read_settlement_fixture(
        _input_root(), market_id="resolved", strategy_id="selected"
    )
    if evidence != _EXPECTED_RECORD:
        raise RuntimeError("unexpected settlement evidence record")


@task(
    name="settlement-read-mismatch",
    task_run_name="settlement-read-mismatch",
    retries=0,
    persist_result=False,
)
def _reject_mismatched_pair():
    # The mismatched pair ("resolved", "previous") names real fixture
    # rows, but "previous" is the superseded non-canonical lineage
    # sibling, so the reader must return None. A fixture-level refusal
    # (SettlementFixtureReadError) propagates instead: an unavailable
    # fixture is a failure, not the mismatch observation.
    evidence = _settlement_fixture.read_settlement_fixture(
        _input_root(), market_id="resolved", strategy_id="previous"
    )
    if evidence is not None:
        raise RuntimeError("expected no settlement evidence for the mismatched pair")
    return Failed(name=_PAIR_MISMATCH)


@flow(name="daily-review-sidecar", retries=0, persist_result=False, log_prints=False)
def settlement_read_flow():
    _verify_recorded_pair()
    rejected = _reject_mismatched_pair(return_state=True)
    if not rejected.is_failed() or rejected.name != _PAIR_MISMATCH:
        raise RuntimeError("unexpected settlement task state")
    return Failed()
