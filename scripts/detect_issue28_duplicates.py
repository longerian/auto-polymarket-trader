#!/usr/bin/env python3
"""Read-only detector for the issue #28 duplicate cohort (issue #45 Phase 1).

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
* the whole tool is strictly read-only (``mode=ro`` + ``query_only=ON``);
  there is no apply/delete path in Phase 1.

Determinism: two runs over an unchanged database produce identical
*proposal content*; only the ``generated_at`` timestamp differs.

The 888764c fix timestamp is reported as informational window metadata only
— NOT a hard gate — because the settlement-side duplication and T24
fingerprint churn continued after the forward fix (see the 2026-08-14
measurement in issue #45: 40 strategy_results rows for 15 real matches).

Usage:
    python scripts/detect_issue28_duplicates.py
        [--db PATH] [--repo-root PATH] [--json PATH] [--markdown PATH]

Written reports are sanitized (credential-shaped strings redacted, database
path reduced to its file name) so they can be attached to the PR/issue.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

REPORT_VERSION = 3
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
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root) if args.repo_root else _default_repo_root(args.db)

    conn = connect_read_only(args.db)
    try:
        report = detect(conn, db_path=args.db, repo_root=repo_root)
    finally:
        conn.close()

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
    if args.json:
        print(f"Sanitized JSON report written to: {args.json}")
    if args.markdown:
        print(f"Sanitized markdown report written to: {args.markdown}")
    print("(read-only dry run — nothing was modified)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
