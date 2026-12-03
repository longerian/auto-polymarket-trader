#!/usr/bin/env python3
"""Deterministic Dual-Judge **finalize** adapter (Issue #142 P1-D, Step 5b).

Reads the plan emitted by ``scripts/prepare_dual_judge.py`` plus the judge
outputs collected by the orchestrator (per-judge JSON objects), then —
reusing ``trader.dual_judge`` canonical authorities verbatim — validates,
adjudicates, persists Silver/review, marks cases completed (fail-closed on
missing case_hash, PR #166 guard), and emits the composer-rendered delivery
bundle (``trader.dual_judge_delivery.compose_delivery``).  Raw judge JSON is
never delivered; only pre-rendered strings leave this script.

Usage (orchestrator writes collected outputs to a JSON file, or pipes stdin)::

    python scripts/finalize_dual_judge.py \\
        --plan data/research-bench/judge-plan.json \\
        --inputs data/research-bench/judge-outputs-collected.json

Inputs file/stdin shape (list; one entry per spawned judge)::

    [
      {
        "case_id": "...",
        "judge_id": "judge-a",
        "output": {<raw judge JSON reply>},
        "provenance": {"session_key": "...", "run_id": "...", "model": "..."}
      }, ...
    ]

Output: delivery bundle JSON on stdout (compose_delivery shape) + SUMMARY
status lines on stderr.  Per-case failures (validation error, missing
judge, provenance/persistence error, missing case_hash) are best-effort:
recorded as error summaries, never abort the remaining cases, never crash
the sidecar run (eval FAIL != cron failure).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.dual_judge import (  # noqa: E402
    DualJudgeResult,
    extract_packet_digest,
    mark_case_completed,
    persist_adjudication,
    persist_judge_results,
    run_dual_judge_offline,
)
from trader.dual_judge_delivery import compose_delivery  # noqa: E402

# Issue #318: structured journal for evidence-id spelling drift.  The
# fail-closed rejection itself is UNCHANGED (per-case error, case stays
# retryable); this journal only adds post-hoc observability so drift
# incidents (e.g. playmakerstats -> playakerstats) can be counted without
# grepping stderr CASE-ERROR lines.
EVIDENCE_DRIFT_JOURNAL_NAME = "evidence-drift-journal.jsonl"
EVIDENCE_DRIFT_MAX_EDIT_DISTANCE = 2

# Issue #363: structured journal for judge-attributable finalize validation
# hard-rejections (e.g. #318 unknown evidence ID, #195 PACKET_RELAY_DIGEST_*).
# The fail-closed rejection itself is UNCHANGED (per-case error, case stays
# retryable); this journal lets respawn_missing_judges.py (same bounded retry
# budget) decide WHICH (case_id, judge_id) pairs to re-spawn even though the
# transcript exists on disk — previously such pairs were permanently stuck
# (planner missing=0 emit=0).  A successfully re-judged case gets a
# ``finalize-validation-resolved`` marker so the planner stops re-emitting.
FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME = "finalize-validation-errors.jsonl"
# Judge-attributable validation errors are prefixed "judge <judge_id>: " by
# trader.dual_judge.validate_judge_output.  Non-attributable errors
# (UNJUDGEABLE, structural gate, plan digest integrity, ...) are NOT judge
# faults and are never journaled — respawning cannot fix them.
_JUDGE_ERROR_RE = re.compile(r"^judge (\S+?): (.+)$")


def _journal_finalize_validation(
    bench_root: Path,
    plan_sha256: str,
    case_id: str,
    judge_ids: list[str],
    errors: tuple[str, ...] | list[str] | None = None,
) -> list[str]:
    """Append structured rejection/resolved records (Issue #363).

    ``errors`` given → one ``finalize-validation-rejected`` record per
    judge-attributable error line (deduped).  ``errors=None`` → one
    ``finalize-validation-resolved`` record per judge (case passed finalize
    and completed).  Best-effort observability ONLY: any exception is
    swallowed — journaling must never change the finalize verdict or crash
    the batch (same policy as the #318 drift journal).
    """
    records: list[str] = []
    try:
        journal_path = bench_root / FINALIZE_VALIDATION_ERRORS_JOURNAL_NAME
        seen: set[tuple[str, str, str, str]] = set()
        # Issue #363 / R1 P2-1: only journal a `resolved` marker when THIS
        # (plan_sha256, case_id, judge_id) already has a `rejected` record —
        # the planner only ever consumes resolved as a suppressor for a
        # prior rejected entry, so unconditional resolved writes are pure
        # journal noise (unbounded growth + O(n^2) re-reads).
        prior_rejected: set[tuple[str, str, str]] = set()
        if journal_path.exists():
            for line in journal_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    prior = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(prior, dict):
                    seen.add(
                        (
                            str(prior.get("case_id", "")),
                            str(prior.get("judge_id", "")),
                            str(prior.get("kind", "")),
                            str(prior.get("error", "")),
                        )
                    )
                    if prior.get("kind") == "finalize-validation-rejected":
                        prior_rejected.add(
                            (
                                str(prior.get("plan_sha256", "")),
                                str(prior.get("case_id", "")),
                                str(prior.get("judge_id", "")),
                            )
                        )
        import time

        def _append(kind: str, judge_id: str, error: str) -> None:
            key = (case_id, judge_id, kind, error)
            if key in seen:
                return
            record = {
                "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "issue": "363",
                "kind": kind,
                "plan_sha256": plan_sha256,
                "case_id": case_id,
                "judge_id": judge_id,
            }
            if error:
                record["error"] = error
            records.append(json.dumps(record, ensure_ascii=False))

        if errors:
            for err in errors:
                m = _JUDGE_ERROR_RE.match(str(err))
                if m and m.group(1) in judge_ids:
                    _append("finalize-validation-rejected", m.group(1), m.group(2))
        else:
            for jid in judge_ids:
                # R1 P2-1: emit resolved ONLY to cancel a prior rejected
                # record for this same (plan_sha256, case_id, judge_id).
                if (plan_sha256, case_id, jid) not in prior_rejected:
                    continue
                _append("finalize-validation-resolved", jid, "")
        if records:
            journal_path.parent.mkdir(parents=True, exist_ok=True)
            with journal_path.open("a", encoding="utf-8") as fh:
                for line in records:
                    fh.write(line + "\n")
    except Exception:  # observability only — never fail the batch
        return []
    return records


def _edit_distance_bounded(
    a: str, b: str, cap: int = EVIDENCE_DRIFT_MAX_EDIT_DISTANCE
) -> int:
    """Levenshtein distance, early-exit once it exceeds ``cap``.

    Returns ``cap + 1`` when the distance is above the cap.  Evidence ids
    are short strings, so the O(len*a*len*b) loop is fine here.
    """
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            cur.append(val)
            best = min(best, val)
        if best > cap:
            return cap + 1
        prev = cur
    return prev[-1] if prev[-1] <= cap else cap + 1


def _journal_evidence_drift(
    bench_root: Path,
    case_id: str,
    cutoff_at: str | None,
    case_entry: dict[str, Any],
    raw_outputs: list[Any],
    judge_ids: list[str],
) -> list[str]:
    """Append one structured JSONL record per drifted evidence id.

    Best-effort observability ONLY (Issue #318): any exception is swallowed
    — journaling must never change the finalize verdict or crash the batch.
    A drift record is emitted only for a reported id that is NOT in the
    valid packet set but sits within a small edit distance of one that is
    (i.e. looks like a typo, not an invention).
    """
    from trader.dual_judge import prepare_blind_packet

    records: list[str] = []
    try:
        # Issue #318 review P3-1: retryable cases re-run every night; without
        # dedup the journal would grow by the same drift records on each
        # retry.  Skip (case_id, judge_id, reported_id) triples already
        # journaled.
        journal_path = bench_root / EVIDENCE_DRIFT_JOURNAL_NAME
        seen: set[tuple[str, str, str]] = set()
        if journal_path.exists():
            for line in journal_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    prior = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(prior, dict):
                    seen.add(
                        (
                            str(prior.get("case_id", "")),
                            str(prior.get("judge_id", "")),
                            str(prior.get("reported_id", "")),
                        )
                    )
        effective_cutoff = (
            cutoff_at or case_entry.get("cutoff_at") or case_entry.get("researched_at")
        )
        if not effective_cutoff:
            return records
        blind = prepare_blind_packet(case_entry, cutoff_at=effective_cutoff)
        from trader.dual_judge import collect_valid_evidence_ids

        valid_ids = sorted(collect_valid_evidence_ids(blind))
        if not valid_ids:
            return records
        import time

        for judge_id, raw in zip(judge_ids, raw_outputs):
            if not isinstance(raw, dict):
                continue
            reported = raw.get("material_evidence_ids")
            if not isinstance(reported, list):
                continue
            for rid in reported:
                rid = str(rid)
                if rid in valid_ids:
                    continue
                for vid in valid_ids:
                    dist = _edit_distance_bounded(rid, vid)
                    if dist <= EVIDENCE_DRIFT_MAX_EDIT_DISTANCE:
                        if (case_id, judge_id, rid) not in seen:
                            record = {
                                "recorded_at": time.strftime(
                                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
                                ),
                                "issue": "318",
                                "kind": "evidence_id_spelling_drift",
                                "case_id": case_id,
                                "judge_id": judge_id,
                                "reported_id": rid,
                                "closest_valid_id": vid,
                                "edit_distance": dist,
                            }
                            records.append(
                                json.dumps(record, ensure_ascii=False)
                            )
                        break
        if records:
            journal_path.parent.mkdir(parents=True, exist_ok=True)
            with journal_path.open("a", encoding="utf-8") as fh:
                for line in records:
                    fh.write(line + "\n")
    except Exception:  # observability only — never fail the batch
        return []
    return records


def _mentions_evidence_ids(errors: tuple[str, ...] | list[str]) -> bool:
    """Issue #318 review P3-2: does any validation error concern evidence ids?

    Only evidence-id-related failures (e.g. ``material_evidence_ids contain
    unknown IDs``) justify recomputing the blind packet for drift journaling;
    unrelated failures (digest echo mismatch, structural errors, empty
    packet) are out of scope and must not trigger the recompute.
    """
    return any("evidence_id" in str(err) for err in errors)


def _load_inputs(path: Path | None) -> list[dict[str, Any]]:
    if path is not None:
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = json.loads(sys.stdin.read())
    if not isinstance(data, list):
        raise ValueError("judge inputs must be a JSON list")
    return data


def _plan_packet_digest(entry: dict[str, Any]) -> str:
    """Re-derive the expected packet digest from the plan entry (Issue #195).

    Extracts the digest line from EVERY spawn entry's ``blind_packet_md``
    (deterministic — same packet payload for both judges, so all spawn
    entries must agree).  Raises ``ValueError`` when any spawn entry has no
    well-formed digest line or when the entries disagree — including the
    empty-spawn edge case (fail-closed, never silently disable the relay
    verification).
    """
    digests: list[str] = []
    for spawn in entry.get("spawn", []):
        md = str(spawn.get("blind_packet_md", ""))
        digest = extract_packet_digest(md)
        if digest is None:
            # Malformed/absent digest line in any plan packet → fail-closed
            # on this case rather than silently skipping relay verification.
            raise ValueError(
                f"PLAN_PACKET_DIGEST_MISSING: plan entry for case "
                f"{entry.get('case_id')!r} has no well-formed packet digest "
                "line; re-run prepare_dual_judge to regenerate the plan"
            )
        digests.append(digest)
    if not digests:
        raise ValueError(
            f"PLAN_PACKET_DIGEST_MISSING: plan entry for case "
            f"{entry.get('case_id')!r} has an empty spawn list; refusing "
            "to disable relay verification (re-run prepare_dual_judge)"
        )
    if len(set(digests)) != 1:
        raise ValueError(
            f"PLAN_PACKET_DIGEST_INCONSISTENT: plan entry for case "
            f"{entry.get('case_id')!r} spawn entries carry different packet "
            f"digests ({digests}); re-run prepare_dual_judge"
        )
    return digests[0]


def finalize_from_plan(
    plan: dict[str, Any],
    judge_inputs: list[dict[str, Any]],
    *,
    bench_root: Path,
    cases: dict[str, dict[str, Any]],
    plan_sha256: str = "",
) -> tuple[dict[str, Any], list[DualJudgeResult], list[str]]:
    """Validate + adjudicate + persist + mark completed for every plan case.

    Reuses ``run_dual_judge_offline`` (validate + adjudicate + structural
    gate + a2 zero-evidence fail-closed), ``persist_judge_results``,
    ``persist_adjudication``, ``mark_case_completed`` (fail-closed without
    case_hash) and ``compose_delivery`` verbatim — no parallel logic fork.

    Returns (delivery_bundle, results, per_case_errors).
    """
    # R1 P3-5: an empty plan_sha256 silently no-ops the Issue #363 respawn
    # journaling (planner scope-matches on sha).  Keep the default for
    # backward compat, but warn loudly so a future call-site that forgets
    # the argument is observable instead of silently inert.
    if not plan_sha256:
        print(
            "WARNING: finalize_from_plan called without plan_sha256; "
            "Issue #363 validation-error journaling is inert for this run "
            "(respawn planner will not see finalize rejections)"
        )
    # Index collected outputs per case for deterministic lookup.
    by_case: dict[str, dict[str, dict[str, Any]]] = {}
    for item in judge_inputs:
        if not isinstance(item, dict):
            continue
        case_id = str(item.get("case_id", ""))
        judge_id = str(item.get("judge_id", ""))
        by_case.setdefault(case_id, {})[judge_id] = item

    results: list[DualJudgeResult] = []
    case_meta: dict[str, dict[str, Any]] = {}
    per_case_errors: list[str] = []

    for entry in plan.get("cases", []):
        case_id = entry["case_id"]
        template_version = entry["template_version"]
        judge_ids = list(entry.get("judge_ids", ["judge-a", "judge-b"]))
        collected = by_case.get(case_id, {})

        # Private case payload (review P1): comes from the private cases
        # file, NOT from the plan. Missing = prepare output incomplete/
        # stale → retryable per-case error (never crash the batch).
        case_entry = cases.get(case_id)
        if case_entry is None:
            results.append(
                DualJudgeResult(
                    case_id=case_id,
                    decisions=(),
                    silver=[],
                    review=[],
                    errors=(
                        "missing private case payload; re-run prepare_dual_judge",
                    ),
                )
            )
            per_case_errors.append(
                f"{case_id}: missing private case payload (re-run prepare)")
            continue

        # Issue #195 relay-chain verification: re-derive the expected packet
        # digest from the plan's blind_packet_md (deterministic, Python-owned)
        # and require both judges to echo it.  Checked BEFORE the missing-
        # judges gate: plan integrity errors dominate collection errors.  A
        # spliced/truncated relay is caught as PACKET_RELAY_DIGEST_* → case
        # stays retryable.
        try:
            expected_packet_digest = _plan_packet_digest(entry)
        except ValueError as exc:
            results.append(
                DualJudgeResult(
                    case_id=case_id,
                    decisions=(),
                    silver=[],
                    review=[],
                    errors=(str(exc),),
                )
            )
            per_case_errors.append(str(exc))
            continue

        # Missing judge outputs → error entry (keep retryable; never mark
        # completed).  No case_hash-less completion, no partial completion.
        missing = [jid for jid in judge_ids if jid not in collected]
        if missing:
            results.append(
                DualJudgeResult(
                    case_id=case_id,
                    decisions=(),
                    silver=[],
                    review=[],
                    errors=(
                        f"missing judge output(s) for {missing}; case left retryable",
                    ),
                )
            )
            per_case_errors.append(f"{case_id}: missing judge outputs {missing}")
            continue

        outputs = [collected[jid] for jid in judge_ids]
        # NOTE (review P2): provenance is orchestrator-attested — Python
        # cannot verify it against actual spawn session metadata by
        # architecture; the sidecar prompt pins "provenance 取自 spawn 的
        # session/run 元数据，非模型自报". persist_judge_results will
        # overwrite any judge-self-reported provenance with these values.
        provenance = {
            jid: (outputs[i].get("provenance") or {})
            for i, jid in enumerate(judge_ids)
        }
        raw_outputs = [outputs[i].get("output") for i in range(len(judge_ids))]

        # Canonical validate + adjudicate (incl. a2 zero-evidence gate and
        # structural gate) — authority stays in trader.dual_judge.
        result = run_dual_judge_offline(
            case_entry,
            raw_outputs[0],
            raw_outputs[1],
            judge_a_id=judge_ids[0],
            judge_b_id=judge_ids[1],
            cutoff_at=entry.get("cutoff_at"),
            expected_packet_digest=expected_packet_digest,
        )
        results.append(result)

        if result.errors:
            # Issue #363: journal judge-attributable validation hard-rejections
            # so the respawn planner (same bounded budget) can re-spawn pairs
            # whose transcripts exist but were content-refused.  Rejection
            # verdict itself is UNCHANGED; journaling is best-effort.
            _journal_finalize_validation(
                bench_root, plan_sha256, case_id, judge_ids,
                errors=result.errors,
            )

        # Delivery metadata (review P2): match/date suffix for silver and
        # human-review lines — populated best-effort from the private case
        # payload; absent fields degrade to no suffix (composer handles
        # empty case_meta).
        match_name = str(case_entry.get("match") or case_entry.get("match_name") or "").strip()
        match_date = str(case_entry.get("researched_at") or "")[:10]
        if match_name:
            case_meta[case_id] = {"match": match_name, "date": match_date}

        if not result.all_succeeded:
            per_case_errors.append(
                f"{case_id}: validation/adjudication error(s): "
                + "; ".join(result.errors)
            )
            # Issue #318: post-hoc drift observability.  The rejection is
            # unchanged (case stays retryable); only journaling is added.
            # Review P3-2: trigger only on evidence-id-related errors so
            # unrelated validation failures (digest echo, structural, ...)
            # do not recompute the blind packet every night.  Journaling
            # itself stays best-effort / fail-open.
            if _mentions_evidence_ids(result.errors):
                _journal_evidence_drift(
                    bench_root, case_id, entry.get("cutoff_at"), case_entry,
                    raw_outputs, judge_ids,
                )
            continue

        # Persistence (judge files with externally-bound provenance,
        # silver/review artifacts) — best-effort per case.
        try:
            persist_judge_results(
                case_id,
                result,
                output_dir=bench_root / "judges",
                template_version=template_version,
                provenance=provenance,
            )
            persist_adjudication(
                case_id,
                result,
                output_dir=bench_root,
                template_version=template_version,
            )
        except Exception as exc:  # best-effort: one case never kills the batch
            per_case_errors.append(f"{case_id}: persistence error: {exc}")
            continue

        # Completion marking — ONLY on full success AND with a case_hash
        # from the prepare plan.  mark_case_completed itself fail-closes
        # (raises) on a missing hash (issue #142 / PR #166 guard); we
        # surface that as a per-case error rather than completing.
        # Catch Exception (review P2): an OSError/json error writing
        # adjudication-state.json must not abort the whole batch either.
        try:
            mark_case_completed(
                case_id,
                template_version,
                result,
                case_hash=entry.get("case_hash"),
                state_path=bench_root / "adjudication-state.json",
            )
            # Issue #363: success marker — tells the respawn planner this
            # (plan, case, judge) family passed finalize; stop re-spawning.
            _journal_finalize_validation(
                bench_root, plan_sha256, case_id, judge_ids
            )
        except Exception as exc:  # best-effort per case
            per_case_errors.append(f"{case_id}: completion refused: {exc}")

    bundle = compose_delivery(results, case_meta, pending_review=0)
    return bundle, results, per_case_errors


def build_delivery_manifest(bundle: dict[str, Any]) -> dict[str, Any]:
    """Build the code-level delivery gate manifest (Issue #226, 2026-09-14).

    The composer bundle is the ONLY authorized source of Step 5b outbound
    messages.  2026-09-14 22:53 the orchestrator bypassed the prompt-level
    delivery contract and sent 4 raw judge JSONs straight to #evolve —
    ``assert_delivery_clean`` only guards the composer path, not ad-hoc
    ``message send``.  This manifest pins a sha256 fingerprint for every
    authorized message string; ``scripts/gate_delivery.py`` refuses any
    candidate whose fingerprint is not in this set.
    """
    authorized: list[dict[str, str]] = []
    sections = (
        "polymarket_aggregate",
        "evolve_silver_lines",
        "evolve_review_lines",
        "evolve_error_lines",
    )
    for kind in sections:
        raw = bundle.get(kind) or []
        # polymarket_aggregate is a single string in the bundle shape; the
        # line sections are lists. Normalize both to a list of strings.
        lines = [raw] if isinstance(raw, str) else list(raw)
        for i, text in enumerate(lines):
            normalized = str(text).replace("️", "")
            authorized.append({
                "kind": kind,
                "index": i,
                "sha256": hashlib.sha256(
                    str(text).encode("utf-8")
                ).hexdigest(),
                # FE0F-stripped digest: display-equivalence fallback for the
                # respawn path (2026-12-03 incident, see gate_delivery.py).
                "normalized_sha256": hashlib.sha256(
                    normalized.encode("utf-8")
                ).hexdigest(),
            })
    return {
        "manifest_version": "1",
        "note": (
            "Only fingerprint-matched strings may be sent for Step 5b "
            "delivery (gate_delivery.py enforces); raw judge JSON is "
            "never deliverable."
        ),
        "send_evolve": bool(bundle.get("send_evolve")),
        "authorized": authorized,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic Dual-Judge finalize: validate/adjudicate/persist/"
            "mark-completed + emit composer-rendered delivery bundle."
        )
    )
    parser.add_argument(
        "--plan", type=Path, required=True,
        help="Plan JSON produced by scripts/prepare_dual_judge.py",
    )
    parser.add_argument(
        "--inputs", type=Path, default=None,
        help="Collected judge outputs JSON file (default: stdin)",
    )
    parser.add_argument(
        "--cases", type=Path, default=None,
        help=(
            "Private cases JSON (default: <plan dir>/judge-cases-private.json; "
            "written by prepare_dual_judge, never referenced by the prompt)"
        ),
    )
    parser.add_argument(
        "--bench-root", type=Path,
        default=PROJECT_ROOT / "data" / "research-bench",
    )
    parser.add_argument(
        "--bundle-output", type=Path, default=None,
        help="Optional path to also write the delivery bundle JSON",
    )
    parser.add_argument(
        "--delivery-manifest", type=Path, default=None,
        help=(
            "Optional path to write the delivery-gate manifest JSON "
            "(Issue #226 code-level delivery gate; default: "
            "<plan dir>/delivery-manifest.json)"
        ),
    )
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    plan_sha256 = hashlib.sha256(args.plan.read_bytes()).hexdigest()
    cases_path = args.cases or args.plan.with_name("judge-cases-private.json")
    if not cases_path.exists():
        print(
            f"ERROR: private cases file not found: {cases_path}; "
            "re-run prepare_dual_judge first",
            file=sys.stderr,
        )
        return 2
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    if not isinstance(cases, dict):
        print("ERROR: private cases file must be a JSON object", file=sys.stderr)
        return 2
    try:
        judge_inputs = _load_inputs(args.inputs)
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: cannot parse judge inputs: {exc}", file=sys.stderr)
        return 2

    bundle, results, per_case_errors = finalize_from_plan(
        plan, judge_inputs, bench_root=args.bench_root, cases=cases,
        plan_sha256=plan_sha256,
    )

    if args.bundle_output:
        args.bundle_output.parent.mkdir(parents=True, exist_ok=True)
        args.bundle_output.write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # Issue #226 code-level delivery gate: fingerprint every authorized
    # outbound message so the orchestrator can be forced to verify each
    # candidate via scripts/gate_delivery.py BEFORE any message send.
    manifest_path = args.delivery_manifest or args.plan.with_name(
        "delivery-manifest.json"
    )
    manifest = build_delivery_manifest(bundle)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    # Review P2 (Issue #226): 0600 — the manifest is a gate authority;
    # tampering visibility matters even though a fully compromised
    # orchestrator could rewrite it (defense-in-depth, like the private
    # cases file).
    manifest_path.chmod(0o600)
    print(f"DELIVERY-MANIFEST: {manifest_path} ({len(manifest['authorized'])} authorized)", file=sys.stderr)

    # Delivery bundle on stdout — the ONLY thing the orchestrator relays to
    # Discord (pre-rendered strings; never raw judge JSON).
    print(json.dumps(bundle, ensure_ascii=False, indent=2))
    print(
        f"SUMMARY: processed={len(results)} "
        f"silver={sum(len(r.silver) for r in results)} "
        f"review={sum(len(r.review) for r in results)} "
        f"errors={sum(len(r.errors) for r in results) + len(per_case_errors)}",
        file=sys.stderr,
    )
    for err in per_case_errors:
        print(f"CASE-ERROR: {err}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
