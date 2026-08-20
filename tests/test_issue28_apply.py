"""Tests for the guarded ``--apply`` cleanup (#45 Phase 2).

The detector stays the single deletion authority: apply deletes exactly the
``delete-safe`` set, nothing more, and only behind the Phase-2 guards:

1. apply deletes exactly the detector's delete-safe set (survivors, the
   legit T24+T2 pair and singletons untouched);
2. apply is idempotent (second run: rc 0, 0 deleted, converged);
3. foreign-key integrity holds after apply;
4. backup verification refusals (exit 2, stderr reason, DB untouched);
5. a correct ``.sha256`` sidecar verifies;
6. the production ``data/trader.db`` hard guard refuses (exit 2);
7./8. evolution / paired-evaluator artifact references preserve duplicates;
9. ``--plan`` is a read-only dry-run artifact;
10. VACUUM is opt-in and strictly outside the correctness transaction;
11. review cohorts (cross-run lineage) are never deleted;
12. the CLI subprocess apply path works end to end.

Every successful ``--apply`` is driven by a reviewed ``--expected-plan``
artifact (R2 review 4978996319): apply refuses without one.  The plan must
be generated from the state apply will see — after any fixture mutation
that changes the delete-safe set — and re-generated fresh (empty) for
idempotent re-applies over an already-clean DB.

All expected numbers are derived from the fixtures built below.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from trader.storage import Storage

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from detect_issue28_duplicates import (  # noqa: E402
    connect_read_only,
    detect,
    is_production_db,
    main,
)

RUN = "20260814T120042Z"
RUN2 = "20260808T045913Z"

# Fixture (a): one #28 fingerprint-churn T24 cohort on mkt1 — three siblings,
# same definition/lifecycle/mode/material decision, distinct -t24-<fp> infixes
# and one research run per sibling.  The newest active row survives; the two
# superseded churn siblings are the delete-safe duplicates.
FP1, FP2, FP3 = "c2ddb4b29ce4", "d549a75a0c5b", "4e3a8a0ffb86"
DUP1 = f"daily-{RUN}-m001-t24-{FP1}-1_1_1-conservative"
DUP2 = f"daily-{RUN}-m001-t24-{FP2}-1_1_1-conservative"
SURVIVOR = f"daily-{RUN}-m001-t24-{FP3}-1_1_1-conservative"
DUP1_RUN = f"daily-{RUN}-m001-t24-{FP1}"
DUP2_RUN = f"daily-{RUN}-m001-t24-{FP2}"
SURVIVOR_RUN = f"daily-{RUN}-m001-t24-{FP3}"

# Cross-run cohort (fixture for case 11): same market, two daily runs.
XRUN_A = f"daily-{RUN2}-m003-t24-aaa111222333-1_1_1-conservative"
XRUN_B = f"daily-{RUN}-m004-t24-bbb444555666-1_1_1-conservative"

EXPECTED_STRATEGY_IDS = sorted([DUP1, DUP2])
EXPECTED_RESULT_IDS = sorted([DUP1])  # only DUP1 carries a settled result
EXPECTED_RESEARCH_IDS = sorted([DUP1_RUN, DUP2_RUN])


def _rid(run: str, cand: str, fp: str | None = None) -> str:
    """Canonical research id: daily-<run>-<cand>[-t24-<fp12>]."""
    infix = f"-t24-{fp}" if fp else ""
    return f"daily-{run}-{cand}{infix}"


def _sid(
    run: str, cand: str, fp: str | None = None, *, t2: bool = False,
    version: str = "1_1_1", mode: str = "conservative",
) -> str:
    """Canonical strategy id (see trader/daily.py _finalize_candidate)."""
    if t2:
        infix = f"-t2-{fp}" if fp else "-t2"
    else:
        infix = f"-t24-{fp}" if fp else ""
    return f"daily-{run}-{cand}{infix}-{version}-{mode}"


def _mk_market(conn: sqlite3.Connection, market_id: str) -> None:
    conn.execute(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
        " rules, rules_verified, neg_risk, payload_json)"
        " VALUES (?, 'ev', 'epl', 'm', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')",
        (market_id,),
    )


def _mk_run(
    conn: sqlite3.Connection, run_id: str, market_id: str, phase: str,
    created_at: str,
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at,"
        " assessment_json) VALUES (?, ?, ?, ?, '{}')",
        (run_id, market_id, phase, created_at),
    )


def _mk_strategy(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    market_id: str,
    research_id: str,
    phase: str,
    created_at: str,
    status: str = "candidate",
    covered: tuple[str, ...] = ("home",),
    mode: str = "conservative",
    definition_id: int | None = None,
    lifecycle: str | None = "live",
    snapshot_id: int | None = None,
    limit_price: str = "0.42",
) -> None:
    payload = json.dumps(
        {
            "market_id": market_id,
            "mode": mode,
            "covered_outcomes": list(covered),
            "side": covered[0] if covered else "home",
            "limit_price": limit_price,
            "instrument_token_id": 12345,
            "max_loss_fraction": 0.02,
            "risk_budget_multiplier": 1.0,
            "excluded_outcome": None,
        }
    )
    conn.execute(
        "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline,"
        " status, valid_until, payload_json, strategy_definition_id,"
        " market_snapshot_id, decision_phase, definition_lifecycle, created_at)"
        " VALUES (?, ?, ?, ?, 0, ?, '2026-08-17T00:00:00Z', ?, ?, ?, ?, ?, ?)",
        (
            strategy_id, research_id, market_id, mode, status, payload,
            definition_id, snapshot_id, phase, lifecycle, created_at,
        ),
    )


def _mk_result(
    conn: sqlite3.Connection, strategy_id: str, market_id: str,
    resolved_at: str, hit: int = 1,
) -> None:
    conn.execute(
        "INSERT INTO strategy_results(strategy_id, market_id, resolved_at,"
        " winning_outcome, decision_hit, decision_return_per_share,"
        " execution_status, payload_json)"
        " VALUES (?, ?, ?, 'home', ?, '0.4', 'not_executed', '{}')",
        (strategy_id, market_id, resolved_at, hit),
    )


def _mk_snapshot(
    conn: sqlite3.Connection, snapshot_id: int, market_id: str,
) -> None:
    conn.execute(
        "INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)"
        " VALUES (?, ?, '2026-08-14T00:00:00Z', '{}')",
        (snapshot_id, market_id),
    )


def _open_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _detect(db_path: Path) -> dict:
    """Hermetic detect(): no file evidence roots, empty audit tables."""
    return detect(
        connect_read_only(db_path), db_path=str(db_path), evidence_roots=[]
    )


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    """Schema-initialized DB living directly in tmp_path (NOT under data/)."""
    path = tmp_path / "trader.db"
    with Storage.open(path) as storage:
        storage.initialize()
    return path


def _build_fixture(
    db_path: Path, *, cross_run: bool = False,
) -> dict[str, list[str]]:
    """Populate the standard Phase-2 fixture and return the expected state.

    (a) mkt1 — the #28 churn cohort: DUP1/DUP2 delete-safe, SURVIVOR kept
        (results on SURVIVOR and on DUP1 only);
    (b) mkt2 — a legitimate T24 + T2 pair (two singleton cohorts);
    (c) mkt3 — a singleton market;
    (d) mkt4 — optional cross-run T24 cohort (always requires review).
    """
    conn = _open_rw(db_path)

    # (a) #28 fingerprint-churn cohort.
    _mk_market(conn, "mkt1")
    for fp, status, created, with_result in [
        (FP1, "superseded", "2026-08-14T12:30:00Z", True),
        (FP2, "superseded", "2026-08-14T13:00:00Z", False),
        (FP3, "candidate", "2026-08-14T14:00:00Z", True),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn,
            strategy_id=_sid(RUN, "m001", fp),
            market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24",
            created_at=created,
            status=status,
        )
        if with_result:
            _mk_result(
                conn, _sid(RUN, "m001", fp), "mkt1", "2026-08-16T01:00:00Z"
            )

    # (b) Legitimate T24 + T2 pair.
    _mk_market(conn, "mkt2")
    _mk_run(conn, _rid(RUN, "m002", "aaa111222333"), "mkt2", "T24",
            "2026-08-14T01:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m002", "aaa111222333"), market_id="mkt2",
        research_id=_rid(RUN, "m002", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z",
    )
    _mk_run(conn, f"daily-{RUN}-m002-t2", "mkt2", "T2",
            "2026-08-15T20:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m002", t2=True), market_id="mkt2",
        research_id=f"daily-{RUN}-m002-t2",
        phase="T2", created_at="2026-08-15T20:00:00Z",
    )
    _mk_result(
        conn, _sid(RUN, "m002", t2=True), "mkt2", "2026-08-16T01:00:00Z"
    )

    # (c) Singleton market.
    _mk_market(conn, "mkt3")
    _mk_run(conn, _rid(RUN2, "m005", "ccc777888999"), "mkt3", "T24",
            "2026-08-08T09:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN2, "m005", "ccc777888999"), market_id="mkt3",
        research_id=_rid(RUN2, "m005", "ccc777888999"),
        phase="T24", created_at="2026-08-08T09:00:00Z",
    )

    # (d) Cross-run T24 cohort — never delete-safe.
    if cross_run:
        _mk_market(conn, "mkt4")
        _mk_snapshot(conn, 1, "mkt4")
        _mk_snapshot(conn, 2, "mkt4")
        _mk_run(conn, _rid(RUN2, "m003", "aaa111222333"), "mkt4", "T24",
                "2026-08-08T10:00:00Z")
        _mk_strategy(
            conn, strategy_id=XRUN_A, market_id="mkt4",
            research_id=_rid(RUN2, "m003", "aaa111222333"),
            phase="T24", created_at="2026-08-08T10:00:00Z",
            status="superseded", snapshot_id=1,
        )
        _mk_run(conn, _rid(RUN, "m004", "bbb444555666"), "mkt4", "T24",
                "2026-08-14T12:30:00Z")
        _mk_strategy(
            conn, strategy_id=XRUN_B, market_id="mkt4",
            research_id=_rid(RUN, "m004", "bbb444555666"),
            phase="T24", created_at="2026-08-14T12:30:00Z",
            status="candidate", snapshot_id=2,
        )

    conn.commit()
    conn.close()
    return {
        "strategies": EXPECTED_STRATEGY_IDS,
        "strategy_results": EXPECTED_RESULT_IDS,
        "research_runs": EXPECTED_RESEARCH_IDS,
    }


def _make_backup(db_path: Path, tmp_path: Path, name: str = "backup.db",
                 *, sidecar: str | None = None,
                 write_sidecar: bool = True) -> Path:
    """Copy the fixture DB via the sqlite3 backup API (+ optional sidecar).

    ``sidecar`` writes that exact digest into ``<backup>.sha256`` — pass the
    correct hash for the ok-path or junk for the mismatch path.
    """
    backup = tmp_path / name
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(backup)
    src.backup(dst)
    dst.close()
    src.close()
    if sidecar is not None:
        (tmp_path / f"{name}.sha256").write_text(
            f"{sidecar}  {name}\n", encoding="utf-8"
        )
    elif write_sidecar:
        # Default: a correct sidecar (verified backups are mandatory for
        # apply since the blocker-3 hardening).
        (tmp_path / f"{name}.sha256").write_text(
            f"{_sha256(backup)}  {name}\n", encoding="utf-8"
        )
    return backup


def _correct_sidecar(backup: Path) -> str:
    return hashlib.sha256(backup.read_bytes()).hexdigest()


def _table_ids(db_path: Path, table: str, column: str) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        return {
            row[0]
            for row in conn.execute(f"SELECT {column} FROM {table}")
        }
    finally:
        conn.close()


def _row_sets(db_path: Path) -> dict[str, set[str]]:
    return {
        "strategies": _table_ids(db_path, "strategies", "id"),
        "strategy_results": _table_ids(db_path, "strategy_results",
                                       "strategy_id"),
        "research_runs": _table_ids(db_path, "research_runs", "id"),
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_cli(args: list[str], capsys: Any) -> tuple[int, str, str]:
    rc = main(args)
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _apply_args(db: Path, tmp_path: Path, backup: Path,
                report: Path | None = None, **extra: str) -> list[str]:
    args = [
        "--db", str(db),
        "--repo-root", str(tmp_path / "repo-root"),
        "--apply",
        "--backup", str(backup),
    ]
    if report is not None:
        args += ["--apply-report", str(report)]
    for flag, value in extra.items():
        args += [f"--{flag.replace('_', '-')}", value]
    return args


def _gen_plan(db: Path, repo_root: Path, plan_path: Path, capsys: Any) -> None:
    """Generate the operator-reviewed plan artifact for a subsequent apply.

    The plan must describe the state that apply will see: call this AFTER any
    fixture mutation that changes the delete-safe set.
    """
    rc, _, err = _run_cli(
        ["--db", str(db), "--repo-root", str(repo_root), "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err


# ---------------------------------------------------------------------------
# 1. apply deletes exactly the detector's delete-safe set
# ---------------------------------------------------------------------------


def test_apply_deletes_exactly_the_delete_safe_set(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    expected = _build_fixture(db_path)
    before = _row_sets(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    report_path = tmp_path / "apply.json"
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)

    rc, out, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, report_path,
                    expected_plan=str(plan_path)), capsys
    )
    assert rc == 0, err
    after = _row_sets(db_path)

    # Exactly the delete-safe duplicates and their dependants are gone.
    assert before["strategies"] - after["strategies"] == set(
        expected["strategies"]
    )
    assert before["strategy_results"] - after["strategy_results"] == set(
        expected["strategy_results"]
    )
    assert before["research_runs"] - after["research_runs"] == set(
        expected["research_runs"]
    )

    # Survivor + its result + its research run untouched.
    assert SURVIVOR in after["strategies"]
    assert SURVIVOR in after["strategy_results"]
    assert SURVIVOR_RUN in after["research_runs"]

    # Legit T24+T2 pair and the singleton untouched.
    for sid_ in (
        _sid(RUN, "m002", "aaa111222333"),
        _sid(RUN, "m002", t2=True),
        _sid(RUN2, "m005", "ccc777888999"),
    ):
        assert sid_ in after["strategies"]
    assert _sid(RUN, "m002", t2=True) in after["strategy_results"]
    assert _rid(RUN, "m002", "aaa111222333") in after["research_runs"]

    # Apply report counts match the fixture-derived expectations exactly.
    report = json.loads(report_path.read_text())
    assert report["mode"] == "apply"
    assert report["report_version"] == 2
    assert report["backup"]["verified"] is True
    assert report["backup"]["sha256"] == _sha256(backup)
    assert report["backup"]["bytes"] == backup.stat().st_size
    assert report["guards"] == {
        "production_db": False, "production_apply_authorized": False,
        "foreign_keys_enabled": True,
        "expected_plan_used": True,
        "backup_rebound_in_transaction": True,
    }
    assert report["plan"]["strategy_ids"] == expected["strategies"]
    assert report["plan"]["result_strategy_ids"] == expected[
        "strategy_results"
    ]
    assert report["plan"]["research_ids"] == expected["research_runs"]
    assert report["deleted"] == {
        "strategy_results": len(expected["strategy_results"]),
        "strategies": len(expected["strategies"]),
        "research_runs": len(expected["research_runs"]),
    }
    assert report["deleted"] == {
        "strategy_results": report["plan"]["strategy_results"],
        "strategies": report["plan"]["strategies"],
        "research_runs": report["plan"]["research_runs"],
    }
    assert report["foreign_key_check"] == {"violations": 0}
    assert report["convergence"]["converged"] is True
    assert "Deleted:" in out


# ---------------------------------------------------------------------------
# 2. idempotency
# ---------------------------------------------------------------------------


def test_apply_is_idempotent(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    _build_fixture(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)

    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, tmp_path / "apply1.json",
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err
    after_first = _row_sets(db_path)

    # Re-verify a fresh restore point: after the first apply the target has
    # changed, so the original backup is now stale by design (blocker 3.3).
    backup2 = _make_backup(db_path, tmp_path, "backup2.db")
    # And a fresh (now empty) reviewed plan of the cleaned state.
    plan2_path = tmp_path / "plan2.json"
    _gen_plan(db_path, repo_root, plan2_path, capsys)
    assert json.loads(plan2_path.read_text())["strategy_ids"] == []
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup2, tmp_path / "apply2.json",
                    expected_plan=str(plan2_path)),
        capsys,
    )
    assert rc == 0, err
    assert _row_sets(db_path) == after_first

    second = json.loads((tmp_path / "apply2.json").read_text())
    assert second["deleted"] == {
        "strategy_results": 0, "strategies": 0, "research_runs": 0,
    }
    assert second["convergence"]["converged"] is True

    # A direct detect() proposes no delete-safe row anywhere.
    report = _detect(db_path)
    for table in ("strategies", "strategy_results", "research_runs"):
        assert report["summary"][table]["delete-safe"] == 0, table


# ---------------------------------------------------------------------------
# 3. FK integrity after apply
# ---------------------------------------------------------------------------


def test_foreign_key_integrity_after_apply(db_path: Path, tmp_path: Path,
                                           capsys: Any) -> None:
    _build_fixture(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err

    conn = _open_rw(db_path)
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        orphans = conn.execute(
            "SELECT COUNT(*) FROM strategy_results sr"
            " LEFT JOIN strategies s ON s.id = sr.strategy_id"
            " WHERE s.id IS NULL"
        ).fetchone()[0]
        assert orphans == 0
        remaining = conn.execute(
            "SELECT COUNT(*) FROM strategy_results sr"
            " JOIN strategies s ON s.id = sr.strategy_id"
        ).fetchone()[0]
        assert remaining == len(_table_ids(db_path, "strategy_results",
                                           "strategy_id"))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. backup verification refusals (exit 2, stderr reason, DB untouched)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "scenario",
    [
        "missing-backup-flag",
        "nonexistent-path",
        "not-sqlite",
        "wrong-sidecar",
        "wrong-explicit-hex",
        "different-schema",
    ],
)
def test_backup_verification_refusals(
    db_path: Path, tmp_path: Path, capsys: Any, scenario: str,
) -> None:
    _build_fixture(db_path)
    before = _sha256(db_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    # Every scenario except missing-backup-flag still supplies a valid
    # reviewed plan so the refusal demonstrably comes from the backup stage.
    plan_path = tmp_path / "plan.json"
    if scenario != "missing-backup-flag":
        _gen_plan(db_path, repo_root, plan_path, capsys)
        expected_plan = str(plan_path)
    else:
        expected_plan = None

    args: list[str] = []
    if scenario == "missing-backup-flag":
        args = ["--db", str(db_path), "--repo-root",
                str(repo_root), "--apply"]
    elif scenario == "nonexistent-path":
        args = _apply_args(db_path, tmp_path, tmp_path / "nope.db",
                           expected_plan=expected_plan)
    elif scenario == "not-sqlite":
        junk = tmp_path / "junk.db"
        junk.write_bytes(b"not a sqlite database at all" * 8)
        args = _apply_args(db_path, tmp_path, junk,
                           expected_plan=expected_plan)
    elif scenario == "wrong-sidecar":
        backup = _make_backup(
            db_path, tmp_path, sidecar="0" * 64,
        )
        args = _apply_args(db_path, tmp_path, backup,
                           expected_plan=expected_plan)
    elif scenario == "wrong-explicit-hex":
        backup = _make_backup(db_path, tmp_path)
        args = _apply_args(
            db_path, tmp_path, backup, backup_sha256="f" * 64,
            expected_plan=expected_plan,
        )
    elif scenario == "different-schema":
        other = tmp_path / "other.db"
        with Storage.open(other) as storage:
            storage.initialize()
        conn = sqlite3.connect(other)
        conn.execute("CREATE TABLE unrelated_scratch(x TEXT)")
        conn.commit()
        conn.close()
        src = sqlite3.connect(other)
        dst = sqlite3.connect(tmp_path / "wrong-target.db")
        src.backup(dst)
        dst.close()
        src.close()
        args = _apply_args(db_path, tmp_path, tmp_path / "wrong-target.db",
                           expected_plan=expected_plan)

    rc, out, err = _run_cli(args, capsys)
    assert rc == 2, err
    assert "refused" in err
    assert err.strip()
    # Refusals must never modify the target.
    assert _sha256(db_path) == before
    assert _row_sets(db_path)["strategies"] >= {DUP1, DUP2}


# ---------------------------------------------------------------------------
# 5. correct sidecar verifies
# ---------------------------------------------------------------------------


def test_correct_sidecar_backup_applies(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    _build_fixture(db_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)
    backup = _make_backup(db_path, tmp_path)
    # Sidecar written after the backup exists (correct digest).
    (tmp_path / "backup.db.sha256").write_text(
        f"{_correct_sidecar(backup)}  {backup.name}\n", encoding="utf-8"
    )
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, tmp_path / "apply.json",
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err
    report = json.loads((tmp_path / "apply.json").read_text())
    assert report["backup"]["sha256_source"] == "sidecar"
    assert report["backup"]["sha256"] == _correct_sidecar(backup)
    assert report["backup"]["verified"] is True
    assert DUP1 not in _table_ids(db_path, "strategies", "id")


# ---------------------------------------------------------------------------
# 6. production DB hard guard
# ---------------------------------------------------------------------------


def test_production_db_guard_refuses(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    _build_fixture(db_path)
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    (repo / ".git").mkdir()
    prod_db = repo / "data" / "trader.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(prod_db)
    src.backup(dst)
    dst.close()
    src.close()
    backup = _make_backup(prod_db, tmp_path)
    before = _sha256(prod_db)

    rc, out, err = _run_cli(
        ["--db", str(prod_db), "--repo-root", str(repo), "--apply",
         "--backup", str(backup)],
        capsys,
    )
    assert rc == 2
    assert "production" in err
    assert "refused" in err
    assert _sha256(prod_db) == before
    # Nothing was deleted from the production-shaped copy.
    assert _table_ids(prod_db, "strategies", "id") >= {DUP1, DUP2}

    # The argparse default --db (script parent's ../data/trader.db) is
    # production-shaped: this worktree IS a repo checkout (git worktree).
    default_db = (
        Path(detect.__code__.co_filename).resolve().parent.parent
        / "data" / "trader.db"
    )
    assert is_production_db(default_db) is True


def test_production_guard_worktree_shape_without_git(
    tmp_path: Path, db_path: Path,
) -> None:
    """The .git-less fallback: scripts/<this script> + trader/ directory."""
    _build_fixture(db_path)
    repo = tmp_path / "repo2"
    (repo / "data").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "trader").mkdir()
    (repo / "scripts" / "detect_issue28_duplicates.py").write_text(
        "#!/usr/bin/env python3\n", encoding="utf-8"
    )
    prod_db = repo / "data" / "trader.db"
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(prod_db)
    src.backup(dst)
    dst.close()
    src.close()
    assert is_production_db(prod_db) is True
    # A same-named DB outside a data/ directory is not production-shaped.
    assert is_production_db(db_path) is False


# ---------------------------------------------------------------------------
# 7./8. evolution / paired-evaluator artifact references preserve duplicates
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("relative", "filename", "label"),
    [
        ("data/evolution/notes.md", "notes.md", "evolution"),
        ("data/evals/paired/report.json", "report.json", "evals"),
    ],
)
def test_evidence_artifact_reference_preserves_duplicate_on_apply(
    db_path: Path, tmp_path: Path, capsys: Any,
    relative: str, filename: str, label: str,
) -> None:
    _build_fixture(db_path)
    repo_root = tmp_path / "evo-repo"
    evidence_dir = repo_root / relative
    evidence_dir.mkdir(parents=True)
    (evidence_dir / filename).write_text(
        f"# artifact\nstrategy-of-record: {DUP1}\nresearch: {DUP1_RUN}\n",
        encoding="utf-8",
    )
    backup = _make_backup(db_path, tmp_path)
    # The plan must be generated AFTER the evidence artifacts exist: their
    # references demote DUP1 to preserve, so the reviewed ids are [DUP2].
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)
    assert json.loads(plan_path.read_text())["strategy_ids"] == [DUP2]

    rc, _, err = _run_cli(
        ["--db", str(db_path), "--repo-root", str(repo_root), "--apply",
         "--backup", str(backup), "--expected-plan", str(plan_path),
         "--apply-report", str(tmp_path / "apply.json")],
        capsys,
    )
    assert rc == 0, err

    strategies = _table_ids(db_path, "strategies", "id")
    runs = _table_ids(db_path, "research_runs", "id")
    # The artifact-referenced duplicate and its research run survive...
    assert DUP1 in strategies
    assert DUP1_RUN in runs
    # ...while the unreferenced churn sibling is still deleted.
    assert DUP2 not in strategies
    assert DUP2_RUN not in runs

    report = json.loads((tmp_path / "apply.json").read_text())
    assert report["plan"]["strategy_ids"] == [DUP2]
    assert report["plan"]["research_ids"] == [DUP2_RUN]
    assert report["plan"]["result_strategy_ids"] == []
    assert report["convergence"]["converged"] is True


# ---------------------------------------------------------------------------
# 9. --plan dry run stays read-only
# ---------------------------------------------------------------------------


def test_plan_artifact_is_read_only(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    expected = _build_fixture(db_path)
    before = _sha256(db_path)
    before_rows = _row_sets(db_path)
    plan_path = tmp_path / "plan.json"

    rc, out, err = _run_cli(
        ["--db", str(db_path), "--repo-root", str(tmp_path / "repo-root"),
         "--plan", str(plan_path)],
        capsys,
    )
    assert rc == 0, err
    assert _sha256(db_path) == before
    assert _row_sets(db_path) == before_rows
    assert "read-only dry run" in out

    plan = json.loads(plan_path.read_text())
    assert plan["strategy_ids"] == expected["strategies"]
    assert plan["result_strategy_ids"] == expected["strategy_results"]
    assert plan["research_ids"] == expected["research_runs"]
    assert plan["plan_counts"] == {
        "strategies": len(expected["strategies"]),
        "strategy_results": len(expected["strategy_results"]),
        "research_runs": len(expected["research_runs"]),
    }
    assert plan["db_path"] == "trader.db"
    assert "summary" in plan
    assert "read-only" in plan["notes"]["read_only"]
    assert "backup" in plan["notes"]["apply_requires_verified_backup"]
    assert "guard" in plan["notes"]["production_guard"]


# ---------------------------------------------------------------------------
# 10. VACUUM opt-in, strictly after the transaction
# ---------------------------------------------------------------------------


def test_vacuum_opt_in(db_path: Path, tmp_path: Path, capsys: Any) -> None:
    _build_fixture(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)

    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, tmp_path / "apply.json",
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err
    assert json.loads((tmp_path / "apply.json").read_text())["vacuum"] == {
        "requested": False, "executed": False,
    }

    # Fresh restore point for the second apply (blocker 3.3: the original
    # backup is stale once the first apply has changed the target) and a
    # fresh empty plan of the already-clean state.
    backup_vac = _make_backup(db_path, tmp_path, "backup-vac.db")
    plan_vac = tmp_path / "plan-vac.json"
    _gen_plan(db_path, repo_root, plan_vac, capsys)
    assert json.loads(plan_vac.read_text())["strategy_ids"] == []
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup_vac,
                    tmp_path / "apply-vacuum.json",
                    expected_plan=str(plan_vac)) + ["--vacuum"],
        capsys,
    )
    assert rc == 0, err
    report = json.loads((tmp_path / "apply-vacuum.json").read_text())
    assert report["vacuum"] == {"requested": True, "executed": True}

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()
    assert _detect(db_path)["summary"]["strategies"]["delete-safe"] == 0


# ---------------------------------------------------------------------------
# 11. review cohorts are never deleted
# ---------------------------------------------------------------------------


def test_review_cohorts_never_deleted(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    _build_fixture(db_path, cross_run=True)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)

    pre = _detect(db_path)
    assert pre["summary"]["cohorts"]["review-cross-run-lineage"] == 1

    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, tmp_path / "apply.json",
                    expected_plan=str(plan_path)),
        capsys,
    )
    assert rc == 0, err

    strategies = _table_ids(db_path, "strategies", "id")
    runs = _table_ids(db_path, "research_runs", "id")
    # Both cross-run siblings and their research runs remain.
    assert {XRUN_A, XRUN_B} <= strategies
    assert {
        _rid(RUN2, "m003", "aaa111222333"),
        _rid(RUN, "m004", "bbb444555666"),
    } <= runs

    report = json.loads((tmp_path / "apply.json").read_text())
    assert XRUN_A not in report["plan"]["strategy_ids"]
    assert XRUN_B not in report["plan"]["strategy_ids"]
    assert report["plan"]["strategy_ids"] == EXPECTED_STRATEGY_IDS


# ---------------------------------------------------------------------------
# Empty-plan no-op + explicit --backup-sha256 forms
# ---------------------------------------------------------------------------


def test_empty_plan_apply_is_a_successful_no_op(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """A DB with nothing delete-safe applies as an exit-0 empty-plan no-op."""
    _build_fixture(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, tmp_path / "pre.json",
                    expected_plan=str(plan_path)), capsys
    )
    assert rc == 0, err
    assert _detect(db_path)["summary"]["strategies"]["delete-safe"] == 0

    # Second apply over an already-clean DB: a fresh empty reviewed plan.
    clean_backup = _make_backup(db_path, tmp_path, name="clean.db")
    clean_plan = tmp_path / "clean-plan.json"
    _gen_plan(db_path, repo_root, clean_plan, capsys)
    rc, out, err = _run_cli(
        _apply_args(db_path, tmp_path, clean_backup,
                    tmp_path / "noop.json", expected_plan=str(clean_plan)),
        capsys,
    )
    assert rc == 0, err
    report = json.loads((tmp_path / "noop.json").read_text())
    assert report["plan"]["strategies"] == 0
    assert report["plan"]["strategy_ids"] == []
    assert report["deleted"] == {
        "strategy_results": 0, "strategies": 0, "research_runs": 0,
    }
    assert report["convergence"]["converged"] is True


def test_explicit_backup_sha256_forms(
    db_path: Path, tmp_path: Path, capsys: Any,
) -> None:
    """The explicit value wins over the sidecar; the checksum-file form is
    accepted too."""
    _build_fixture(db_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    _gen_plan(db_path, repo_root, plan_path, capsys)
    # A deliberately WRONG sidecar, to prove the explicit value overrides it.
    backup = _make_backup(db_path, tmp_path, sidecar="0" * 64)
    digest = _correct_sidecar(backup)
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup, backup_sha256=digest,
                    expected_plan=str(plan_path)), capsys
    )
    assert rc == 0, err

    # The already-clean DB re-applied with the checksum-FILE form: a fresh
    # backup plus a sha256sum-style checksum file passed via --backup-sha256,
    # and a fresh empty reviewed plan.
    backup2 = _make_backup(db_path, tmp_path, name="second.db")
    plan2_path = tmp_path / "plan2.json"
    _gen_plan(db_path, repo_root, plan2_path, capsys)
    assert json.loads(plan2_path.read_text())["strategy_ids"] == []
    checksum_file = tmp_path / "checksums.txt"
    checksum_file.write_text(
        f"{_correct_sidecar(backup2)}  {backup2.name}\n", encoding="utf-8"
    )
    rc, _, err = _run_cli(
        _apply_args(db_path, tmp_path, backup2,
                    backup_sha256=str(checksum_file),
                    expected_plan=str(plan2_path)),
        capsys,
    )
    assert rc == 0, err


# ---------------------------------------------------------------------------
# 12. CLI subprocess apply
# ---------------------------------------------------------------------------


def test_cli_subprocess_apply(
    db_path: Path, tmp_path: Path,
) -> None:
    _build_fixture(db_path)
    backup = _make_backup(db_path, tmp_path)
    repo_root = tmp_path / "repo-root"
    repo_root.mkdir()
    plan_path = tmp_path / "plan.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "detect_issue28_duplicates.py"),
            "--db", str(db_path),
            "--repo-root", str(repo_root),
            "--plan", str(plan_path),
        ],
        capture_output=True, text=True, cwd=str(SCRIPTS.parent),
    )
    assert proc.returncode == 0, proc.stderr
    base = [
        sys.executable,
        str(SCRIPTS / "detect_issue28_duplicates.py"),
        "--db", str(db_path),
        "--repo-root", str(repo_root),
        "--apply",
        "--backup", str(backup),
        "--expected-plan", str(plan_path),
    ]

    proc = subprocess.run(
        base, capture_output=True, text=True, cwd=str(SCRIPTS.parent)
    )
    assert proc.returncode == 0, proc.stderr
    assert "Deleted:" in proc.stdout
    assert "strategy_results=1" in proc.stdout
    assert DUP1 not in _table_ids(db_path, "strategies", "id")

    # Rerun over the cleaned DB: a fresh empty plan is the reviewed artifact.
    plan_rerun = tmp_path / "plan-rerun.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "detect_issue28_duplicates.py"),
            "--db", str(db_path),
            "--repo-root", str(repo_root),
            "--plan", str(plan_rerun),
        ],
        capture_output=True, text=True, cwd=str(SCRIPTS.parent),
    )
    assert proc.returncode == 0, proc.stderr
    rerun_base = [
        sys.executable,
        str(SCRIPTS / "detect_issue28_duplicates.py"),
        "--db", str(db_path),
        "--repo-root", str(repo_root),
        "--apply",
        "--backup", str(_make_backup(db_path, tmp_path, "backup-rerun.db")),
        "--expected-plan", str(plan_rerun),
    ]
    rerun = subprocess.run(
        rerun_base, capture_output=True, text=True, cwd=str(SCRIPTS.parent)
    )
    assert rerun.returncode == 0, rerun.stderr
    assert "strategy_results=0" in rerun.stdout
    assert rerun.stdout.count("converged=True") == 1
