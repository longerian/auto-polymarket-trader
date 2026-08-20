"""Guard-regression tests for the Phase-3 ``--allow-production-apply`` flag
(#45 Phase 3).

The flag lifts ONLY the ``is_production_db()`` hard guard.  Every test runs
against a production-SHAPED fixture — ``<tmp>/prodrepo/.git`` with a
``data/trader.db`` — so ``is_production_db()`` is genuinely True, and proves:

1. all preconditions satisfied but no flag → production refusal (exit 2);
2. the flag weakens NOTHING else: missing ``--expected-plan`` (also checked
   on a non-production-shaped target), missing ``--repo-root``, a wrong
   ``--repo-root``, a stale backup and plan drift all still refuse with
   zero writes;
3. the authorized happy path deletes exactly the delete-safe set, records
   the Phase-3 report schema honestly and leaves the DB FK-clean;
4. the in-transaction invariants — rollback on forced non-convergence and
   the backup↔target TOCTOU re-bind — still hold on a production-shaped
   target under the flag;
5. the flag without ``--apply`` is inert (stderr warning, read-only run).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from trader.storage import Storage

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from detect_issue28_duplicates import is_production_db  # noqa: E402
from test_issue28_apply import (  # noqa: E402
    DUP1,
    DUP1_RUN,
    DUP2,
    DUP2_RUN,
    EXPECTED_RESEARCH_IDS,
    EXPECTED_RESULT_IDS,
    EXPECTED_STRATEGY_IDS,
    SURVIVOR,
    SURVIVOR_RUN,
    _build_fixture,
    _gen_plan,
    _make_backup,
    _open_rw,
    _row_sets,
    _run_cli,
    _sha256,
    _table_ids,
)

RUN = "20260814T120042Z"
RUN2 = "20260808T045913Z"

# Fixture ids rebuilt locally (the helper imports carry the #28 cohort ids;
# these are the rows that must SURVIVE every authorized apply).
T24_LEGIT = f"daily-{RUN}-m002-t24-aaa111222333-1_1_1-conservative"
T2_LEGIT = f"daily-{RUN}-m002-t2-1_1_1-conservative"
T24_LEGIT_RUN = f"daily-{RUN}-m002-t24-aaa111222333"
SINGLETON = f"daily-{RUN2}-m005-t24-ccc777888999-1_1_1-conservative"


@pytest.fixture()
def prod_env(tmp_path: Path) -> tuple[Path, Path]:
    """Production-shaped target: ``<tmp>/prodrepo/.git`` + ``data/trader.db``
    carrying the standard Phase-2 fixture."""
    prod_repo = tmp_path / "prodrepo"
    (prod_repo / "data").mkdir(parents=True)
    (prod_repo / ".git").mkdir()
    prod_db = prod_repo / "data" / "trader.db"
    with Storage.open(prod_db) as storage:
        storage.initialize()
    _build_fixture(prod_db)
    assert is_production_db(prod_db) is True
    return prod_db, prod_repo


def _apply_args(
    db: Path,
    repo_root: Path | None,
    backup: Path,
    *,
    allow_production: bool = False,
    report: Path | None = None,
    **extra: str,
) -> list[str]:
    args = ["--db", str(db), "--apply", "--backup", str(backup)]
    if repo_root is not None:
        args += ["--repo-root", str(repo_root)]
    if allow_production:
        args += ["--allow-production-apply"]
    if report is not None:
        args += ["--apply-report", str(report)]
    for flag, value in extra.items():
        args += [f"--{flag.replace('_', '-')}", value]
    return args


def _insert_market(db: Path, market_id: str) -> None:
    conn = _open_rw(db)
    try:
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
            " rules, rules_verified, neg_risk, payload_json)"
            " VALUES (?, 'ev', 'epl', 'm', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')",
            (market_id,),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. production target + every precondition, but no flag → refusal
# ---------------------------------------------------------------------------


def test_production_apply_without_flag_refuses(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)

    before_rows = _row_sets(prod_db)
    before_sha = _sha256(prod_db)

    rc, _, err = _run_cli(
        _apply_args(prod_db, prod_repo, backup,
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "production" in err
    assert _row_sets(prod_db) == before_rows
    assert _sha256(prod_db) == before_sha


# ---------------------------------------------------------------------------
# 2. the flag does not weaken the expected-plan guard (any target shape)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("production_shaped", [True, False])
def test_allow_flag_without_expected_plan_refuses(
    tmp_path: Path, capsys: Any, production_shaped: bool,
) -> None:
    if production_shaped:
        prod_repo = tmp_path / "prodrepo"
        (prod_repo / "data").mkdir(parents=True)
        (prod_repo / ".git").mkdir()
        db = prod_repo / "data" / "trader.db"
        repo_root: Path = prod_repo
    else:
        db = tmp_path / "trader.db"
        repo_root = tmp_path / "repo-root"
        repo_root.mkdir()
    with Storage.open(db) as storage:
        storage.initialize()
    _build_fixture(db)
    assert is_production_db(db) is production_shaped

    backup = _make_backup(db, tmp_path)
    before_rows = _row_sets(db)
    before_sha = _sha256(db)

    rc, _, err = _run_cli(
        _apply_args(db, repo_root, backup, allow_production=True),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "expected" in err.lower()
    assert _row_sets(db) == before_rows
    assert _sha256(db) == before_sha


# ---------------------------------------------------------------------------
# 3. the flag does not weaken the explicit --repo-root guard
# ---------------------------------------------------------------------------


def test_allow_flag_without_repo_root_refuses(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)

    before_rows = _row_sets(prod_db)
    before_sha = _sha256(prod_db)

    rc, _, err = _run_cli(
        _apply_args(prod_db, None, backup, allow_production=True,
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "repo-root" in err or "repo root" in err
    assert _row_sets(prod_db) == before_rows
    assert _sha256(prod_db) == before_sha


# ---------------------------------------------------------------------------
# 4. the flag does not weaken the plan↔repo-root provenance binding
# ---------------------------------------------------------------------------


def test_allow_flag_wrong_repo_root_refuses(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)

    other_root = tmp_path / "other-root"
    other_root.mkdir()

    before_rows = _row_sets(prod_db)
    before_sha = _sha256(prod_db)

    rc, _, err = _run_cli(
        _apply_args(prod_db, other_root, backup, allow_production=True,
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "repo/evidence context" in err
    assert _row_sets(prod_db) == before_rows
    assert _sha256(prod_db) == before_sha


# ---------------------------------------------------------------------------
# 5. the flag does not weaken the backup↔target logical-content binding
# ---------------------------------------------------------------------------


def test_allow_flag_stale_backup_refuses(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    # The plan is fresh: adding a market row does not change the delete-safe
    # ids, so only the backup↔target binding can refuse.
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)

    before_rows = _row_sets(prod_db)
    # Target drifts AFTER the backup was taken → the backup is stale.
    _insert_market(prod_db, "stale-drift-market")

    rc, _, err = _run_cli(
        _apply_args(prod_db, prod_repo, backup, allow_production=True,
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "stale" in err or "does not match" in err
    # Zero writes: the drift row is still there, and nothing was deleted.
    assert "stale-drift-market" in _table_ids(prod_db, "markets", "market_id")
    after = _row_sets(prod_db)
    assert after["strategies"] == before_rows["strategies"]
    assert {DUP1, DUP2} <= after["strategies"]


# ---------------------------------------------------------------------------
# 6. the flag does not weaken the in-transaction plan-equality check
# ---------------------------------------------------------------------------


def test_allow_flag_plan_drift_refuses(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    # Reviewed plan of the pre-mutation state...
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    assert json.loads(plan_path.read_text())["strategy_ids"] == (
        EXPECTED_STRATEGY_IDS
    )

    # ...then a NEW delete-safe #28 churn sibling appears on mkt1 (same
    # definition/lifecycle/mode/material decision, fresh -t24-<fp> infix),
    # so the reviewed plan is now stale.
    new_fp = "e7890123abcd"
    new_dup = f"daily-{RUN}-m001-t24-{new_fp}-1_1_1-conservative"
    new_run = f"daily-{RUN}-m001-t24-{new_fp}"
    payload = json.dumps(
        {
            "market_id": "mkt1",
            "mode": "conservative",
            "covered_outcomes": ["home"],
            "side": "home",
            "limit_price": "0.42",
            "instrument_token_id": 12345,
            "max_loss_fraction": 0.02,
            "risk_budget_multiplier": 1.0,
            "excluded_outcome": None,
        }
    )
    conn = _open_rw(prod_db)
    try:
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at,"
            " assessment_json) VALUES (?, 'mkt1', 'T24',"
            " '2026-08-14T14:30:00Z', '{}')",
            (new_run,),
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode,"
            " is_baseline, status, valid_until, payload_json,"
            " strategy_definition_id, market_snapshot_id, decision_phase,"
            " definition_lifecycle, created_at)"
            " VALUES (?, ?, 'mkt1', 'conservative', 0, 'superseded',"
            " '2026-08-17T00:00:00Z', ?, NULL, NULL, 'T24', 'live',"
            " '2026-08-14T14:30:00Z')",
            (new_dup, new_run, payload),
        )
        conn.commit()
    finally:
        conn.close()

    # Fresh backup AFTER the mutation, so only the plan is stale.
    backup = _make_backup(prod_db, tmp_path)
    before_rows = _row_sets(prod_db)

    rc, _, err = _run_cli(
        _apply_args(prod_db, prod_repo, backup, allow_production=True,
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 2
    assert "refused" in err
    assert "drift" in err or "does not match" in err

    # Zero writes: the new dup AND every original row are all still present.
    after = _row_sets(prod_db)
    assert after == before_rows
    assert new_dup in after["strategies"]
    assert new_run in after["research_runs"]
    assert {DUP1, DUP2, SURVIVOR} <= after["strategies"]


# ---------------------------------------------------------------------------
# 7. authorized happy path
# ---------------------------------------------------------------------------


def test_production_authorized_happy_path(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    before = _row_sets(prod_db)
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)
    report_path = tmp_path / "apply.json"

    rc, out, err = _run_cli(
        _apply_args(prod_db, prod_repo, backup, allow_production=True,
                    report=report_path, expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err

    after = _row_sets(prod_db)
    # Exactly the delete-safe set (and its dependants) is gone.
    assert before["strategies"] - after["strategies"] == set(
        EXPECTED_STRATEGY_IDS
    )
    assert before["strategy_results"] - after["strategy_results"] == set(
        EXPECTED_RESULT_IDS
    )
    assert before["research_runs"] - after["research_runs"] == set(
        EXPECTED_RESEARCH_IDS
    )
    assert DUP1 not in after["strategies"]
    assert DUP2 not in after["strategies"]
    assert DUP1_RUN not in after["research_runs"]
    assert DUP2_RUN not in after["research_runs"]
    assert DUP1 not in after["strategy_results"]

    # Survivor (+ its result/run), the legit T24+T2 pair and the singleton
    # all survive the production apply.
    assert SURVIVOR in after["strategies"]
    assert SURVIVOR in after["strategy_results"]
    assert SURVIVOR_RUN in after["research_runs"]
    for sid_ in (T24_LEGIT, T2_LEGIT, SINGLETON):
        assert sid_ in after["strategies"]
    assert T2_LEGIT in after["strategy_results"]
    assert T24_LEGIT_RUN in after["research_runs"]

    report = json.loads(report_path.read_text())
    assert report["report_version"] == 2
    assert report["guards"] == {
        "production_db": True,
        "production_apply_authorized": True,
        "foreign_keys_enabled": True,
        "expected_plan_used": True,
        "backup_rebound_in_transaction": True,
    }
    assert report["foreign_key_check"] == {"violations": 0}
    assert report["convergence"]["converged"] is True
    assert report["deleted"] == {
        "strategy_results": report["plan"]["strategy_results"],
        "strategies": report["plan"]["strategies"],
        "research_runs": report["plan"]["research_runs"],
    }
    assert report["plan"]["strategy_ids"] == EXPECTED_STRATEGY_IDS

    conn = sqlite3.connect(prod_db)
    try:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    assert "Production apply authorized" in out


# ---------------------------------------------------------------------------
# 8./9. the flag keeps the in-transaction invariants
# ---------------------------------------------------------------------------


def test_allow_flag_keeps_rollback_invariants(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
    monkeypatch: Any,
) -> None:
    """Forced non-convergence on a production-shaped target → ApplyError and
    a full rollback."""
    import detect_issue28_duplicates as det

    prod_db, prod_repo = prod_env
    before = _row_sets(prod_db)

    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)
    backup = _make_backup(prod_db, tmp_path)

    real_detect = det.detect
    calls = {"n": 0}

    def fake_detect(conn, db_path=None, repo_root=None):
        calls["n"] += 1
        report = real_detect(conn, db_path=db_path, repo_root=repo_root)
        if calls["n"] >= 2:
            # In-transaction convergence check: fabricate a remaining
            # delete-safe proposal so COMMIT must be refused.
            report["summary"]["strategies"]["delete-safe"] = 1
        return report

    monkeypatch.setattr(det, "detect", fake_detect)

    try:
        det.run_apply(
            prod_db,
            prod_repo,
            backup,
            None,
            vacuum=False,
            expected_plan=str(plan_path),
            allow_production=True,
        )
        raised = None
    except det.ApplyError as exc:
        raised = exc
    assert raised is not None, "non-convergence must raise ApplyError"
    assert "refusing to COMMIT" in str(raised) or "delete-safe" in str(raised)

    monkeypatch.undo()

    # Full rollback on the production-shaped target.
    assert _row_sets(prod_db) == before


def test_allow_flag_keeps_toctou_rebind_invariant(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
    monkeypatch: Any,
) -> None:
    """Target drift between preflight and BEGIN IMMEDIATE refuses with zero
    writes even under the production flag."""
    import detect_issue28_duplicates as det

    prod_db, prod_repo = prod_env
    plan_path = tmp_path / "plan.json"
    _gen_plan(prod_db, prod_repo, plan_path, capsys)

    before = _row_sets(prod_db)
    backup = _make_backup(prod_db, tmp_path)

    real_verify_backup = det.verify_backup

    def drifting_verify_backup(*verify_args, **verify_kwargs):
        info = real_verify_backup(*verify_args, **verify_kwargs)
        # verify_backup has just confirmed backup ≡ target; drift the target
        # through a separate connection before run_apply takes the write lock.
        drift = sqlite3.connect(prod_db)
        try:
            drift.execute(
                "INSERT INTO markets(market_id, event_id, league, title,"
                " starts_at, rules, rules_verified, neg_risk, payload_json)"
                " VALUES ('toctou-drift', 'ev', 'epl', 'm',"
                " '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')"
            )
            drift.commit()
        finally:
            drift.close()
        return info

    monkeypatch.setattr(det, "verify_backup", drifting_verify_backup)

    try:
        det.run_apply(
            prod_db,
            prod_repo,
            backup,
            None,
            vacuum=False,
            expected_plan=str(plan_path),
            allow_production=True,
        )
        raised = None
    except det.Refused as exc:
        raised = exc
    assert raised is not None, "backup↔target drift must raise Refused"
    assert "write lock" in str(raised)
    assert "no longer matches" in str(raised)

    monkeypatch.undo()

    # Zero writes: nothing the plan described was deleted.
    after = _row_sets(prod_db)
    assert after["strategies"] == before["strategies"]
    assert after["strategy_results"] == before["strategy_results"]
    assert after["research_runs"] == before["research_runs"]
    assert {DUP1, DUP2} <= after["strategies"]


# ---------------------------------------------------------------------------
# 10. the flag without --apply is inert
# ---------------------------------------------------------------------------


def test_allow_flag_without_apply_is_inert(
    prod_env: tuple[Path, Path], tmp_path: Path, capsys: Any,
) -> None:
    prod_db, prod_repo = prod_env
    before_sha = _sha256(prod_db)
    plan_path = tmp_path / "plan.json"

    rc, out, err = _run_cli(
        ["--db", str(prod_db), "--repo-root", str(prod_repo),
         "--allow-production-apply", "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err
    assert "--allow-production-apply" in err
    assert "only meaningful with --apply" in err
    assert _sha256(prod_db) == before_sha
    assert plan_path.is_file()
    assert "read-only dry run" in out
