#!/usr/bin/env python3
"""Read-only detector for the issue #28 duplicate cohort (issue #45 Phase 1).

Per the ChatGPT triage on issue #45 (comment 5291807507):

* The historical #28 duplication is real, but the schema legitimately allows
  multiple strategy rows per market (T24 vs T2 phases, research/snapshot
  lineage, strategy definition versions, live/shadow pairs, execution
  attribution).  A blanket "one row per market" cleanup is therefore unsafe.
* Phase 1 must deliver a read-only, idempotent detector that identifies the
  *known #28 duplicate cohort* using semantic lineage fingerprints, and print
  a machine-readable report proposing per-row actions:
  ``preserve`` / ``delete-safe`` / ``requires-human-review``.

#28 root cause recap
--------------------
Every daily-finalize cron scan regenerated research content with a fresh
fingerprint and copied strategy rows for ALL candidate markets.  The T24
finalize path never called ``supersede_strategies`` (commit 888764c fixed the
*generation* side only), so the same market accumulated multiple T24 strategy
rows.  ``SettlementService.settle`` / ``scripts/paper_settle.py`` then wrote
one ``strategy_results`` row per duplicate strategy row (the settlement side
was never deduplicated), inflating win-rate statistics.

Detector rules (semantic lineage, NOT ``MIN(created_at)`` blanket dedup)
------------------------------------------------------------------------
A cohort is ``(market_id, decision_phase)``.  A cohort is only classified as
the ``issue28-pattern`` when ALL of the following hold:

1. phase == ``T24`` (the #28 bug affected the T24 finalize path only);
2. every sibling shares the same ``strategy_definition_id`` AND
   ``definition_lifecycle`` (same strategy definition identity);
3. every sibling shares the same ``mode``;
4. every sibling shares the same ``covered_outcomes`` semantic decision.

Anything else (T2 multi-row cohorts, mixed definitions/modes/lifecycles/
decisions) is NOT proven to be a #28 duplicate and is routed to
``requires-human-review`` rather than proposed for deletion.

Survivor selection follows the #28 forward-fix semantics (supersede keeps the
newest active candidate): prefer the newest non-``superseded`` sibling; if all
are superseded, the newest snapshot is the final semantic decision of that
lineage.

Safety rails (mirror the triage Phase-2 rules):

* a strategy with any order / order-fill / execution-approval reference is
  always ``preserve``;
* a research run referenced by any retained strategy is always ``preserve``;
* a duplicate's ``strategy_results`` row is only ``delete-safe`` when the
  survivor (or another retained row) preserves the cohort's settled
  observation — otherwise ``requires-human-review``;
* the whole tool is strictly read-only (``mode=ro`` + ``query_only=ON``);
  there is no apply/delete path in Phase 1.

The 888764c fix timestamp is reported as informational window metadata only —
NOT a hard gate — because the settlement-side duplication and T24 fingerprint
churn continued after the forward fix (see the 2026-08-14 measurement in
issue #45: 40 strategy_results rows for 15 real matches).

Usage:
    python scripts/detect_issue28_duplicates.py
        [--db PATH] [--json PATH] [--markdown PATH]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

REPORT_VERSION = 1
ISSUE28_FIX_COMMIT = "888764cd4ed34e2594ab2bef9d58aeb983b308fd"
# Author date of 888764c: 2026-08-09 22:34:22 +0800 == 14:34:22 UTC.
ISSUE28_FIX_UTC = "2026-08-09T14:34:22Z"

ACTION_PRESERVE = "preserve"
ACTION_DELETE_SAFE = "delete-safe"
ACTION_REVIEW = "requires-human-review"

# Tables that hold durable execution/audit references to strategies.
STRATEGY_REF_QUERIES = {
    "orders": "SELECT COUNT(*) FROM orders WHERE strategy_id = ?",
    "order_fills": (
        "SELECT COUNT(*) FROM order_fills of JOIN orders o ON o.id = of.order_id "
        "WHERE o.strategy_id = ?"
    ),
    "execution_approvals": (
        "SELECT COUNT(*) FROM execution_approvals WHERE strategy_id = ?"
    ),
}


def connect_read_only(db_path: str | Path) -> sqlite3.Connection:
    """Open the DB strictly read-only (URI mode=ro + query_only pragma)."""
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"database not found: {path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    # Belt and braces: even a future bug cannot turn this connection into a
    # writer.
    conn.execute("PRAGMA query_only = ON")
    return conn


def _load_strategies(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT
            s.id AS strategy_id,
            s.market_id,
            s.decision_phase,
            s.status,
            s.mode,
            s.created_at,
            s.research_id,
            s.market_snapshot_id,
            s.strategy_definition_id,
            s.definition_lifecycle,
            sd.strategy_key,
            sd.version AS definition_version,
            s.payload_json,
            (SELECT COUNT(*) FROM strategy_results sr
              WHERE sr.strategy_id = s.id) AS result_count,
            (SELECT MIN(sr.resolved_at) FROM strategy_results sr
              WHERE sr.strategy_id = s.id) AS resolved_at
        FROM strategies s
        LEFT JOIN strategy_definitions sd ON sd.id = s.strategy_definition_id
        ORDER BY s.market_id, s.decision_phase, s.created_at, s.id
        """
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            payload = json.loads(d["payload_json"]) if d["payload_json"] else {}
        except json.JSONDecodeError:
            payload = {}
        d["covered_outcomes"] = tuple(payload.get("covered_outcomes") or ())
        d.pop("payload_json")
        refs = {}
        for name, sql in STRATEGY_REF_QUERIES.items():
            refs[name] = conn.execute(sql, (d["strategy_id"],)).fetchone()[0]
        d["durable_refs"] = refs
        d["has_durable_reference"] = any(refs.values())
        out.append(d)
    return out


def _pick_survivor(rows: list[dict]) -> tuple[dict, str]:
    """Semantic survivor per #28 forward-fix (supersede) semantics."""
    active = [r for r in rows if r["status"] != "superseded"]
    pool = active if active else rows
    latest = max(pool, key=lambda r: (r["created_at"] or "", r["strategy_id"]))
    if active and len(active) < len(rows):
        reason = (
            f"active lineage head (status={latest['status']}, newest "
            "non-superseded row kept by the 888764c supersede semantics)"
        )
    elif active:
        reason = (
            f"newest active row in a pre-fix #28 accumulation cohort "
            f"({len(active)} active siblings, supersede never ran); matches "
            "the 888764c one-active-candidate-per-market invariant"
        )
    else:
        reason = (
            "latest lineage snapshot (all siblings superseded; the newest row "
            "is the final semantic decision of this lineage)"
        )
    return latest, reason


def _cohort_uniformity(rows: list[dict]) -> dict[str, bool]:
    def uniform(key: str) -> bool:
        return len({r[key] for r in rows}) == 1

    return {
        "strategy_definition_id": uniform("strategy_definition_id"),
        "definition_lifecycle": uniform("definition_lifecycle"),
        "mode": uniform("mode"),
        "covered_outcomes": uniform("covered_outcomes"),
    }


def detect(conn: sqlite3.Connection, db_path: str = "<memory>") -> dict:
    """Run the full detection. Pure SELECT; never mutates the database."""
    strategies = _load_strategies(conn)

    cohorts: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for s in strategies:
        cohorts[(s["market_id"], s["decision_phase"] or "?")].append(s)

    strategy_action: dict[str, tuple[str, str]] = {}
    cohort_reports = []
    cohort_class_counts = defaultdict(int)

    for (market_id, phase) in sorted(cohorts):
        rows = cohorts[(market_id, phase)]
        survivor, survivor_reason = _pick_survivor(rows)
        uniformity = _cohort_uniformity(rows)

        if len(rows) == 1:
            # A single row per (market, phase) can never be a duplicate.
            for r in rows:
                strategy_action[r["strategy_id"]] = (
                    ACTION_PRESERVE,
                    "singleton (market, phase) cohort — never a duplicate",
                )
            continue

        uniform = all(uniformity.values())
        if phase == "T24" and uniform:
            cohort_class = "issue28-pattern"
            survivor_has_result = survivor["result_count"] > 0
            exec_ref_rows = [
                r for r in rows if r["has_durable_reference"]
            ]
            for r in rows:
                if r["strategy_id"] == survivor["strategy_id"]:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_PRESERVE,
                        f"cohort survivor: {survivor_reason}",
                    )
                elif r["has_durable_reference"]:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_PRESERVE,
                        "execution/audit-referenced (orders/fills/approvals) — "
                        "never deletable regardless of duplication",
                    )
                elif r["result_count"] > 0 and not survivor_has_result:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_REVIEW,
                        "carries the cohort's only settled observation but is "
                        "not the proposed survivor — survivor selection or "
                        "result retention needs a human decision",
                    )
                else:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_DELETE_SAFE,
                        "proven #28 duplicate (uniform T24 lineage fingerprint, "
                        "no durable execution references); survivor "
                        + (
                            "preserves the settled observation"
                            if survivor_has_result and r["result_count"] > 0
                            else "retains the lineage"
                        ),
                    )
            cohort_note = (
                f"{len(exec_ref_rows)} execution-referenced sibling(s) preserved"
                if exec_ref_rows
                else ""
            )
        elif phase != "T24":
            cohort_class = "review-non-t24-phase"
            note = (
                "multi-row non-T24 cohort — the #28 bug affected the T24 "
                "finalize path only, so these rows are not proven duplicates"
            )
        else:
            cohort_class = "review-mixed-identity"
            note = (
                "siblings differ in "
                + ", ".join(
                    k for k, ok in sorted(uniformity.items()) if not ok
                )
                + " — distinct strategy identities/decisions are legitimate "
                "per the #45 triage; not proven #28 duplicates"
            )

        if cohort_class != "issue28-pattern":
            for r in rows:
                if r["strategy_id"] == survivor["strategy_id"]:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_PRESERVE,
                        f"cohort survivor: {survivor_reason}",
                    )
                else:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_REVIEW,
                        note,
                    )
            cohort_note = note

        cohort_class_counts[cohort_class] += 1
        pre_fix = sum(1 for r in rows if (r["created_at"] or "") < ISSUE28_FIX_UTC)
        cohort_reports.append(
            {
                "market_id": market_id,
                "phase": phase,
                "cohort_class": cohort_class,
                "cohort_size": len(rows),
                "uniformity": uniformity,
                "survivor": {
                    "strategy_id": survivor["strategy_id"],
                    "reason": survivor_reason,
                },
                "note": cohort_note,
                "created_window": {
                    "min": min((r["created_at"] or "") for r in rows),
                    "max": max((r["created_at"] or "") for r in rows),
                    "pre_fix_rows": pre_fix,
                    "post_fix_rows": len(rows) - pre_fix,
                },
                "rows": [
                    _row_report(r, strategy_action[r["strategy_id"]])
                    for r in rows
                ],
            }
        )

    # ---- strategy_results proposals ----
    results_report = []
    for r in conn.execute(
        """
        SELECT sr.strategy_id, sr.market_id, sr.resolved_at, sr.execution_status,
               sr.decision_hit, s.decision_phase
        FROM strategy_results sr
        JOIN strategies s ON s.id = sr.strategy_id
        ORDER BY sr.market_id, s.decision_phase, sr.resolved_at, sr.strategy_id
        """
    ):
        action, why = strategy_action.get(
            r["strategy_id"], (ACTION_PRESERVE, "strategy retained")
        )
        if action == ACTION_DELETE_SAFE:
            why = (
                "duplicate of the survivor's settled observation for the same "
                "(market, T24) cohort"
            )
        elif action == ACTION_REVIEW:
            why = "result row rides on a strategy that requires human review"
        else:
            why = "strategy retained; result stays"
        results_report.append(
            {
                "strategy_id": r["strategy_id"],
                "market_id": r["market_id"],
                "decision_phase": r["decision_phase"],
                "resolved_at": r["resolved_at"],
                "execution_status": r["execution_status"],
                "decision_hit": r["decision_hit"],
                "proposed_action": action,
                "reason": why,
            }
        )

    # ---- research_runs proposals ----
    # A run is only deletable when *every* strategy referencing it is itself
    # proposed delete-safe (triage Phase-2 rule 5: never delete a research run
    # still referenced by a retained strategy).
    runs_report = []
    for r in conn.execute(
        """
        SELECT rr.id, rr.market_id, rr.phase, rr.created_at,
               (SELECT COUNT(*) FROM strategies s
                 WHERE s.research_id = rr.id) AS strategy_count
        FROM research_runs rr
        ORDER BY rr.market_id, rr.phase, rr.created_at, rr.id
        """
    ):
        referencing = [s for s in strategies if s["research_id"] == r["id"]]
        actions = {strategy_action[s["strategy_id"]][0] for s in referencing}
        if not referencing:
            action = ACTION_REVIEW
            why = (
                "unreferenced research run — not the #28 artifact pattern "
                "(#28 churn runs always keep their strategy); needs human review"
            )
        elif ACTION_PRESERVE in actions:
            action = ACTION_PRESERVE
            why = "referenced by at least one retained strategy"
        elif ACTION_REVIEW in actions:
            action = ACTION_REVIEW
            why = "referenced only by strategies that require human review"
        else:
            action = ACTION_DELETE_SAFE
            why = (
                "referenced only by proven #28 duplicate strategies "
                "(fingerprint-churn research regeneration of the same "
                "market+phase)"
            )
        runs_report.append(
            {
                "research_id": r["id"],
                "market_id": r["market_id"],
                "phase": r["phase"],
                "created_at": r["created_at"],
                "referenced_by_strategies": [s["strategy_id"] for s in referencing],
                "proposed_action": action,
                "reason": why,
            }
        )

    def count(rows_report: list[dict]) -> dict[str, int]:
        c = defaultdict(int)
        for row in rows_report:
            c[row["proposed_action"]] += 1
        return {
            "total": len(rows_report),
            ACTION_PRESERVE: c[ACTION_PRESERVE],
            ACTION_DELETE_SAFE: c[ACTION_DELETE_SAFE],
            ACTION_REVIEW: c[ACTION_REVIEW],
        }

    multi_cohorts = [c for c in cohort_reports if c["cohort_size"] > 1]
    return {
        "tool": "detect_issue28_duplicates",
        "report_version": REPORT_VERSION,
        "issue": "#45 (refs #28)",
        "read_only": True,
        "db_path": str(db_path),
        "generated_at": datetime.now(UTC).isoformat(),
        "issue28_fix": {
            "commit": ISSUE28_FIX_COMMIT,
            "committed_at_utc": ISSUE28_FIX_UTC,
            "note": (
                "fix timestamp is informational window metadata only; the "
                "settlement-side duplication and T24 fingerprint churn "
                "continued after the forward fix, so it is NOT used as a gate"
            ),
        },
        "summary": {
            "strategies": count(
                [
                    {"proposed_action": a[0]}
                    for a in strategy_action.values()
                ]
            ),
            "strategy_results": count(results_report),
            "research_runs": count(runs_report),
            "cohorts": {
                "total": len(cohorts),
                "multi_row": len(multi_cohorts),
                **dict(cohort_class_counts),
            },
        },
        "cohorts": multi_cohorts,
        "strategy_results": results_report,
        "research_runs": runs_report,
    }


def _row_report(r: dict, action_and_why: tuple[str, str]) -> dict:
    action, why = action_and_why
    return {
        "strategy_id": r["strategy_id"],
        "market_id": r["market_id"],
        "decision_phase": r["decision_phase"],
        "status": r["status"],
        "strategy_definition": {
            "id": r["strategy_definition_id"],
            "key": r["strategy_key"],
            "version": r["definition_version"],
            "lifecycle": r["definition_lifecycle"],
        },
        "mode": r["mode"],
        "covered_outcomes": list(r["covered_outcomes"]),
        "research_id": r["research_id"],
        "market_snapshot_id": r["market_snapshot_id"],
        "created_at": r["created_at"],
        "resolved_at": r["resolved_at"],
        "has_strategy_result": r["result_count"] > 0,
        "durable_references": r["durable_refs"],
        "proposed_action": action,
        "reason": why,
    }


def render_markdown(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# Issue #28 duplicate cohort — read-only dry-run report",
        "",
        f"- DB: `{report['db_path']}`",
        f"- Generated (UTC): {report['generated_at']}",
        f"- Reference fix commit: `{report['issue28_fix']['commit']}` "
        f"({report['issue28_fix']['committed_at_utc']}, informational only)",
        "",
        "## Proposed actions by table",
        "",
        "| table | total | preserve | delete-safe | requires-human-review |",
        "|---|---|---|---|---|",
    ]
    for table in ("strategies", "strategy_results", "research_runs"):
        c = s[table]
        lines.append(
            f"| `{table}` | {c['total']} | {c[ACTION_PRESERVE]} | "
            f"{c[ACTION_DELETE_SAFE]} | {c[ACTION_REVIEW]} |"
        )
    lines += [
        "",
        "## Cohorts",
        "",
        f"- total (market, phase) cohorts: {s['cohorts']['total']}",
        f"- multi-row cohorts: {s['cohorts']['multi_row']}",
        f"- `issue28-pattern`: {s['cohorts'].get('issue28-pattern', 0)}",
        f"- `review-mixed-identity`: {s['cohorts'].get('review-mixed-identity', 0)}",
        f"- `review-non-t24-phase`: {s['cohorts'].get('review-non-t24-phase', 0)}",
        "",
        "## Duplicate cohorts detail",
        "",
        "| market | phase | class | rows | survivor | delete-safe | review"
        " | window (pre/post fix) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in report["cohorts"]:
        n_del = sum(1 for r in c["rows"] if r["proposed_action"] == ACTION_DELETE_SAFE)
        n_rev = sum(1 for r in c["rows"] if r["proposed_action"] == ACTION_REVIEW)
        w = c["created_window"]
        lines.append(
            f"| {c['market_id']} | {c['phase']} | `{c['cohort_class']}` | "
            f"{c['cohort_size']} | `{c['survivor']['strategy_id']}` | "
            f"{n_del} | {n_rev} | {w['pre_fix_rows']}/{w['post_fix_rows']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only detector for the issue #28 duplicate cohort (#45 "
            "Phase 1). Never mutates the database."
        )
    )
    parser.add_argument(
        "--db",
        default=str(Path(__file__).resolve().parent.parent / "data" / "trader.db"),
        help="Path to the trader SQLite database (opened read-only)",
    )
    parser.add_argument(
        "--json",
        help="Write the full machine-readable JSON report to this path",
    )
    parser.add_argument(
        "--markdown",
        help="Write a markdown summary to this path",
    )
    args = parser.parse_args(argv)

    conn = connect_read_only(args.db)
    try:
        report = detect(conn, db_path=args.db)
    finally:
        conn.close()

    if args.json:
        Path(args.json).write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if args.markdown:
        Path(args.markdown).write_text(render_markdown(report), encoding="utf-8")

    s = report["summary"]
    print(f"Read-only #28 duplicate detection on: {args.db}")
    print("Proposed rows (preserve / delete-safe / requires-human-review):")
    for table in ("strategies", "strategy_results", "research_runs"):
        c = s[table]
        print(
            f"  {table:17s} {c['total']:5d} | {c[ACTION_PRESERVE]:5d} | "
            f"{c[ACTION_DELETE_SAFE]:5d} | {c[ACTION_REVIEW]:5d}"
        )
    print(
        f"cohorts: {s['cohorts']['total']} total, {s['cohorts']['multi_row']} "
        "multi-row"
    )
    if args.json:
        print(f"JSON report written to: {args.json}")
    if args.markdown:
        print(f"Markdown report written to: {args.markdown}")
    print("(read-only dry run — nothing was modified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
