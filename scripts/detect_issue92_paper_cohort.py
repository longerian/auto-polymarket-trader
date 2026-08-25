#!/usr/bin/env python3
"""Read-only detector for the issue #92 paper false-positive cohort.

The #92 bug: ``ExecutionService._reconcile_project_orders()`` treated every
tracked order as remote and called ``live.order(remote_order_id)`` — paper
orders (``remote_order_id LIKE 'paper-%'``) were therefore marked
``unknown_remote`` and each grew a false ``remote_order_detail_unavailable``
blocker diagnostic. 23 historical paper orders are stranded this way and
their strategy_results were recorded as ``not_executed`` (paper settlement
never saw them selected).

Discipline (#45-style guarded repair, per implementation contract comment
5403118145):

    read-only detector
    -> machine-readable repair plan
    -> review exact cohort
    -> guarded apply
    -> post-apply convergence check

Default mode NEVER mutates the database (opened read-only). ``--apply``
performs the reviewed repair only:

    order.status: unknown_remote -> PAPER
    resolve the order-scoped false remote_order_detail_unavailable diagnostic

After apply, the repaired ``scripts/paper_settle.py`` selector processes
markets whose resolution is known.

``auto_execution_halted`` (#140) is evidence-gated: the detector never
proposes a positive resolution and never touches it — every open halt
stays ``requires-human-review`` for the operator (an exact causal matcher
is intentionally not implemented; see review 5014229899).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

REPORT_VERSION = 1
PLAN_TOOL = "detect_issue92_paper_cohort"
PLAN_MODE = "plan"
APPLY_REPORT_VERSION = 1

REMOTE_DETAIL_CODE = "remote_order_detail_unavailable"
SYSTEM_HALTED_CODE = "auto_execution_halted"

ACTION_REPAIR_SAFE = "repair-safe"
ACTION_PRESERVE = "preserve"
ACTION_REVIEW = "requires-human-review"

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_FAILED = 3


class Refused(Exception):
    """Guarded apply refused — nothing was mutated."""


class ApplyError(Exception):
    """Apply attempted and failed; the transaction was rolled back."""


# ---------------------------------------------------------------------------
# read-only detection
# ---------------------------------------------------------------------------

def _load_payload_json(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def detect(conn: sqlite3.Connection, db_path: str) -> dict:
    """Read-only detection of the paper false-positive cohort."""
    now_iso = datetime.now(UTC).isoformat()

    candidates = []
    rows = conn.execute(
        """
        SELECT o.id AS order_id, o.remote_order_id, o.strategy_id,
               o.status AS order_status, o.payload_json AS order_payload,
               s.market_id,
               (SELECT sr.execution_status FROM strategy_results sr
                 WHERE sr.strategy_id = o.strategy_id) AS result_status
        FROM orders o
        LEFT JOIN strategies s ON s.id = o.strategy_id
        WHERE o.remote_order_id LIKE 'paper-%'
        ORDER BY o.id
        """
    ).fetchall()

    for row in rows:
        payload = _load_payload_json(row["order_payload"])
        payload_paper = payload.get("paper_trading")
        if not isinstance(payload_paper, bool):
            payload_paper = None

        diagnostics = conn.execute(
            """
            SELECT id, status FROM diagnostics
            WHERE code = ? AND scope_type = 'order' AND scope_id = ?
            """,
            (REMOTE_DETAIL_CODE, str(row["order_id"])),
        ).fetchall()
        open_diag = [d for d in diagnostics if d["status"] == "open"]

        # Review 5014159829: production repair classification fail-closes
        # on missing/unparseable paper_trading evidence (None) or an
        # explicit contradiction (False). Only a positive
        # paper_trading=true payload counts as identity-consistent; the
        # known 23-row incident all carry positive evidence, so the
        # automatic repair cohort is not widened.
        identity_consistent = payload_paper is True

        if row["order_status"] == "unknown_remote" and open_diag:
            if identity_consistent:
                action = ACTION_REPAIR_SAFE
            else:
                # prefix says paper, payload says live -> fail closed,
                # review-only
                action = ACTION_REVIEW
        else:
            action = ACTION_PRESERVE

        candidates.append(
            {
                "order_id": row["order_id"],
                "remote_order_id": row["remote_order_id"],
                "strategy_id": row["strategy_id"],
                "market_id": row["market_id"],
                "order_status": row["order_status"],
                "payload_paper_trading": payload_paper,
                "strategy_result_present": row["result_status"] is not None,
                "execution_status": row["result_status"],
                "remote_detail_diagnostics": [
                    {"id": d["id"], "status": d["status"]} for d in diagnostics
                ],
                "open_remote_detail_diagnostic_ids": [
                    d["id"] for d in open_diag
                ],
                "proposed_action": action,
                "identity_consistent": identity_consistent,
            }
        )

        # ---- auto_execution_halted (#140) evidence gating ----------------
    # Issue #92 review 5014159829: a positive resolution recommendation
    # requires EXACT causal evidence binding the halt to this paper
    # incident. Global absence checks cannot prove that, so every open
    # auto_execution_halted stays requires-human-review; this tool never
    # proposes or performs a resolve for it.
    halted_rows = conn.execute(
        "SELECT id, status, evidence_json FROM diagnostics WHERE code = ?",
        (SYSTEM_HALTED_CODE,),
    ).fetchall()
    halted = [
        {
            "diagnostic_id": r["id"],
            "status": r["status"],
            "proposed_action": (
                ACTION_REVIEW if r["status"] == "open" else "already-resolved"
            ),
        }
        for r in halted_rows
    ]

    summary = {
        "candidates_total": len(candidates),
        ACTION_REPAIR_SAFE: sum(
            1 for c in candidates if c["proposed_action"] == ACTION_REPAIR_SAFE
        ),
        ACTION_PRESERVE: sum(
            1 for c in candidates if c["proposed_action"] == ACTION_PRESERVE
        ),
        ACTION_REVIEW: sum(
            1 for c in candidates if c["proposed_action"] == ACTION_REVIEW
        ),
        "halted_diagnostics": len(halted),
    }
    return {
        "report_version": REPORT_VERSION,
        "tool": PLAN_TOOL,
        "db": Path(db_path).name,
        "generated_at": now_iso,
        "summary": summary,
        "candidates": candidates,
        "auto_execution_halted": halted,
    }


def build_plan_artifact(report: dict, db_path: str) -> dict:
    repair = [
        {
            "order_id": c["order_id"],
            "remote_order_id": c["remote_order_id"],
            "diagnostic_ids": c["open_remote_detail_diagnostic_ids"],
        }
        for c in report["candidates"]
        if c["proposed_action"] == ACTION_REPAIR_SAFE
    ]
    artifact = {
        "report_version": APPLY_REPORT_VERSION,
        "tool": PLAN_TOOL,
        "mode": PLAN_MODE,
        "db": Path(db_path).name,
        "db_sha256": _file_sha256(db_path),
        "generated_at": report["generated_at"],
        "repair_orders": repair,
        "auto_execution_halted": "never-auto-resolved",
    }
    return artifact


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def connect_read_only(db_path: str) -> sqlite3.Connection:
    uri = f"file:{Path(db_path).resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# guarded apply
# ---------------------------------------------------------------------------

def is_production_db(db_path: str) -> bool:
    return Path(db_path).resolve().name == "trader.db" and (
        Path(db_path).resolve().parent.name == "data"
    )


def _logical_digest(conn: sqlite3.Connection) -> str:
    """Whole-DB logical content digest (schema + data) via ``iterdump`` —
    the #45 discipline: a stale backup with identical orders/diagnostics
    but older unrelated durable state (strategies, results, research,
    automation, …) must NOT pass backup validation (R2 review 5014229899).
    Byte-level digests of logically identical SQLite files differ (page
    layout), so the binding is computed on the logical dump."""
    digest = hashlib.sha256()
    for line in conn.iterdump():
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def _user_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
        " AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [r[0] for r in rows]


def _verify_backup(backup_path: str, target_conn: sqlite3.Connection, target_path: str) -> None:
    """#45-grade whole-DB backup verification, under the write lock:
    - sha256 sidecar self-consistency;
    - not the same file as the target;
    - quick_check ok on the backup;
    - same user-table set (schema binding);
    - whole-DB logical-content equality (iterdump digest) with the target
      (R2 review 5014229899: orders/diagnostics-only digest is
      insufficient — a stale backup of the rest of the DB must refuse)."""
    backup = Path(backup_path)
    if not backup.exists():
        raise Refused(f"backup not found: {backup}")
    sidecar = backup.with_name(backup.name + ".sha256")
    if not sidecar.exists():
        raise Refused("backup sha256 sidecar missing (unverified backup)")
    expected = sidecar.read_text().split()[0].strip()
    actual = _file_sha256(str(backup))
    if expected != actual:
        raise Refused("backup sha256 mismatch — backup verification failed")
    if backup.resolve() == Path(target_path).resolve():
        raise Refused("backup is the same file as the target — not a real backup")
    bconn = sqlite3.connect(f"file:{backup.resolve()}?mode=ro", uri=True)
    bconn.row_factory = sqlite3.Row
    try:
        quick = bconn.execute("PRAGMA quick_check").fetchone()[0]
        if str(quick).lower() != "ok":
            raise Refused(f"backup quick_check failed: {quick}")
        if _user_tables(bconn) != _user_tables(target_conn):
            raise Refused(
                "backup user-table set differs from the target — "
                "not a snapshot of this database"
            )
        if _logical_digest(bconn) != _logical_digest(target_conn):
            raise Refused(
                "backup whole-DB logical content does not match the "
                "target — not a snapshot of this DB"
            )
    finally:
        bconn.close()


def _check_expected_plan(
    reviewed: dict, computed: dict, target_path: str
) -> None:
    """Full artifact provenance binding (#45 discipline): tool, mode,
    report version, db name, and the target's exact sha256 (computed
    under the write lock) must all match."""
    for field, expected in (
        ("tool", PLAN_TOOL),
        ("mode", PLAN_MODE),
        ("report_version", APPLY_REPORT_VERSION),
    ):
        if reviewed.get(field) != expected:
            raise Refused(
                f"expected plan {field} mismatch: {reviewed.get(field)!r} "
                f"!= {expected!r}"
            )
    if reviewed.get("db") != Path(target_path).name:
        raise Refused(
            f"expected plan db binding mismatch: {reviewed.get('db')!r} "
            f"!= {Path(target_path).name!r}"
        )
    target_sha = _file_sha256(target_path)
    if reviewed.get("db_sha256") != target_sha:
        raise Refused(
            "expected plan db_sha256 does not match the target database "
            "— refusing (state drifted since review)"
        )
    if reviewed.get("repair_orders") != computed["repair_orders"]:
        raise Refused(
            "computed plan drifts from reviewed expected plan — refusing"
        )


def run_apply(
    db_path: str,
    plan_path: str,
    backup_path: str | None,
    expected_plan: str,
    allow_production: bool,
) -> dict:
    if not expected_plan:
        raise Refused(
            "--expected-plan is a hard precondition (run_apply-level); "
            "refusing: apply without a reviewed exact plan"
        )
    if not backup_path:
        raise Refused("--backup PATH is required with --apply")
    if is_production_db(db_path) and not allow_production:
        raise Refused(
            "production database detected; requires explicit operator "
            "authorization --allow-production-apply"
        )

    with open(expected_plan, encoding="utf-8") as f:
        reviewed = json.load(f)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        # Take the write lock FIRST; plan computation, backup binding and
        # provenance checks all happen inside the same transaction that
        # mutates (no preflight -> transaction TOCTOU window).
        conn.execute("BEGIN IMMEDIATE")
        _verify_backup(backup_path, conn, db_path)
        report = detect(conn, db_path)
        plan = build_plan_artifact(report, db_path)
        _check_expected_plan(reviewed, plan, db_path)

        repair_orders = reviewed["repair_orders"]
        now = datetime.now(UTC).isoformat()
        repaired = 0
        resolved = 0
        for entry in repair_orders:
            cur = conn.execute(
                "UPDATE orders SET status = 'PAPER', updated_at = ? "
                "WHERE id = ? AND remote_order_id = ? "
                "AND remote_order_id LIKE 'paper-%' "
                "AND status = 'unknown_remote'",
                (now, entry["order_id"], entry["remote_order_id"]),
            )
            if cur.rowcount != 1:
                conn.execute("ROLLBACK")
                raise ApplyError(
                    f"order {entry['order_id']} did not match repair "
                    "preconditions; rolled back"
                )
            repaired += 1
            for diag_id in entry["diagnostic_ids"]:
                # scope_id is bound to the reviewed order_id: a drifted
                # plan can never resolve a diagnostic attached to a
                # different order.
                cur = conn.execute(
                    "UPDATE diagnostics SET status = 'resolved', "
                    "resolved_at = ? WHERE id = ? AND code = ? "
                    "AND scope_type = 'order' AND scope_id = ? "
                    "AND status = 'open'",
                    (now, diag_id, REMOTE_DETAIL_CODE, str(entry["order_id"])),
                )
                if cur.rowcount != 1:
                    conn.execute("ROLLBACK")
                    raise ApplyError(
                        f"diagnostic {diag_id} did not match resolve "
                        "preconditions; rolled back"
                    )
                resolved += 1

        # Convergence check (inside the transaction, before COMMIT):
        # explicitly assert ZERO open paper-scoped
        # remote_order_detail_unavailable diagnostics remain across ALL
        # paper candidates — independent of proposed_action
        # classification.
        remaining_open = conn.execute(
            """
            SELECT COUNT(*) FROM diagnostics d
            JOIN orders o ON o.id = d.scope_id AND d.scope_type = 'order'
            WHERE d.code = ? AND d.status = 'open'
              AND o.remote_order_id LIKE 'paper-%'
            """,
            (REMOTE_DETAIL_CODE,),
        ).fetchone()[0]
        if remaining_open:
            conn.execute("ROLLBACK")
            raise ApplyError(
                "convergence check failed: "
                f"{remaining_open} open paper-scoped "
                "remote_order_detail_unavailable diagnostics remain"
            )
        conn.execute("COMMIT")
    except (Refused, ApplyError):
        try:
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            pass
        raise
    finally:
        conn.close()

    return {
        "apply_report_version": APPLY_REPORT_VERSION,
        "tool": PLAN_TOOL,
        "db": Path(db_path).name,
        "applied_at": now,
        "orders_repaired": repaired,
        "diagnostics_resolved": resolved,
        "halted_diagnostics_touched": 0,
        "note": "auto_execution_halted is never auto-resolved by this tool; "
        "it always remains requires-human-review (review 5014159829)",
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only detector for the issue #92 paper false-positive "
            "cohort, with a guarded --apply repair path. Default mode never "
            "mutates the database."
        )
    )
    parser.add_argument(
        "--db",
        default=str(Path(__file__).resolve().parent.parent / "data" / "trader.db"),
    )
    parser.add_argument("--json", help="Write machine-readable JSON report")
    parser.add_argument("--plan", help="Write the repair-plan artifact (read-only)")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--allow-production-apply", action="store_true")
    parser.add_argument("--backup", help="Verified backup path (required with --apply)")
    parser.add_argument(
        "--expected-plan",
        help="Previously reviewed plan artifact; REQUIRED with --apply",
    )
    args = parser.parse_args(argv)

    if args.apply:
        if not args.expected_plan:
            print("refused: --apply requires --expected-plan", file=sys.stderr)
            return EXIT_REFUSED
        try:
            apply_report = run_apply(
                args.db,
                args.plan or "",
                args.backup,
                args.expected_plan,
                allow_production=args.allow_production_apply,
            )
        except Refused as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return EXIT_REFUSED
        except ApplyError as exc:
            print(f"apply failed: {exc}", file=sys.stderr)
            return EXIT_FAILED
        print(json.dumps(apply_report, indent=2))
        return EXIT_OK

    conn = connect_read_only(args.db)
    try:
        report = detect(conn, args.db)
    finally:
        conn.close()

    if args.plan:
        Path(args.plan).write_text(
            json.dumps(build_plan_artifact(report, args.db), indent=2),
            encoding="utf-8",
        )
    if args.json:
        Path(args.json).write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )

    s = report["summary"]
    print(f"Read-only #92 paper cohort detection on: {args.db}")
    print(
        f"candidates: {s['candidates_total']} | "
        f"{ACTION_REPAIR_SAFE}: {s[ACTION_REPAIR_SAFE]} | "
        f"{ACTION_PRESERVE}: {s[ACTION_PRESERVE]} | "
        f"{ACTION_REVIEW}: {s[ACTION_REVIEW]}"
    )
    print(f"auto_execution_halted diagnostics: {s['halted_diagnostics']}")
    if args.plan:
        print(f"Repair plan artifact written to: {args.plan}")
    if args.json:
        print(f"JSON report written to: {args.json}")
    print("(read-only run — nothing was modified)")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
