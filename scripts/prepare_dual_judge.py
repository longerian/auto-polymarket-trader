#!/usr/bin/env python3
"""Deterministic Dual-Judge **prepare** adapter (Issue #142 P1-D, Step 5b).

Python owns ALL deterministic Step 5b mechanics — case discovery,
adjudication-state idempotency, blind-packet materialization/validation,
cutoff filtering — and emits a **deterministic judge task plan**.  The LLM
orchestrator's remaining duty is ONLY: spawn the two isolated judge
subagents per plan entry (attachments inline, b2 contract) and hand the
collected outputs to ``scripts/finalize_dual_judge.py``.

No judge spawn happens here.  No LLM calls.  Same DB + same state file →
byte-identical plan (no timestamps inside the plan JSON).

Usage::

    python scripts/prepare_dual_judge.py --db data/trader.db \\
        --plan data/research-bench/judge-plan.json

Plan shape (deterministic)::

    {
      "template_version": "1",
      "judge_ids": ["judge-a", "judge-b"],
      "agent_ids": {"judge-a": "polymarket-judge-a", "judge-b": "polymarket-judge-b"},
      "cases": [
        {
          "case_id": ..., "case_hash": ..., "template_version": ...,
          "cutoff_at": ...,
          "judge_ids": ["judge-a", "judge-b"],
          "evidence_ids": [...],
          "spawn": [
            {"judge_id": "judge-a", "agent_id": "polymarket-judge-a",
             "blind_packet_md": "<full format_blind_packet_for_prompt text>",
             "spawn_task_text": "<complete copy-paste-ready inline task message (Issue #218)>",
             "expected_output_path": "data/research-bench/judges/{case}_{judge}_v{tv}.json"},
            ... judge-b ...
          ],
          "case": {<canonical materialized case>}
        }, ...
      ],
      "unjudgeable": [{"case_id": ..., "reason": ...}, ...],
      "counts": {"ready": N, "unjudgeable": M}
    }

Exit codes: 0 normal (0 READY cases is a deterministic NOOP, not an error);
2 fail-closed adjudication-state error (same semantics as discovery).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.discover_judge_cases import (  # noqa: E402
    STATUS_PENDING,
    STATUS_UNJUDGEABLE,
    discover_pending_judge_cases,
)
from trader.dual_judge import (  # noqa: E402
    format_blind_packet_for_prompt,
    prepare_blind_packet,
    validate_blind_packet_md,
)

# Dedicated isolated judge agent ids (sidecar prompt Step 5b contract).
# NOTE (P3-2, #265 review): the ``polymarket-{judge_id}`` naming here is the
# upstream contract assumed by audit_spawn_vs_transcripts.py's fallback
# agent_id derivation (FALLBACK_AGENT_PREFIX). Keep in sync if this changes.
DEFAULT_AGENT_IDS = {"judge-a": "polymarket-judge-a", "judge-b": "polymarket-judge-b"}
DEFAULT_JUDGE_IDS = ("judge-a", "judge-b")
ATTACHMENT_NAME = "blind-packet.md"

# Issue #218 (2026-09-13 #evolve leak): OpenClaw sessions_spawn's
# ``attachments`` parameter materializes files on disk and injects PATH
# references into the spawned session — it does NOT inline content.  Judge
# agents' tools policy forbids read/exec, so an "attached" blind packet is
# structurally unreadable: the judge degenerates and its transcript leaks
# into delivery channels.  Blind packets must therefore travel ONLY as
# inline text in the spawn task message.  ``spawn_task_text`` below is the
# complete, copy-paste-ready task message; the orchestrator must relay it
# VERBATIM (no re-assembly, no summarization, no attachments parameter).
SPAWN_TASK_ROLE_PREAMBLE = """You are {judge_id} ({agent_id}), an isolated dual-judge sub-agent for the Polymarket daily-review eval sidecar (Issue #142 Step 5b).

Contract (mandatory):
- The complete Blind Research Packet is inlined BELOW in this message. It is your ONLY input. Do NOT try to read files, do NOT attempt any tool calls — your tools policy forbids read/exec; there is nothing on disk for you.
- Do NOT use any information not available at the packet's cutoff time. Do NOT search for or reference the final score, match result, or realized PnL.
- Base your judgment ONLY on the evidence quality, source reliability, and reasoning adequacy stated in the packet.
- Your ENTIRE response must be the output JSON described in the packet — no prose outside the JSON block.
- You must copy the packet's `**Packet Digest:**` value verbatim into the `packet_digest` field of your output JSON (finalize hard-verifies it; mismatch = case discarded).
- The `material_evidence_ids` in your output JSON must be copied
  CHARACTER-FOR-CHARACTER from the `evidence_id` fields in the packet above.
  Do NOT retype, abbreviate, spell-correct, translate, or invent evidence
  IDs — finalize hard-verifies each ID against the packet and rejects the
  whole case on any mismatch (Issue #318).
- NEVER truncate an evidence ID or insert `...` / `…` into it (Issue #432:
  mid-ID ellipsis truncation is hard-rejected). Evidence IDs are
  short codes such as `evidence-0` and `evidence-1` — copy each one whole
  from the evidence table; there is nothing to shorten.

--- BEGIN BLIND PACKET (inlined; relay verbatim) ---
"""

SPAWN_TASK_TAIL = """
--- END BLIND PACKET ---

Respond with the output JSON only. Your response must end with the `packet_digest` field echoing the value from the packet header above: {packet_digest}
"""


def build_spawn_task_text(
    *,
    judge_id: str,
    agent_id: str,
    blind_packet_md: str,
) -> str:
    """Build the complete, copy-paste-ready judge spawn task message.

    The blind packet travels fully inlined (Issue #218): no attachments
    parameter, no disk paths.  Deterministic pure function of its inputs.
    """
    from trader.dual_judge import extract_packet_digest

    digest = extract_packet_digest(blind_packet_md)
    if not digest:
        raise ValueError(
            "blind packet lacks '**Packet Digest:** sha256:<64-hex>' header; "
            "refusing to build spawn_task_text (fail-closed, Issue #218)"
        )
    return (
        SPAWN_TASK_ROLE_PREAMBLE.format(judge_id=judge_id, agent_id=agent_id)
        + blind_packet_md
        + SPAWN_TASK_TAIL.format(packet_digest=digest)
    )


def build_judge_task_plan(
    db_path: Path,
    bench_root: Path,
    *,
    template_version: str | None = None,
    completion_state_path: Path | None = None,
    bootstrap_state: bool = False,
    judge_ids: tuple[str, ...] = DEFAULT_JUDGE_IDS,
    agent_ids: dict[str, str] | None = None,
    max_batch: int | None = None,
) -> dict[str, Any]:
    """Build the deterministic judge task plan (pure discovery+materialization).

    Reuses ``discover_pending_judge_cases`` (the canonical authority for
    discovery + idempotency + cutoff classification) and
    ``trader.dual_judge.prepare_blind_packet`` /
    ``format_blind_packet_for_prompt`` verbatim — no parallel logic.
    """
    if agent_ids is None:
        agent_ids = dict(DEFAULT_AGENT_IDS)
    judges_dir = bench_root / "judges"

    discovered = discover_pending_judge_cases(
        db_path,
        judges_dir,
        template_version=template_version,
        required_judge_ids=judge_ids,
        completion_state_path=completion_state_path,
        fail_closed_on_state_error=not bootstrap_state,
        max_batch=max_batch,
    )

    ready_cases: list[dict[str, Any]] = []
    # Review P1 (#142): full materialized cases (incl. hindsight fields and
    # post-cutoff evidence) travel via a SEPARATE private file consumed by
    # finalize — never via the orchestrator-facing plan.
    private_cases: dict[str, dict[str, Any]] = {}
    unjudgeable: list[dict[str, Any]] = []
    for entry in discovered:
        if entry.get("status") == STATUS_UNJUDGEABLE:
            unjudgeable.append({
                "case_id": entry.get("case_id"),
                "reason": entry.get("reason"),
            })
            continue
        if entry.get("status") != STATUS_PENDING:
            continue

        case_id = entry["case_id"]
        cutoff_at = entry["cutoff_at"]
        case_version = entry["template_version"]

        # Materialize + validate the blind packet HERE (execution-side a2
        # gate): a plan entry may only carry a NON-EMPTY packet.  Cases
        # whose blind evidence collapses to zero are fail-closed
        # UNJUDGEABLE and never get a spawn entry.
        try:
            blind = prepare_blind_packet(entry, cutoff_at=cutoff_at)
        except ValueError as exc:
            unjudgeable.append({
                "case_id": case_id,
                "reason": f"UNJUDGEABLE_BLIND_PACKET_ERROR: {exc}",
            })
            continue
        if not blind.get("evidence"):
            unjudgeable.append({
                "case_id": case_id,
                "reason": (
                    "UNJUDGEABLE_ZERO_RETAINED_EVIDENCE: blind packet "
                    "evidence empty after cutoff filtering; refusing spawn"
                ),
            })
            continue

        evidence_ids = [
            str(item.get("evidence_id"))
            for item in blind["evidence"]
            if isinstance(item, dict) and item.get("evidence_id")
        ]

        spawn: list[dict[str, Any]] = []
        packet_corrupted = False
        for judge_id in judge_ids:
            blind_md = format_blind_packet_for_prompt(entry, cutoff_at, judge_id)
            if not blind_md or not blind_md.strip():
                raise RuntimeError(
                    f"prepare: empty blind packet text for {case_id}/{judge_id}; "
                    "refusing to emit spawn entry (fail-closed)"
                )
            # Structural integrity gate (2026-09-12 #evolve spam incident):
            # concatenated/truncated packets must never reach a judge —
            # judges fed garbage degenerate and leak transcripts into
            # delivery channels.  Fail-closed as UNJUDGEABLE, no spawn.
            try:
                validate_blind_packet_md(
                    blind_md,
                    case_id=case_id,
                    judge_id=judge_id,
                    cutoff_at=cutoff_at,
                )
            except ValueError as exc:
                unjudgeable.append({
                    "case_id": case_id,
                    "reason": f"UNJUDGEABLE_PACKET_INTEGRITY: {exc}",
                })
                packet_corrupted = True
                break
            spawn.append({
                "judge_id": judge_id,
                "agent_id": agent_ids.get(judge_id, judge_id),
                "blind_packet_md": blind_md,
                # Issue #218: the ONLY sanctioned delivery channel for the
                # blind packet — full inline text in the spawn task message.
                # The orchestrator must copy this VERBATIM as the task; the
                # attachments parameter is FORBIDDEN (it degrades to a
                # disk path reference judges cannot read).
                "spawn_task_text": build_spawn_task_text(
                    judge_id=judge_id,
                    agent_id=agent_ids.get(judge_id, judge_id),
                    blind_packet_md=blind_md,
                ),
                # Path is bench-root-relative so the plan stays identical
                # regardless of where the bench lives (determinism).
                "expected_output_path": (
                    f"judges/{case_id}_{judge_id}_v{case_version}.json"
                ),
            })

        if packet_corrupted:
            # Mutually exclusive with ready_cases: a corrupted packet case
            # must NEVER emit a (possibly half-populated) spawn list.
            continue

        ready_cases.append({
            "case_id": case_id,
            "case_hash": entry["case_hash"],
            "template_version": case_version,
            "cutoff_at": cutoff_at,
            "judge_ids": list(judge_ids),
            "evidence_ids": evidence_ids,
            "spawn": spawn,
        })
        private_cases[case_id] = entry

    plan = {
        "template_version": ready_cases[0]["template_version"]
        if ready_cases
        else (template_version or ""),
        "judge_ids": list(judge_ids),
        "agent_ids": {jid: agent_ids.get(jid, jid) for jid in judge_ids},
        "cases": ready_cases,
        "unjudgeable": unjudgeable,
        "counts": {"ready": len(ready_cases), "unjudgeable": len(unjudgeable)},
    }
    return plan, private_cases


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministic Dual-Judge prepare: discover cases, build blind "
            "packets, emit judge task plan (no spawn)."
        )
    )
    parser.add_argument("--db", type=Path, default=None, help="Path to trader.db")
    parser.add_argument(
        "--bench-root",
        type=Path,
        default=PROJECT_ROOT / "data" / "research-bench",
        help="Research bench root (judges/ silver/ review/ state live here)",
    )
    parser.add_argument(
        "--plan", type=Path, default=None,
        help="Output plan JSON file (default: <bench-root>/judge-plan.json)",
    )
    parser.add_argument("--template-version", type=str, default=None)
    parser.add_argument(
        "--completion-state", type=Path, default=None,
        help="Path to adjudication-state.json (default: <bench-root>/adjudication-state.json)",
    )
    parser.add_argument(
        "--bootstrap-state", action="store_true",
        help="Allow missing adjudication state (fresh install); corrupt always fails closed",
    )
    parser.add_argument("--max-batch", type=int, default=None)
    args = parser.parse_args()

    from trader.dbpaths import resolve_db_path

    db_path = resolve_db_path(args.db)
    if not db_path.exists():
        print(f"ERROR: DB not found: {db_path}", file=sys.stderr)
        return 1

    bench_root = args.bench_root
    plan_path = args.plan or (bench_root / "judge-plan.json")
    completion_state = args.completion_state or (
        bench_root / "adjudication-state.json"
    )

    from scripts.discover_judge_cases import AdjudicationStateError

    try:
        plan, private_cases = build_judge_task_plan(
            db_path,
            bench_root,
            template_version=args.template_version,
            completion_state_path=completion_state,
            bootstrap_state=args.bootstrap_state,
            max_batch=args.max_batch,
        )
    except AdjudicationStateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # Private cases file (review P1): full materialized cases including
    # hindsight/post-cutoff context — consumed ONLY by finalize_dual_judge,
    # never referenced by the orchestrator prompt. Restricted permissions.
    cases_path = plan_path.with_name("judge-cases-private.json")
    cases_path.write_text(
        json.dumps(private_cases, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    cases_path.chmod(0o600)
    print(f"CASES: {cases_path} (private; finalize-only)")
    # Human-readable status for the orchestrator's run summary (stdout only;
    # the plan itself contains no timestamps so it stays byte-deterministic).
    print(
        f"PREPARE: ready={plan['counts']['ready']} "
        f"unjudgeable={plan['counts']['unjudgeable']} -> {plan_path}"
    )
    if not plan["cases"]:
        print("NOOP: no READY judge cases (deterministic; not an error)")
    for u in plan["unjudgeable"]:
        print(f"UNJUDGEABLE: {u['case_id']}: {u['reason']}")
    print(
        f"SUMMARY: ready={plan['counts']['ready']} "
        f"unjudgeable={plan['counts']['unjudgeable']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
