#!/usr/bin/env python3
"""Read-only detector + guarded cleanup for the issue #28 duplicate cohort
(issues #45 Phase 1 / Phase 2 / Phase 3).

Per the ChatGPT triage on issue #45 (comment 5291807507) and the R1 review
(review 4972240996 on head fe691be):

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
T24 input fingerprint and copied strategy rows for ALL candidate markets.
The T24 finalize path never called ``supersede_strategies`` (commit 888764c
fixed the *generation* side only), so the same market accumulated multiple
T24 strategy rows.  ``SettlementService.settle`` / ``scripts/paper_settle.py``
then wrote one ``strategy_results`` row per duplicate strategy row (the
settlement side was never deduplicated), inflating win-rate statistics.

Canonical #28 attempt-lineage identity (R1 review P0-1)
-------------------------------------------------------
Production T24 finalize encodes the retry lineage in the row IDs themselves:

* research id:  ``daily-<run_id>-<candidate_key>[-t24-<fingerprint12>]``
* strategy id:  ``daily-<run_id>-<candidate_key>[-t24-<fingerprint12>]
                 -<version>-<mode>``

The *decision opportunity* is therefore ``(daily run_id, candidate_key,
phase)``; sibling rows inside one lineage that differ only in their
``-t24-<fingerprint>`` infix are fingerprint-churn regenerations of the same
opportunity — the #28 artifact.  Market + phase + a uniform decision shape is
NOT sufficient: rows from different daily runs / base scans are legitimate
historical observations unless proven otherwise.

A multi-row T24 cohort is only classified ``issue28-pattern`` when ALL of
the following hold:

1. every sibling's strategy id AND research id parse to the canonical
   ``daily-*`` lineage shape and agree on ``(run_id, candidate_key,
   attempt kind, attempt fingerprint)``, AND the id-encoded phase matches
   ``strategies.decision_phase`` / ``research_runs.phase`` (R2 review
   4977776003, which also binds the id mode/version to the DB columns);
2. every sibling belongs to the *same single* lineage — cross-run /
   base-scan siblings fail closed to ``requires-human-review``;
3. every sibling shares the same ``strategy_definition_id`` and
   ``definition_lifecycle`` (same strategy definition identity);
4. every sibling shares the same ``mode``;
5. every sibling shares the same material decision fingerprint
   (``covered_outcomes``, ``side``, ``limit_price``, ``instrument_token_id``,
   ``max_loss_fraction``, ``risk_budget_multiplier``, ``excluded_outcome``) —
   same ``covered_outcomes`` alone does not prove an identical decision
   observation.

Anything else (unparseable lineage, cross-run siblings, T2 multi-row
cohorts, mixed definitions/modes/lifecycles/material decisions) is NOT
proven to be a #28 duplicate and is routed to ``requires-human-review``
rather than proposed for deletion.

Survivor selection follows the #28 forward-fix semantics (supersede keeps
the newest active candidate): prefer the newest non-``superseded`` sibling;
if all are superseded, the newest snapshot is the final semantic decision of
that lineage.

Safety rails (triage Phase-2 rules + R1 review P1-2)
----------------------------------------------------
* a strategy with any order / order-fill / execution-approval reference is
  always ``preserve``;
* a strategy or research run referenced by any **durable evidence source**
  is always ``preserve``.  Checked sources:
  - DB audit payloads: ``audit_events.payload_json``,
    ``workflow_stage_attempts.output_json``, ``diagnostics.evidence_json``,
    ``diagnostic_events.evidence_json``;
  - file-backed Eval / ResearchBench / paired-evaluator / evolution
    artifacts (mirroring ``trader/evolution_evidence.py`` and the eval
    stack): ``data/eval-traces``, ``data/evals``, ``data/eval-reports``,
    ``data/evolution``, ``data/research-bench``,
    ``evals/candidates/generated``, ``memory/patterns/lessons-learned.md``;
* reference safety **fails closed**: if any configured evidence source
  cannot be scanned (unreadable file, opaque archive), reference freedom is
  unproven and would-be ``delete-safe`` rows are demoted to
  ``requires-human-review``;
* a research run referenced by any retained strategy is always ``preserve``;
* a duplicate's ``strategy_results`` row is only ``delete-safe`` when the
  survivor (or another retained row) preserves the cohort's settled
  observation — otherwise ``requires-human-review``;
* the default mode is strictly read-only (``mode=ro`` + ``query_only=ON``);
  Phase 1 shipped no apply/delete path at all, and Phase 2 keeps that
  default byte-for-byte identical (see the guarded-apply section below).

Phase 2: guarded ``--apply`` cleanup (issue #45 operator instructions)
---------------------------------------------------------------------
The detector stays the SINGLE deletion authority.  ``--apply`` deletes
exactly the rows the in-transaction ``detect()`` classifies
``delete-safe`` — nothing more — and is wrapped in hard guards:

* **Default dry-run.**  Without ``--apply`` the tool never opens the DB
  read-write.  ``--plan PATH`` writes a sanitized JSON apply-plan artifact
  (still read-only).
* **Verified backup required.**  ``--apply --backup PATH`` refuses (exit 2)
  unless the backup exists, is a non-empty SQLite file, passes
  ``PRAGMA quick_check``, matches its sha256 sidecar / explicit
  ``--backup-sha256`` value (explicit wins), and has the same user-table
  set and logical content as the target DB.  The backup↔target
  logical-content binding is additionally re-verified under
  ``BEGIN IMMEDIATE`` before any write (R2 review 4978996319), closing the
  preflight→transaction TOCTOU window.
* **Operator-reviewed exact plan required.**  ``--apply`` requires
  ``--expected-plan PATH`` — a ``--plan`` artifact reviewed by the operator
  — and refuses (exit 2) without one, for programmatic callers too.  The
  artifact must carry the Phase-2 plan shape (``tool``, ``mode=plan``,
  matching ``report_version``, non-empty ``repo_root``), its recorded repo
  root must match the explicit ``--repo-root`` passed at apply time, and
  the in-transaction computed plan must equal it exactly.
* **Production DB hard guard.**  ``--apply`` refuses (exit 2) when the
  target resolves to a production-shaped path — ``trader.db`` inside a
  ``data/`` directory whose parent looks like a repo checkout (has
  ``.git`` or both ``scripts/detect_issue28_duplicates.py`` and
  ``trader/``).  This covers the main checkout and every git worktree;
  the only override is the explicit Phase-3 operator flag below.
* **In-transaction plan.**  The deletion plan is computed by ``detect()``
  on the SAME read-write connection, inside the SAME ``BEGIN IMMEDIATE``
  transaction that performs the deletes, so the plan always describes the
  exact state being modified.  Deletes run in dependency order
  (``strategy_results`` → ``strategies`` → ``research_runs``) with
  parameterized chunked IN-lists; rowcounts must equal the plan sizes.
* **FK enforcement.**  ``PRAGMA foreign_keys = ON`` is asserted to read
  back 1; ``PRAGMA foreign_key_check`` must return no rows before COMMIT
  (else ROLLBACK + exit 3).
* **VACUUM is opt-in and strictly AFTER the correctness transaction.**
* **Convergence.**  After COMMIT, ``detect()`` is re-run; any remaining
  ``delete-safe`` proposal is an exit-3 failure.
* **Idempotent.**  A second ``--apply`` with a still-valid backup is an
  exit-0 no-op reporting convergence.

Exit codes: 0 success (incl. empty-plan no-op); 2 guarded refusal
(missing/invalid backup, production DB without the Phase-3 operator
flag); 3 apply/runtime failure (sanity violation, dirty FK check,
convergence failure, rowcount mismatch).

Determinism: two runs over an unchanged database produce identical
*proposal content*; only the ``generated_at`` timestamp differs.

The 888764c fix timestamp is reported as informational window metadata only
— NOT a hard gate — because the settlement-side duplication and T24
fingerprint churn continued after the forward fix (see the 2026-08-14
measurement in issue #45: 40 strategy_results rows for 15 real matches).

Phase 3: operator-authorized production apply (``--allow-production-apply``)
-----------------------------------------------------------------------
``--allow-production-apply`` is the explicit operator authorization to run
``--apply`` against a production-shaped ``data/trader.db``.  It lifts ONLY
the ``is_production_db()`` guard — nothing else.  Every Phase-2
precondition remains mandatory and unchanged: the explicit ``--repo-root``
whose path matches the reviewed plan's recorded provenance, the
operator-reviewed ``--expected-plan`` with an exact id match, the verified
backup (sha256 + logical-content equality) re-bound to the target inside
``BEGIN IMMEDIATE`` before any write, ``PRAGMA foreign_keys = ON``,
in-transaction convergence=0 and a clean ``PRAGMA foreign_key_check``
before COMMIT.

The flag alone refuses: without the other preconditions apply still fails
closed exactly as before.  There is deliberately no way to bypass the other
guards — e.g. copying a cleaned DB over production still requires
re-running the detector in-transaction against that file, so the plan
equality and backup binding checks cannot be short-circuited.

Usage:
    # read-only dry run (default)
    python scripts/detect_issue28_duplicates.py
        [--db PATH] [--repo-root PATH] [--json PATH] [--markdown PATH]
        [--plan PATH]

    # guarded apply (refuses on production DB without the explicit operator
    # flag / unverified backup / missing or mismatched reviewed plan);
    # --expected-plan and an explicit --repo-root matching the plan's
    # recorded repo root are REQUIRED
    python scripts/detect_issue28_duplicates.py --apply
        --db PATH --backup PATH [--backup-sha256 VALUE] [--vacuum]
        --expected-plan PATH --repo-root PATH
        [--allow-production-apply]
        [--apply-report PATH] [--json PATH] [--markdown PATH]

Written reports are sanitized (credential-shaped strings redacted, database
and backup paths reduced to their file names) so they can be attached to
the PR/issue.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

REPORT_VERSION = 3
# v2: the apply-report / plan-artifact schema gains the production
# authorization fields (guards.production_db is now the actual value and
# guards.production_apply_authorized is new).  Bumping it forces existing
# plans to be regenerated and re-reviewed with the Phase-3 tool, mirroring
# the existing report-version discipline.
APPLY_REPORT_VERSION = 2
# Self-describing plan-artifact provenance (R2 review 4978996319): a plan
# loaded by --expected-plan must prove it was produced by this tool, in plan
# mode, at the current apply-report version.
PLAN_TOOL = "detect_issue28_duplicates"
PLAN_MODE = "plan"
ISSUE28_FIX_COMMIT = "888764cd4ed34e2594ab2bef9d58aeb983b308fd"
# Author date of 888764c: 2026-08-09 22:34:22 +0800 == 14:34:22 UTC.
ISSUE28_FIX_UTC = "2026-08-09T14:34:22Z"

ACTION_PRESERVE = "preserve"
ACTION_DELETE_SAFE = "delete-safe"
ACTION_REVIEW = "requires-human-review"

# ---------------------------------------------------------------------------
# Canonical #28 attempt-lineage parsing (R1 review P0-1)
# ---------------------------------------------------------------------------

_RUN_ID = r"\d{8}T\d{6}Z"
_CANDIDATE = r"m\d+"
_FP = r"[0-9a-f]{12}"
_VERSION = r"[0-9][0-9A-Za-z_]*"
_MODE = r"conservative|balanced|aggressive"

# Strategy ids produced by trader/daily.py ``_finalize_candidate``:
#   daily-<run_id>-<candidate>[-t24-<fp12>|-t2[-<fp12>]]-<version>-<mode>
# ``attempt`` captures the whole infix so a bare ``-t2`` stays
# distinguishable from a base attempt (R2 review 4977776003).
STRATEGY_LINEAGE_RE = re.compile(
    rf"^daily-(?P<run_id>{_RUN_ID})-(?P<candidate>{_CANDIDATE})"
    rf"(?P<attempt>-t24-(?P<t24_fp>{_FP})|-t2(?:-(?P<t2_fp>{_FP}))?)?"
    rf"-(?P<version>{_VERSION})-(?P<mode>{_MODE})$"
)
# Research ids produced by trader/daily.py:
#   daily-<run_id>-<candidate>[-t24-<fp12>|-t2[-<fp12>]]
RESEARCH_LINEAGE_RE = re.compile(
    rf"^daily-(?P<run_id>{_RUN_ID})-(?P<candidate>{_CANDIDATE})"
    rf"(?P<attempt>-t24-(?P<t24_fp>{_FP})|-t2(?:-(?P<t2_fp>{_FP}))?)?$"
)

# Material decision parameters (from strategies.payload_json) that must be
# identical for sibling rows to count as regenerations of the SAME decision
# observation.  ``rationale`` is deliberately excluded: research prose is
# expected to churn between regenerations.
MATERIAL_DECISION_KEYS = (
    "covered_outcomes",
    "side",
    "limit_price",
    "instrument_token_id",
    "max_loss_fraction",
    "risk_budget_multiplier",
    "excluded_outcome",
)


def _attempt_kind(attempt: str | None) -> str:
    """Map the captured attempt infix to its kind: ``base`` (no infix),
    ``t24`` (changed-input T24 retry) or ``t2`` (T2 finalize attempt)."""
    if not attempt:
        return "base"
    return "t24" if attempt.startswith("-t24") else "t2"


def parse_strategy_lineage(strategy_id: str) -> dict | None:
    m = STRATEGY_LINEAGE_RE.match(strategy_id or "")
    if not m:
        return None
    return {
        "run_id": m.group("run_id"),
        "candidate_key": m.group("candidate"),
        "attempt_kind": _attempt_kind(m.group("attempt")),
        "attempt_fingerprint": m.group("t24_fp") or m.group("t2_fp"),
        "version": m.group("version"),
        "mode": m.group("mode"),
    }


def parse_research_lineage(research_id: str) -> dict | None:
    m = RESEARCH_LINEAGE_RE.match(research_id or "")
    if not m:
        return None
    return {
        "run_id": m.group("run_id"),
        "candidate_key": m.group("candidate"),
        "attempt_kind": _attempt_kind(m.group("attempt")),
        "attempt_fingerprint": m.group("t24_fp") or m.group("t2_fp"),
    }


# ---------------------------------------------------------------------------
# Durable reference sources (triage rule 4/6 + R1 review P1-2)
# ---------------------------------------------------------------------------

# Tables with a hard FK on strategies(id).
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

# DB payload columns that durably audit-reference concrete daily-* row ids
# (settlement / workflow / diagnostics audit trails).  LIKE-prefiltered to
# keep the scan cheap; every match is then intersected with actual DB ids.
DB_PAYLOAD_REF_SOURCES = {
    "audit_events": "SELECT payload_json FROM audit_events"
    " WHERE payload_json LIKE '%daily-%'",
    "workflow_stage_attempts": "SELECT output_json FROM workflow_stage_attempts"
    " WHERE output_json LIKE '%daily-%'",
    "diagnostics": "SELECT evidence_json FROM diagnostics"
    " WHERE evidence_json LIKE '%daily-%'",
    "diagnostic_events": "SELECT evidence_json FROM diagnostic_events"
    " WHERE evidence_json LIKE '%daily-%'",
}

# File-backed evidence roots consumed by the evolution/eval stack.  Mirrors
# the constants in trader/evolution_evidence.py plus the production-trace and
# continuous-eval directories used by scripts/run_production_trajectory.py
# and scripts/run_continuous_eval.py.  Paths are relative to the repo root.
EVIDENCE_ROOTS: tuple[tuple[str, str], ...] = (
    ("eval-traces", "data/eval-traces"),
    ("evals", "data/evals"),
    ("eval-reports", "data/eval-reports"),
    ("evolution", "data/evolution"),
    ("research-bench", "data/research-bench"),
    ("continuous-eval-candidates", "evals/candidates/generated"),
    ("lessons-learned", "memory/patterns/lessons-learned.md"),
)

# Standalone daily-* id token (research or strategy id) inside free text.
# The trailing lookahead stops the match before a longer id continues, and
# the optional strategy tail is tried first so full strategy ids harvest
# whole (regex alternation prefers the longer optional groups).
ID_TOKEN_RE = re.compile(
    rf"daily-(?:{_RUN_ID})-(?:{_CANDIDATE})"
    rf"(?:-t24-(?:{_FP})|-t2(?:-(?:{_FP}))?)?"
    rf"(?:-(?:{_VERSION})-(?:{_MODE}))?(?![\w-])"
)

# Archives/binaries whose contents cannot be proven reference-free by text
# scan — their presence marks the scan incomplete (fail closed).
OPAQUE_SUFFIXES = (
    ".gz", ".zip", ".zst", ".bz2", ".xz", ".7z", ".tar",
    ".db", ".sqlite", ".sqlite3", ".parquet", ".pkl", ".pickle",
)

# Credential-shaped patterns redacted from written reports.
SECRET_PATTERNS = (
    re.compile(r"(?:sk|pk|rk)-live-[A-Za-z0-9_-]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._=-]{8,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|secret|access[_-]?token|password|passwd)\b"
        r"['\"\s:=]+[^\s'\"]{6,}"
    ),
)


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


def _material_decision_fingerprint(payload: dict) -> str:
    return json.dumps(
        {k: payload.get(k) for k in MATERIAL_DECISION_KEYS},
        sort_keys=True,
        default=str,
    )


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
              WHERE sr.strategy_id = s.id) AS resolved_at,
            (SELECT rr.phase FROM research_runs rr WHERE rr.id = s.research_id)
              AS research_phase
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
        if not isinstance(payload, dict):
            payload = {}
        d["covered_outcomes"] = tuple(payload.get("covered_outcomes") or ())
        d["material_decision"] = _material_decision_fingerprint(payload)
        d.pop("payload_json")
        refs = {}
        for name, sql in STRATEGY_REF_QUERIES.items():
            refs[name] = conn.execute(sql, (d["strategy_id"],)).fetchone()[0]
        d["durable_refs"] = refs
        d["has_durable_reference"] = any(refs.values())
        d["lineage"] = parse_strategy_lineage(d["strategy_id"])
        d["research_lineage"] = parse_research_lineage(d["research_id"] or "")
        out.append(d)
    return out


def _harvest_ids(text: str) -> set[str]:
    return set(ID_TOKEN_RE.findall(text or ""))


def _scan_evidence_root(
    label: str, path: Path, known_ids: set[str], refs: dict[str, set[str]]
) -> dict:
    """Scan one evidence root. Returns a per-root scan report.

    Missing roots are legitimate (``status: absent``) — nothing to prove.
    Unreadable or opaque contents mark the scan incomplete (fail closed).
    """
    report: dict = {
        "label": label,
        "path": str(path),
        "status": "absent",
        "files_scanned": 0,
        "errors": [],
    }
    if not path.exists():
        return report
    files = [path] if path.is_file() else sorted(p for p in path.rglob("*"))
    report["status"] = "scanned"
    for f in files:
        if not f.is_file():
            continue
        if f.suffix.lower() in OPAQUE_SUFFIXES:
            report["status"] = "incomplete"
            report["errors"].append(
                f"opaque artifact cannot be text-scanned: {f.name}"
            )
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            report["status"] = "incomplete"
            report["errors"].append(f"unreadable ({exc.__class__.__name__}): {f.name}")
            continue
        report["files_scanned"] += 1
        for token in _harvest_ids(text) & known_ids:
            refs[token].add(label)
    return report


def _collect_evidence_references(
    conn: sqlite3.Connection,
    strategies: list[dict],
    repo_root: Path | None,
    evidence_roots: list[tuple[str, Path]] | None,
) -> tuple[dict[str, set[str]], dict]:
    """Collect durable references to strategy/research row ids.

    Returns ``(refs, scan_report)`` where ``refs`` maps a known row id to the
    set of source labels referencing it.  ``scan_report["complete"]`` is
    False when any source could not be scanned — callers must then fail
    closed instead of assuming reference freedom.
    """
    refs: dict[str, set[str]] = defaultdict(set)
    known_ids: set[str] = {s["strategy_id"] for s in strategies}
    known_ids.update(s["research_id"] for s in strategies if s["research_id"])

    root_reports = []
    for label, sql in DB_PAYLOAD_REF_SOURCES.items():
        n_rows = 0
        matched: set[str] = set()
        for (text,) in conn.execute(sql):
            if not text:
                continue
            n_rows += 1
            matched |= _harvest_ids(text)
        for token in matched & known_ids:
            refs[token].add(label)
        root_reports.append(
            {
                "label": label,
                "kind": "db-payload",
                "rows_scanned": n_rows,
                "refs_found": len(matched & known_ids),
            }
        )

    roots = evidence_roots
    if roots is None:
        base = repo_root or Path.cwd()
        roots = [(label, base / rel) for label, rel in EVIDENCE_ROOTS]
    for label, path in roots:
        root_reports.append(_scan_evidence_root(label, Path(path), known_ids, refs))

    complete = not any(
        r.get("status") == "incomplete" for r in root_reports
    )
    return dict(refs), {
        "complete": complete,
        "fail_closed": True,
        "note": (
            "delete-safe requires reference freedom to be PROVEN across all "
            "configured evidence sources; an incomplete scan demotes "
            "delete-safe proposals to requires-human-review"
        ),
        "sources": root_reports,
    }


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
        "material_decision": uniform("material_decision"),
    }


def _lineage_state(rows: list[dict]) -> dict:
    """Parse and cross-check the canonical attempt lineage of a cohort.

    R2 (review 4977776003) hardens the binding on two levels:

    * id-level: strategy and research ids must agree on the full tuple
      ``(run_id, candidate_key, attempt_kind, attempt_fingerprint)`` — a
      strategy carrying ``-t24-fpA`` over a research id carrying
      ``-t24-fpB`` is a cross-wire, not a proven lineage;
    * DB-level: the id-encoded phase/kind/mode/version must match what the
      row itself records (``strategies.decision_phase``, the referenced
      ``research_runs.phase``, ``strategies.mode`` and the definition
      version) — any divergence fails closed.
    """
    run_ids = set()
    candidates = set()
    parse_failures = []
    mismatches = []
    binding_conflicts = []
    attempts = []
    for r in rows:
        lin, rlin = r["lineage"], r["research_lineage"]
        if lin is None:
            parse_failures.append(r["strategy_id"])
            continue
        identity = (
            lin["run_id"], lin["candidate_key"],
            lin["attempt_kind"], lin["attempt_fingerprint"],
        )
        if rlin is None or (
            rlin["run_id"], rlin["candidate_key"],
            rlin["attempt_kind"], rlin["attempt_fingerprint"],
        ) != identity:
            mismatches.append(r["strategy_id"])
            continue
        expected_phase = "T2" if lin["attempt_kind"] == "t2" else "T24"
        if (
            r["decision_phase"] != expected_phase
            or (r["research_phase"] is not None
                and r["research_phase"] != expected_phase)
            or lin["mode"] != r["mode"]
            or (
                r["definition_version"] is not None
                and lin["version"] != r["definition_version"].replace(".", "_")
            )
        ):
            binding_conflicts.append(r["strategy_id"])
            continue
        run_ids.add(lin["run_id"])
        candidates.add(lin["candidate_key"])
        attempts.append(
            (r["strategy_id"], lin["attempt_kind"], lin["attempt_fingerprint"])
        )
    return {
        "parseable": (
            not parse_failures and not mismatches and not binding_conflicts
        ),
        "strategy_research_lineage_consistent": not mismatches,
        "db_identity_binding_consistent": not binding_conflicts,
        "distinct_daily_runs": sorted(run_ids),
        "candidate_keys": sorted(candidates),
        "single_lineage": len(run_ids) == 1 and len(candidates) == 1,
        "attempt_fingerprints": [
            {
                "strategy_id": sid,
                "attempt_kind": kind,
                "attempt_fingerprint": fp,
            }
            for sid, kind, fp in sorted(attempts, key=lambda x: x[0])
        ],
    }


def detect(
    conn: sqlite3.Connection,
    db_path: str | Path = "<memory>",
    repo_root: str | Path | None = None,
    evidence_roots: list[tuple[str, Path]] | None = None,
) -> dict:
    """Run the full detection. Pure SELECT + read-only file scans; never
    mutates the database."""
    strategies = _load_strategies(conn)
    refs, ref_scan = _collect_evidence_references(
        conn, strategies,
        Path(repo_root) if repo_root else None,
        evidence_roots,
    )
    scan_complete = ref_scan["complete"]

    def evidence_sources(row_id: str | None) -> list[str]:
        if not row_id:
            return []
        return sorted(refs.get(row_id, ()))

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
        lineage = _lineage_state(rows)

        if len(rows) == 1:
            # A single row per (market, phase) can never be a duplicate.
            strategy_action[rows[0]["strategy_id"]] = (
                ACTION_PRESERVE,
                "singleton (market, phase) cohort — never a duplicate",
            )
            continue

        if not lineage["parseable"]:
            cohort_class = "review-lineage-unproven"
            note = (
                "sibling ids do not parse to the canonical daily run/candidate"
                "/T24-attempt lineage, or strategy and research ids disagree "
                "on (run_id, candidate_key, attempt kind, attempt "
                "fingerprint), or the id-encoded phase/mode/version does not "
                "match the DB decision_phase/research phase/mode/definition "
                "version — the #28 attempt-lineage identity cannot be "
                "proven, so these rows are not proven duplicates"
            )
        elif not lineage["single_lineage"]:
            cohort_class = "review-cross-run-lineage"
            note = (
                "siblings span daily runs "
                f"{lineage['distinct_daily_runs']} — cross-run/base-scan "
                "siblings may be legitimate distinct historical observations; "
                "without explicit evidence they are the same #28 bug "
                "instance they fail closed to human review"
            )
        elif phase != "T24":
            cohort_class = "review-non-t24-phase"
            note = (
                "multi-row non-T24 cohort — the #28 bug affected the T24 "
                "finalize path only, so these rows are not proven duplicates"
            )
        elif not all(uniformity.values()):
            cohort_class = "review-mixed-identity"
            note = (
                "siblings differ in "
                + ", ".join(
                    k for k, ok in sorted(uniformity.items()) if not ok
                )
                + " — distinct strategy identities/decisions are legitimate "
                "per the #45 triage; not proven #28 duplicates"
            )
        else:
            cohort_class = "issue28-pattern"

        if cohort_class == "issue28-pattern":
            survivor_has_result = survivor["result_count"] > 0
            exec_ref_rows = [r for r in rows if r["has_durable_reference"]]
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
                elif evidence_sources(r["strategy_id"]):
                    strategy_action[r["strategy_id"]] = (
                        ACTION_PRESERVE,
                        "referenced by durable evidence ("
                        + ", ".join(evidence_sources(r["strategy_id"]))
                        + ") — Eval/ResearchBench/paired-evaluator/audit "
                        "lineage must stay reproducible",
                    )
                elif not scan_complete:
                    strategy_action[r["strategy_id"]] = (
                        ACTION_REVIEW,
                        "reference-safety unproven: the evidence scan is "
                        "incomplete ("
                        + "; ".join(
                            e
                            for src in ref_scan["sources"]
                            for e in src.get("errors", [])
                        )
                        + ") — fail closed per the #45 triage",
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
                        "proven #28 duplicate: single daily-run attempt "
                        f"lineage {lineage['distinct_daily_runs'][0]}/"
                        f"{lineage['candidate_keys'][0]} with uniform "
                        "material decision, no durable execution or evidence "
                        "references; survivor "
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
        else:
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
                elif evidence_sources(r["strategy_id"]):
                    strategy_action[r["strategy_id"]] = (
                        ACTION_PRESERVE,
                        "referenced by durable evidence ("
                        + ", ".join(evidence_sources(r["strategy_id"]))
                        + ") — Eval/ResearchBench/paired-evaluator/audit "
                        "lineage must stay reproducible",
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
                "lineage": lineage,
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
                    _row_report(
                        r,
                        strategy_action[r["strategy_id"]],
                        evidence_sources(r["strategy_id"]),
                    )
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
    # still referenced by a retained strategy) AND no durable evidence
    # artifact (e.g. a ResearchBench case) binds its id.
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
        run_refs = evidence_sources(r["id"])
        if not referencing:
            action = ACTION_REVIEW
            why = (
                "unreferenced research run — not the #28 artifact pattern "
                "(#28 churn runs always keep their strategy); needs human review"
            )
        elif run_refs:
            action = ACTION_PRESERVE
            why = (
                "referenced by durable evidence ("
                + ", ".join(run_refs)
                + ") — Eval/ResearchBench/paired-evaluator lineage must stay "
                "reproducible"
            )
        elif ACTION_PRESERVE in actions:
            action = ACTION_PRESERVE
            why = "referenced by at least one retained strategy"
        elif ACTION_REVIEW in actions:
            action = ACTION_REVIEW
            why = "referenced only by strategies that require human review"
        elif not scan_complete:
            action = ACTION_REVIEW
            why = (
                "reference-safety unproven: the evidence scan is incomplete — "
                "fail closed per the #45 triage"
            )
        else:
            action = ACTION_DELETE_SAFE
            why = (
                "referenced only by proven #28 duplicate strategies "
                "(fingerprint-churn research regeneration of the same "
                "market+phase within one daily-run attempt lineage)"
            )
        runs_report.append(
            {
                "research_id": r["id"],
                "market_id": r["market_id"],
                "phase": r["phase"],
                "created_at": r["created_at"],
                "referenced_by_strategies": [s["strategy_id"] for s in referencing],
                "evidence_references": run_refs,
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
        "db_path": Path(db_path).name,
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
        "evidence_reference_scan": ref_scan,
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


def _row_report(
    r: dict,
    action_and_why: tuple[str, str],
    evidence_refs: list[str],
) -> dict:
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
        "material_decision": r["material_decision"],
        "lineage": r["lineage"],
        "research_id": r["research_id"],
        "market_snapshot_id": r["market_snapshot_id"],
        "created_at": r["created_at"],
        "resolved_at": r["resolved_at"],
        "has_strategy_result": r["result_count"] > 0,
        "durable_references": r["durable_refs"],
        "evidence_references": evidence_refs,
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
        f"- `review-cross-run-lineage`: "
        f"{s['cohorts'].get('review-cross-run-lineage', 0)}",
        f"- `review-lineage-unproven`: "
        f"{s['cohorts'].get('review-lineage-unproven', 0)}",
        f"- `review-mixed-identity`: {s['cohorts'].get('review-mixed-identity', 0)}",
        f"- `review-non-t24-phase`: {s['cohorts'].get('review-non-t24-phase', 0)}",
        "",
        "## Evidence reference scan",
        "",
        f"- complete: **{report['evidence_reference_scan']['complete']}** "
        "(incomplete ⇒ delete-safe demoted to requires-human-review)",
        "",
        "| source | kind | status | files/rows | errors |",
        "|---|---|---|---|---|",
    ]
    for src in report["evidence_reference_scan"]["sources"]:
        kind = src.get("kind", "file-root")
        status = src.get("status", "scanned")
        volume = src.get("files_scanned", src.get("rows_scanned", 0))
        errors = "; ".join(src.get("errors", [])) or "—"
        lines.append(
            f"| `{src['label']}` | {kind} | {status} | {volume} | {errors} |"
        )
    lines += [
        "",
        "## Duplicate cohorts detail",
        "",
        "| market | phase | class | rows | lineage runs | survivor |"
        " delete-safe | review | window (pre/post fix) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in report["cohorts"]:
        n_del = sum(1 for r in c["rows"] if r["proposed_action"] == ACTION_DELETE_SAFE)
        n_rev = sum(1 for r in c["rows"] if r["proposed_action"] == ACTION_REVIEW)
        w = c["created_window"]
        runs = ", ".join(c["lineage"]["distinct_daily_runs"]) or "n/a"
        lines.append(
            f"| {c['market_id']} | {c['phase']} | `{c['cohort_class']}` | "
            f"{c['cohort_size']} | {runs} | "
            f"`{c['survivor']['strategy_id']}` | "
            f"{n_del} | {n_rev} | {w['pre_fix_rows']}/{w['post_fix_rows']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _sanitize_text(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def sanitize_report_json(report: dict) -> str:
    """Serialize the report with credential-shaped strings redacted."""
    return (
        _sanitize_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        )
        + "\n"
    )


def _default_repo_root(db_path: str | Path) -> Path:
    """Standard layout: <repo>/data/trader.db → repo root is two levels up."""
    path = Path(db_path).resolve()
    if path.parent.name == "data":
        return path.parent.parent
    return path.parent


# ---------------------------------------------------------------------------
# Phase 2: guarded --apply cleanup (issue #45 operator instructions)
# ---------------------------------------------------------------------------

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_FAILED = 3

SQLITE_MAGIC = b"SQLite format 3\x00"
DELETE_CHUNK_SIZE = 500
PRODUCTION_DB_NAME = "trader.db"
PRODUCTION_DATA_DIR = "data"

APPLY_TRANSACTION_NOTE = (
    "BEGIN IMMEDIATE; detect+delete+foreign_key_check; COMMIT "
    "(VACUUM strictly after)"
)
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_CHECKSUM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+\S")


class Refused(Exception):
    """A guard refused the apply before any write (exit code 2)."""


class ApplyError(Exception):
    """An in-transaction/post-commit invariant failed (exit code 3).

    ``report`` carries the partial apply report so the failure can still be
    recorded in ``--apply-report`` (e.g. non-converged post-apply counts).
    """

    def __init__(self, message: str, report: dict | None = None):
        super().__init__(message)
        self.report = report


def is_production_db(db_path: str | Path) -> bool:
    """True when the target looks like a production checkout DB.

    Shape: a file literally named ``trader.db`` inside a directory named
    ``data`` whose parent looks like a repo checkout — it contains ``.git``
    (main checkout or a git worktree) or both this very script under
    ``scripts/`` and a ``trader/`` package.  Apply hard-refuses on such
    paths unless the operator explicitly passes
    ``--allow-production-apply`` (which lifts only this guard).
    """
    path = Path(db_path).resolve()
    if path.name != PRODUCTION_DB_NAME or path.parent.name != PRODUCTION_DATA_DIR:
        return False
    repo = path.parent.parent
    return (repo / ".git").exists() or (
        (repo / "scripts" / Path(__file__).name).exists()
        and (repo / "trader").is_dir()
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _logical_content_digest(conn: sqlite3.Connection) -> str:
    """Digest of the logical DB content (schema + data) via ``iterdump``.

    Byte-level digests of two logically identical SQLite files differ (page
    layout, free pages), so "is this backup a copy of the current target"
    must be answered on the logical dump, not on raw bytes.
    """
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


def _expected_backup_sha256(value: str | None) -> tuple[str | None, str]:
    """Resolve ``--backup-sha256`` to a hex digest.

    Accepts a literal 64-char hex string or a path to a ``sha256sum``-style
    checksum file (``<hex>  <filename>``).  Returns ``(digest, source)``.
    """
    if value is None:
        return None, "none"
    if _HEX64_RE.match(value):
        return value.lower(), "explicit"
    checksum_file = Path(value)
    if checksum_file.is_file():
        text = checksum_file.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            m = _CHECKSUM_LINE_RE.match(line)
            if m:
                return m.group(1).lower(), "explicit"
        raise Refused(
            f"backup checksum file {checksum_file.name} has no usable "
            "'<sha256>  <filename>' line"
        )
    raise Refused(
        "--backup-sha256 must be a 64-char hex digest or a path to an "
        f"existing checksum file (got: {value!r})"
    )


def verify_backup(
    backup_path: str | Path,
    backup_sha256: str | None,
    target_tables: list[str],
    target_path: str | Path | None = None,
) -> dict:
    """Verify the backup is a usable, trustworthy restore point.

    Every check must pass before the target is opened read-write; any failure
    raises :class:`Refused` (exit 2) without touching the target.
    """
    import os

    path = Path(backup_path)
    if not path.exists():
        raise Refused(f"backup not found: {path} (--backup is required with --apply)")
    if not path.is_file():
        raise Refused(f"backup is not a regular file: {path}")
    size = path.stat().st_size
    if size <= 0:
        raise Refused(f"backup is empty (0 bytes): {path}")

    # Blocker 3.2: Reject backup == target (same underlying file)
    if target_path is not None:
        target = Path(target_path)
        if target.exists() and target.is_file():
            try:
                if os.path.samefile(path, target):
                    raise Refused(
                        f"backup and target are the same file ({path}) — "
                        "refusing: a backup must be a distinct restore point"
                    )
            except OSError:
                # samefile may fail on Windows or with unusual paths; ignore
                pass

    with path.open("rb") as fh:
        if fh.read(len(SQLITE_MAGIC)) != SQLITE_MAGIC:
            raise Refused(
                f"backup is not a SQLite database (bad magic header): {path.name}"
            )

    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        if quick_check != "ok":
            raise Refused(
                f"backup failed PRAGMA quick_check ({quick_check!r}): {path.name}"
            )
        backup_tables = _user_tables(conn)
    finally:
        conn.close()

    computed = _sha256_file(path)
    expected, source = _expected_backup_sha256(backup_sha256)
    if expected is None and source == "none":
        sidecar = path.with_name(path.name + ".sha256")
        if sidecar.is_file():
            expected, source = _sidecar_sha256(sidecar), "sidecar"

    # Blocker 3.1: Reject when no explicit sha256 or sidecar exists
    if expected is None:
        raise Refused(
            f"backup has no checksum verification (--backup-sha256 not provided "
            f"and no {path.name}.sha256 sidecar found) — refusing: "
            "a verified restore point is required for apply"
        )

    if expected != computed:
        raise Refused(
            f"backup sha256 mismatch ({source}): expected {expected}, "
            f"computed {computed} for {path.name}"
        )

    if backup_tables != target_tables:
        raise Refused(
            "backup table set differs from the target database "
            f"(backup-only: {sorted(set(backup_tables) - set(target_tables))}, "
            f"target-only: {sorted(set(target_tables) - set(backup_tables))}) — "
            "refusing: this may be a backup of the wrong database"
        )

    # Blocker 3.3: same schema is not enough — the backup must be a logical
    # copy of the *current* target. A stale backup (target moved on after the
    # copy) or a same-schema wrong-database backup must fail closed.
    if target_path is not None:
        target = Path(target_path)
        if target.exists() and target.is_file():
            t_conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
            try:
                target_digest = _logical_content_digest(t_conn)
            finally:
                t_conn.close()
            b_conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                backup_digest = _logical_content_digest(b_conn)
            finally:
                b_conn.close()
            if target_digest != backup_digest:
                raise Refused(
                    f"backup content does not match the current target database "
                    f"({path.name}: logical sha256 {backup_digest[:12]}…, "
                    f"target: {target_digest[:12]}…) — refusing: stale or "
                    "wrong-database backup; re-create the backup from the "
                    "current target"
                )

    return {
        "path": path.name,
        "sha256": computed,
        "bytes": size,
        "quick_check": "ok",
        "sha256_source": source,
        "tables_match": True,
        "verified": True,
    }


def _sidecar_sha256(sidecar: Path) -> str:
    for line in sidecar.read_text(
        encoding="utf-8", errors="replace"
    ).splitlines():
        m = _CHECKSUM_LINE_RE.match(line)
        if m:
            return m.group(1).lower()
    raise Refused(
        f"backup sidecar {sidecar.name} has no usable '<sha256>  <filename>' line"
    )


def _plan_from_report(report: dict) -> dict:
    """Extract the exact deletion plan from a detection report.

    The detector stays the SINGLE deletion authority: the plan is derived
    from its per-row proposals and cross-checked against its own summary
    counters, so a reporting bug can never silently widen the scope.
    """
    strategy_ids = sorted(
        row["strategy_id"]
        for cohort in report["cohorts"]
        for row in cohort["rows"]
        if row["proposed_action"] == ACTION_DELETE_SAFE
    )
    result_strategy_ids = sorted(
        row["strategy_id"]
        for row in report["strategy_results"]
        if row["proposed_action"] == ACTION_DELETE_SAFE
    )
    research_ids = sorted(
        row["research_id"]
        for row in report["research_runs"]
        if row["proposed_action"] == ACTION_DELETE_SAFE
    )
    summary = report["summary"]
    for label, extracted, counted in (
        ("strategies", strategy_ids, summary["strategies"]),
        ("strategy_results", result_strategy_ids, summary["strategy_results"]),
        ("research_runs", research_ids, summary["research_runs"]),
    ):
        if len(extracted) != counted[ACTION_DELETE_SAFE]:
            raise ApplyError(
                f"internal error: extracted {len(extracted)} delete-safe {label} "
                f"ids but the report summary counts {counted[ACTION_DELETE_SAFE]}"
            )
    if not set(result_strategy_ids) <= set(strategy_ids):
        raise ApplyError(
            "internal error: a delete-safe strategy_results row rides on a "
            "strategy that is not proposed delete-safe"
        )
    return {
        "strategies": len(strategy_ids),
        "strategy_results": len(result_strategy_ids),
        "research_runs": len(research_ids),
        "strategy_ids": strategy_ids,
        "result_strategy_ids": result_strategy_ids,
        "research_ids": research_ids,
    }


def _load_expected_plan(plan_path: str | Path) -> dict:
    """Load and validate an operator-reviewed plan artifact.

    The plan must have been created by --plan and contains the exact
    delete-safe id lists that were reviewed and approved.
    """
    path = Path(plan_path)
    if not path.exists():
        raise Refused(
            f"expected plan not found: {path} (--expected-plan is required "
            "for safe apply)"
        )
    if not path.is_file():
        raise Refused(f"expected plan is not a regular file: {path}")

    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise Refused(
            f"expected plan {path.name} is not valid JSON: {exc}"
        ) from exc

    # Accept both the --plan artifact shape (counts nested under
    # "plan_counts") and the flat shape, so a reviewed --plan output can be
    # round-tripped directly as --expected-plan.
    if "plan_counts" in plan:
        for key, value in plan["plan_counts"].items():
            plan.setdefault(key, value)

    # Validate the artifact shape: it must really be a Phase-2 --plan artifact
    # (R2 review 4978996319).  A hand-written or wrong-tool JSON that happens
    # to carry the right keys is not an operator-reviewed plan.
    if plan.get("tool") != PLAN_TOOL:
        raise Refused(
            f"expected plan {path.name} was not produced by {PLAN_TOOL} "
            f"(tool={plan.get('tool')!r}) — refusing: only a reviewed "
            "--plan artifact may drive apply"
        )
    if plan.get("mode") != PLAN_MODE:
        raise Refused(
            f"expected plan {path.name} is not a {PLAN_MODE!r}-mode artifact "
            f"(mode={plan.get('mode')!r}) — refusing: only a reviewed dry-run "
            "--plan artifact may drive apply"
        )
    if plan.get("report_version") != APPLY_REPORT_VERSION:
        raise Refused(
            f"expected plan {path.name} carries report_version="
            f"{plan.get('report_version')!r} but apply expects "
            f"{APPLY_REPORT_VERSION} — refusing: regenerate and re-review the "
            "plan with matching tool versions"
        )
    plan_repo_root = plan.get("repo_root")
    if not isinstance(plan_repo_root, str) or not plan_repo_root.strip():
        raise Refused(
            f"expected plan {path.name} has no repo_root provenance "
            f"(repo_root={plan_repo_root!r}) — refusing: the reviewed "
            "evidence-scan context is unknown"
        )

    # Validate the plan structure
    required_keys = {
        "strategy_ids", "result_strategy_ids", "research_ids",
        "strategies", "strategy_results", "research_runs",
    }
    missing = required_keys - set(plan.keys())
    if missing:
        raise Refused(
            f"expected plan {path.name} is missing required keys: {sorted(missing)}"
        )

    # Validate the counts match the list lengths
    if len(plan["strategy_ids"]) != plan["strategies"]:
        raise Refused(
            f"expected plan {path.name} has inconsistent strategy count: "
            f"strategies={plan['strategies']} but strategy_ids length="
            f"{len(plan['strategy_ids'])}"
        )
    if len(plan["result_strategy_ids"]) != plan["strategy_results"]:
        raise Refused(
            f"expected plan {path.name} has inconsistent strategy_results count: "
            f"strategy_results={plan['strategy_results']} but "
            f"result_strategy_ids length={len(plan['result_strategy_ids'])}"
        )
    if len(plan["research_ids"]) != plan["research_runs"]:
        raise Refused(
            f"expected plan {path.name} has inconsistent research_runs count: "
            f"research_runs={plan['research_runs']} but research_ids length="
            f"{len(plan['research_ids'])}"
        )

    return plan


def _compare_plans(computed: dict, expected: dict, expected_plan_path: Path) -> None:
    """Compare computed plan with expected plan; raise Refused on mismatch.

    Any drift between the reviewed plan and the current state is a hard refusal.
    """
    mismatches = []

    # Check strategy_ids
    if computed["strategy_ids"] != expected["strategy_ids"]:
        computed_set = set(computed["strategy_ids"])
        expected_set = set(expected["strategy_ids"])
        only_in_computed = sorted(computed_set - expected_set)
        only_in_expected = sorted(expected_set - computed_set)
        if only_in_computed:
            mismatches.append(
                f"strategy_ids drift: {len(only_in_computed)} new delete-safe "
                f"strategies not in reviewed plan (e.g., {only_in_computed[:3]}"
                f"{', …' if len(only_in_computed) > 3 else ''})"
            )
        if only_in_expected:
            mismatches.append(
                f"strategy_ids drift: {len(only_in_expected)} reviewed strategies "
                f"no longer delete-safe (e.g., {only_in_expected[:3]}"
                f"{', …' if len(only_in_expected) > 3 else ''})"
            )

    # Check result_strategy_ids
    if computed["result_strategy_ids"] != expected["result_strategy_ids"]:
        computed_set = set(computed["result_strategy_ids"])
        expected_set = set(expected["result_strategy_ids"])
        only_in_computed = sorted(computed_set - expected_set)
        only_in_expected = sorted(expected_set - computed_set)
        if only_in_computed:
            mismatches.append(
                f"result_strategy_ids drift: {len(only_in_computed)} new delete-safe "
                f"results not in reviewed plan"
            )
        if only_in_expected:
            mismatches.append(
                f"result_strategy_ids drift: {len(only_in_expected)} reviewed results "
                f"no longer delete-safe"
            )

    # Check research_ids
    if computed["research_ids"] != expected["research_ids"]:
        computed_set = set(computed["research_ids"])
        expected_set = set(expected["research_ids"])
        only_in_computed = sorted(computed_set - expected_set)
        only_in_expected = sorted(expected_set - computed_set)
        if only_in_computed:
            mismatches.append(
                f"research_ids drift: {len(only_in_computed)} new delete-safe "
                f"research runs not in reviewed plan"
            )
        if only_in_expected:
            mismatches.append(
                f"research_ids drift: {len(only_in_expected)} reviewed research runs "
                f"no longer delete-safe"
            )

    if mismatches:
        raise Refused(
            f"computed plan does not match the reviewed plan "
            f"({expected_plan_path.name}) — refusing to apply: "
            f"{'; '.join(mismatches)}"
        )


def _chunks(ids: list[str]) -> Iterator[list[str]]:
    for start in range(0, len(ids), DELETE_CHUNK_SIZE):
        yield ids[start : start + DELETE_CHUNK_SIZE]


def _delete_by_ids(
    conn: sqlite3.Connection, table: str, column: str, ids: list[str]
) -> int:
    """Parameterized chunked IN-list delete; returns the deleted rowcount."""
    deleted = 0
    for chunk in _chunks(ids):
        placeholders = ",".join("?" for _ in chunk)
        deleted += conn.execute(
            f"DELETE FROM {table} WHERE {column} IN ({placeholders})",
            chunk,
        ).rowcount
    return deleted


def _assert_no_retained_strategy_references(
    conn: sqlite3.Connection, plan: dict
) -> None:
    """No retained strategy may reference a to-be-deleted research run.

    Equivalent to ``SELECT COUNT(*) FROM strategies WHERE research_id IN
    (research_ids) AND id NOT IN (strategy_ids) == 0``, chunked so the bind
    list never exceeds :data:`DELETE_CHUNK_SIZE` parameters.
    """
    if not plan["research_ids"]:
        return
    deletable = set(plan["strategy_ids"])
    for chunk in _chunks(plan["research_ids"]):
        placeholders = ",".join("?" for _ in chunk)
        referencing = {
            row[0]
            for row in conn.execute(
                f"SELECT id FROM strategies WHERE research_id IN "
                f"({placeholders})",
                chunk,
            )
        }
        leaked = referencing - deletable
        if leaked:
            raise ApplyError(
                f"sanity violation: {len(leaked)} retained strategie(s) "
                f"({', '.join(sorted(leaked)[:3])}"
                f"{', …' if len(leaked) > 3 else ''}) reference a research "
                "run proposed for deletion"
            )


def _rebind_backup_to_locked_target(
    tx_conn: sqlite3.Connection, backup_path: Path
) -> str:
    """Re-verify the backup↔target logical-content binding under the write
    lock (R2 review TOCTOU): verify_backup() compared digests outside any
    lock; the target may have drifted between preflight and this
    transaction. Recompute both logical digests with the lock held and
    refuse on drift — zero writes."""
    try:
        b_conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise Refused(
            f"backup cannot be re-opened under the write lock "
            f"({backup_path.name}): {exc}"
        ) from exc
    try:
        backup_digest = _logical_content_digest(b_conn)
    except sqlite3.Error as exc:
        raise Refused(
            f"backup logical digest failed under the write lock "
            f"({backup_path.name}): {exc}"
        ) from exc
    finally:
        b_conn.close()
    target_digest = _logical_content_digest(tx_conn)
    if backup_digest != target_digest:
        raise Refused(
            f"backup no longer matches the target state under the write lock "
            f"(logical sha256: backup {backup_digest[:12]}…, target "
            f"{target_digest[:12]}…) — the target changed between backup "
            "verification and the transaction; refusing with zero writes; "
            "re-create the backup from the current target"
        )
    return target_digest


def run_apply(
    db_path: str | Path,
    repo_root: Path | str | None,
    backup: str | Path,
    backup_sha256: str | None,
    vacuum: bool,
    expected_plan: str | None = None,
    *,
    allow_production: bool = False,
) -> tuple[dict, dict]:
    """Run the guarded cleanup. Returns ``(apply_report, post_detect_report)``.

    Raises :class:`Refused` (exit 2) before any write — including when the
    operator-reviewed ``expected_plan`` or an explicit ``repo_root`` is
    missing/mismatched — and :class:`ApplyError` (exit 3) on any
    in-transaction or post-commit invariant failure.

    ``allow_production`` is the Phase-3 operator authorization: it lifts
    ONLY the ``is_production_db()`` guard below.  Every other precondition
    still applies, unchanged and in the same order.
    """
    db_path = Path(db_path)
    production_db = is_production_db(db_path)
    if production_db and not allow_production:
        raise Refused(
            f"{db_path} is a production-shaped database (data/trader.db "
            "inside a repo checkout); applying to production requires the "
            "explicit operator flag --allow-production-apply, which lifts "
            "ONLY this production guard (every other precondition still "
            "applies)"
        )
    if repo_root is None or not str(repo_root).strip():
        raise Refused(
            "apply requires an explicit --repo-root (the reviewed repo/evidence "
            "context); no default is applied in apply mode"
        )
    if expected_plan is None or not str(expected_plan).strip():
        raise Refused(
            "run_apply requires an operator-reviewed expected plan "
            "(--expected-plan PATH); refusing: apply without a reviewed exact "
            "plan is disabled"
        )

    # Blocker 1 / R2 review: load and validate the operator-reviewed plan
    # (fail fast, before any write connection is opened).
    loaded_expected_plan = _load_expected_plan(expected_plan)

    # Bind the runtime evidence context to the reviewed one: the plan's ids
    # were reviewed against a specific repo root (evidence roots, audit
    # payloads); scanning a different tree silently changes delete-safety.
    plan_repo_root = Path(loaded_expected_plan["repo_root"])
    runtime_repo_root = Path(repo_root)
    if plan_repo_root.resolve() != runtime_repo_root.resolve():
        raise Refused(
            f"repo/evidence context mismatch: the reviewed plan was generated "
            f"against repo root {plan_repo_root} but apply runs with "
            f"{runtime_repo_root} — refusing (evidence-scan context must match "
            "the reviewed artifact)"
        )

    try:
        target_conn = connect_read_only(db_path)
    except FileNotFoundError as exc:
        raise Refused(str(exc)) from exc
    try:
        target_tables = _user_tables(target_conn)
    finally:
        target_conn.close()

    backup_info = verify_backup(backup, backup_sha256, target_tables, db_path)

    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        fk_enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        if not fk_enabled:
            raise ApplyError(
                "PRAGMA foreign_keys = ON did not read back 1 — aborting"
            )

        apply_report: dict = {
            "tool": "detect_issue28_duplicates",
            "mode": "apply",
            "report_version": APPLY_REPORT_VERSION,
            "issue": "#45 Phase 2 (refs #28)",
            "db_path": db_path.name,
            "generated_at": datetime.now(UTC).isoformat(),
            "backup": backup_info,
            "guards": {
                # Actual value (Phase 3): True when the target is
                # production-shaped, in which case the operator must have
                # authorized the apply with --allow-production-apply (which
                # lifts only that guard).
                "production_db": production_db,
                "production_apply_authorized": allow_production,
                "foreign_keys_enabled": True,
                # An operator-reviewed exact plan is a hard precondition of
                # apply (R2 review 4978996319): run_apply refuses earlier
                # without one, so this is always True here.
                "expected_plan_used": True,
                # The backup↔target logical-content binding is re-verified
                # under BEGIN IMMEDIATE, closing the preflight→transaction
                # TOCTOU window (R2 review 4978996319).
                "backup_rebound_in_transaction": True,
            },
            "plan": None,
            "deleted": {"strategy_results": 0, "strategies": 0, "research_runs": 0},
            "foreign_key_check": {"violations": None},
            "convergence": None,
            "vacuum": {"requested": vacuum, "executed": False},
            "transaction": APPLY_TRANSACTION_NOTE,
        }

        conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-bind the backup to the now-locked target BEFORE any write:
            # verify_backup() compared logical digests outside any lock, so
            # the target may have drifted between preflight and here.
            _rebind_backup_to_locked_target(conn, Path(backup))

            # The plan is computed from the exact state being modified: the
            # detector runs on this connection, inside this transaction.
            report = detect(conn, db_path=db_path, repo_root=repo_root)
            plan = _plan_from_report(report)
            apply_report["plan"] = plan

            # Blocker 1: the computed plan must match the reviewed plan
            # exactly; any drift is a hard refusal.
            _compare_plans(plan, loaded_expected_plan, Path(expected_plan))

            _assert_no_retained_strategy_references(conn, plan)

            deleted_results = _delete_by_ids(
                conn, "strategy_results", "strategy_id", plan["result_strategy_ids"]
            )
            deleted_strategies = _delete_by_ids(
                conn, "strategies", "id", plan["strategy_ids"]
            )
            deleted_runs = _delete_by_ids(
                conn, "research_runs", "id", plan["research_ids"]
            )
            apply_report["deleted"] = {
                "strategy_results": deleted_results,
                "strategies": deleted_strategies,
                "research_runs": deleted_runs,
            }
            if (
                deleted_results != plan["strategy_results"]
                or deleted_strategies != plan["strategies"]
                or deleted_runs != plan["research_runs"]
            ):
                raise ApplyError(
                    "deleted rowcounts do not match the plan sizes "
                    f"(plan: strategy_results={plan['strategy_results']}, "
                    f"strategies={plan['strategies']}, "
                    f"research_runs={plan['research_runs']}; "
                    f"deleted: strategy_results={deleted_results}, "
                    f"strategies={deleted_strategies}, "
                    f"research_runs={deleted_runs})",
                    report=apply_report,
                )

            # Blocker 2: In-transaction convergence check BEFORE COMMIT
            # The detector sees its own deletes and must propose zero delete-safe rows.
            post_delete_report = detect(conn, db_path=db_path, repo_root=repo_root)
            post_delete_counts = {
                table: post_delete_report["summary"][table][ACTION_DELETE_SAFE]
                for table in ("strategies", "strategy_results", "research_runs")
            }
            apply_report["convergence"] = {
                "post_delete_delete_safe": post_delete_counts,
                "converged": not any(post_delete_counts.values()),
            }
            if not apply_report["convergence"]["converged"]:
                raise ApplyError(
                    "in-transaction post-delete detection still proposes "
                    "delete-safe rows "
                    f"({post_delete_counts}) — refusing to COMMIT (rolled back)",
                    report=apply_report,
                )

            # FK check only after convergence is confirmed
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            apply_report["foreign_key_check"] = {"violations": len(violations)}
            if violations:
                raise ApplyError(
                    f"PRAGMA foreign_key_check reported {len(violations)} "
                    "violation(s) before COMMIT — rolled back",
                    report=apply_report,
                )
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

        # Post-commit diagnostic convergence check (for logging/reporting only)
        post = detect(conn, db_path=db_path, repo_root=repo_root)
        post_counts = {
            table: post["summary"][table][ACTION_DELETE_SAFE]
            for table in ("strategies", "strategy_results", "research_runs")
        }
        # This should always be converged if the in-transaction check passed
        apply_report["post_commit_diagnostic"] = {
            "delete_safe": post_counts,
            "matches_in_transaction": post_counts == post_delete_counts,
        }

        # VACUUM is strictly outside (and after) the correctness transaction.
        if vacuum:
            conn.execute("VACUUM")
            apply_report["vacuum"]["executed"] = True

        return apply_report, post
    finally:
        conn.close()


def build_plan_artifact(
    report: dict, db_path: str | Path, repo_root: str | Path | None = None
) -> dict:
    """Sanitized, read-only apply-plan artifact for ``--plan``."""
    plan = _plan_from_report(report)
    try:
        db_sha256 = _sha256_file(Path(db_path))
    except OSError:
        # Provenance only (never validated at apply time): a transient read
        # failure must not break the read-only dry run.
        db_sha256 = None
    artifact = {
        "tool": PLAN_TOOL,
        "mode": PLAN_MODE,
        "report_version": APPLY_REPORT_VERSION,
        "issue": "#45 Phase 2 (refs #28)",
        "db_path": Path(db_path).name,
        "repo_root": str(Path(repo_root)) if repo_root is not None else None,
        "db_sha256": db_sha256,
        "generated_at": report["generated_at"],
        "summary": report["summary"],
        "strategy_ids": plan["strategy_ids"],
        "result_strategy_ids": plan["result_strategy_ids"],
        "research_ids": plan["research_ids"],
        "plan_counts": {
            "strategies": plan["strategies"],
            "strategy_results": plan["strategy_results"],
            "research_runs": plan["research_runs"],
        },
        "notes": {
            "read_only": (
                "This artifact was produced by a read-only dry run; nothing "
                "was deleted."
            ),
            "apply_requires_verified_backup": (
                "Applying requires --apply with a verified backup "
                "(--backup PATH, optionally --backup-sha256)."
            ),
            "production_guard": (
                "Applying to a production data/trader.db requires the "
                "explicit operator flag --allow-production-apply, which "
                "lifts only the production guard (all other preconditions "
                "still apply)."
            ),
        },
    }
    if repo_root is None:
        artifact.pop("repo_root", None)
    return artifact


def _print_apply_summary(apply_report: dict, apply_report_path: str | None) -> None:
    plan = apply_report["plan"]
    deleted = apply_report["deleted"]
    conv = apply_report["convergence"]
    print(f"Guarded #28 duplicate cleanup applied to: {apply_report['db_path']}")
    if apply_report["guards"].get("production_apply_authorized"):
        print(
            "Production apply authorized: target is production-shaped; "
            "--allow-production-apply lifted only the production guard"
        )
    backup = apply_report["backup"]
    print(
        f"Backup verified: {backup['path']} (sha256={backup['sha256']}, "
        f"{backup['bytes']} bytes, quick_check ok, tables match)"
    )
    print(
        "Plan (delete-safe): "
        f"strategies={plan['strategies']}, "
        f"strategy_results={plan['strategy_results']}, "
        f"research_runs={plan['research_runs']}"
    )
    print(
        "Deleted: strategy_results="
        f"{deleted['strategy_results']}, strategies={deleted['strategies']}, "
        f"research_runs={deleted['research_runs']}"
    )
    print(
        f"foreign_key_check: {apply_report['foreign_key_check']['violations']} "
        "violation(s)"
    )
    post = conv["post_delete_delete_safe"]
    print(
        "Convergence (post-apply delete-safe): "
        f"strategies={post['strategies']}, "
        f"strategy_results={post['strategy_results']}, "
        f"research_runs={post['research_runs']} "
        f"(converged={conv['converged']})"
    )
    vacuum = apply_report["vacuum"]
    print(
        f"VACUUM: requested={vacuum['requested']}, "
        f"executed={vacuum['executed']}"
    )
    if apply_report_path:
        print(f"Sanitized apply report written to: {apply_report_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only detector for the issue #28 duplicate cohort (#45 "
            "Phase 1), with a guarded --apply cleanup (Phase 2). Default "
            "mode never mutates the database."
        )
    )
    parser.add_argument(
        "--db",
        default=str(Path(__file__).resolve().parent.parent / "data" / "trader.db"),
        help="Path to the trader SQLite database (opened read-only)",
    )
    parser.add_argument(
        "--repo-root",
        default=None,
        help=(
            "Repository root used to resolve the file-backed evidence roots "
            "(data/eval-traces, data/research-bench, ...). Default: derived "
            "from the DB path (parent of its data/ directory)."
        ),
    )
    parser.add_argument(
        "--json",
        help="Write the full sanitized machine-readable JSON report here",
    )
    parser.add_argument(
        "--markdown",
        help="Write a sanitized markdown summary to this path",
    )
    parser.add_argument(
        "--plan",
        help=(
            "Dry-run mode: write a sanitized JSON apply-plan artifact (the "
            "exact delete-safe id lists). Read-only."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Delete exactly the detector's delete-safe rows. Requires "
            "--backup, --expected-plan and an explicit --repo-root; refuses "
            "on production databases unless --allow-production-apply is "
            "explicitly given."
        ),
    )
    parser.add_argument(
        "--allow-production-apply",
        action="store_true",
        help=(
            "Explicit operator authorization to apply to a production-shaped "
            "data/trader.db. Lifts ONLY the production guard — every other "
            "precondition (explicit --repo-root, reviewed --expected-plan, "
            "verified backup) still applies."
        ),
    )
    parser.add_argument(
        "--backup",
        help="Path to a verified backup of the target DB (required with --apply)",
    )
    parser.add_argument(
        "--backup-sha256",
        help=(
            "Explicit backup checksum: a 64-char hex digest or a path to a "
            "'<sha256>  <filename>' checksum file. Takes precedence over a "
            "<backup>.sha256 sidecar."
        ),
    )
    parser.add_argument(
        "--expected-plan",
        help=(
            "Path to a previously reviewed plan artifact (--plan output); "
            "REQUIRED with --apply. Apply verifies the computed plan matches "
            "exactly before any deletion."
        ),
    )
    parser.add_argument(
        "--vacuum",
        action="store_true",
        help=(
            "After the correctness transaction commits, VACUUM the target. "
            "Only meaningful with --apply."
        ),
    )
    parser.add_argument(
        "--apply-report",
        help="Apply mode: write the sanitized JSON apply report here",
    )
    args = parser.parse_args(argv)

    if args.vacuum and not args.apply:
        print(
            "warning: --vacuum is only meaningful with --apply; ignoring it "
            "for the read-only dry run",
            file=sys.stderr,
        )
    if args.allow_production_apply and not args.apply:
        print(
            "warning: --allow-production-apply is only meaningful with "
            "--apply; ignoring it for the read-only dry run",
            file=sys.stderr,
        )
    if args.plan and args.apply:
        print(
            "warning: --plan is a dry-run artifact and is ignored in apply "
            "mode; use --apply-report instead",
            file=sys.stderr,
        )

    if args.apply:
        # No silent repo-root default in apply mode: pass the raw explicit
        # value through and let run_apply fail closed when it is missing.
        explicit = (
            args.repo_root if (args.repo_root and str(args.repo_root).strip())
            else None
        )
        return _run_cli_apply(args, Path(explicit) if explicit else None)
    repo_root = Path(args.repo_root) if args.repo_root else _default_repo_root(args.db)

    conn = connect_read_only(args.db)
    try:
        report = detect(conn, db_path=args.db, repo_root=repo_root)
    finally:
        conn.close()

    if args.plan:
        Path(args.plan).write_text(
            sanitize_report_json(build_plan_artifact(report, args.db, repo_root)),
            encoding="utf-8",
        )
    if args.json:
        Path(args.json).write_text(
            sanitize_report_json(report), encoding="utf-8"
        )
    if args.markdown:
        Path(args.markdown).write_text(
            _sanitize_text(render_markdown(report)), encoding="utf-8"
        )

    s = report["summary"]
    print(f"Read-only #28 duplicate detection on: {args.db}")
    print(f"Evidence roots resolved against repo root: {repo_root}")
    print(
        "Evidence reference scan complete: "
        f"{report['evidence_reference_scan']['complete']}"
    )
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
    if args.plan:
        print(f"Sanitized apply plan written to: {args.plan}")
    if args.json:
        print(f"Sanitized JSON report written to: {args.json}")
    if args.markdown:
        print(f"Sanitized markdown report written to: {args.markdown}")
    print("(read-only dry run — nothing was modified)")
    return 0


def _run_cli_apply(args: argparse.Namespace, repo_root: Path | None) -> int:
    """Apply-mode CLI driver: guards first, then the guarded cleanup."""
    if not args.backup:
        print(
            "refused: --apply requires --backup PATH (a verified backup of "
            "the target database)",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    try:
        apply_report, post_report = run_apply(
            args.db,
            repo_root,
            args.backup,
            args.backup_sha256,
            vacuum=args.vacuum,
            expected_plan=args.expected_plan,
            allow_production=args.allow_production_apply,
        )
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    except ApplyError as exc:
        print(f"apply failed: {exc}", file=sys.stderr)
        report = exc.report or {}
        if args.apply_report and report:
            Path(args.apply_report).write_text(
                sanitize_report_json(report), encoding="utf-8"
            )
        return EXIT_FAILED

    if args.apply_report:
        Path(args.apply_report).write_text(
            sanitize_report_json(apply_report), encoding="utf-8"
        )
    # --json/--markdown in apply mode describe the POST-apply state.
    if args.json:
        Path(args.json).write_text(
            sanitize_report_json(post_report), encoding="utf-8"
        )
    if args.markdown:
        Path(args.markdown).write_text(
            _sanitize_text(render_markdown(post_report)), encoding="utf-8"
        )
    _print_apply_summary(apply_report, args.apply_report)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
