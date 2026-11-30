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
import contextlib
import fcntl
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.discover_judge_cases import (  # noqa: E402
    MAX_BATCH_DEFAULT,
    STATUS_PENDING,
    STATUS_UNJUDGEABLE,
    _compute_case_hash,
    _variant_base,
    get_judge_template_version,
    discover_pending_judge_cases,
)
from trader.dual_judge import (  # noqa: E402
    format_blind_packet_for_prompt,
    prepare_blind_packet,
    validate_blind_packet_md,
)
from trader.judge_materialization import STATUS_READY, classify_case  # noqa: E402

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


# Issue #478 (case-identity stability): durable semantic-identity registry.
# A case's identity is its SEMANTIC key (variant base | market | cutoff),
# NOT its research_runs row id: the row id carries a ``-t24-<fingerprint>``
# suffix derived from the run's INPUT fingerprint (trader.daily
# ``_t24_input_fingerprint``), which drifts whenever the run's research
# artifacts are re-edited.  A drifting suffix minted a NEW case_id each
# night for the SAME (batch, subject, market, cutoff) case, orphaning the
# previous night's legally-collected judge transcripts and driving the
# #260 audit into an infinite MISMATCH + respawn loop.  The registry pins
# the FIRST-SEEN case_id + frozen materialized case per semantic key so
# repeated prepare passes are byte-stable; re-research siblings of an
# already-judged case are suppressed instead of re-spawned.
REGISTRY_NAME = "case-identity-registry.json"

# Issue #480 P3-1: registry schema version.  A registry written before
# this field existed is treated as legacy v1 and transparently migrated on
# the next write (WARN, never silent); a registry carrying a KNOWN-BUT-
# UNSUPPORTED (or unrecognized) version fails CLOSED — downgrading tools
# must never silently misread a future schema (that is the #478 lesson
# applied to the registry itself).
REGISTRY_SCHEMA_VERSION = 1


def _normalize_cutoff_key(cutoff_at: str) -> str:
    """Normalize a cutoff timestamp for use in a semantic registry key.

    Issue #480 P3-2: ``parse_cutoff`` emits full ISO precision including
    microseconds (``...12:06:15.781020+00:00``).  Two writes of the same
    semantic case with a cutoff parsed at different sub-second precision
    must NOT mint two identities, so the semantic KEY always drops the
    microsecond component.  Packet materialization / serialization is
    deliberately UNTOUCHED — changing the packet's cutoff string would
    re-hash every packet digest (#478 digest-drift lesson).  Unparsable
    values pass through unchanged (still deterministic).
    """
    raw = str(cutoff_at).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


# Judge transcript filename contract: ``{case_id}_{judge_id}_v{tv}.json``
# plus the legacy agent-id variant (see audit_spawn_vs_transcripts.py).
_TRANSCRIPT_NAME_RE = re.compile(
    r"^(?P<case>.+)_(?P<judge>judge-a|judge-b|polymarket-judge-a|"
    r"polymarket-judge-b)_v\d+\.json$"
)


def _canonical_frozen(entry: dict[str, Any]) -> dict[str, Any]:
    """Deep key-sorted copy of a materialized case (registry canonical form).

    The blind-packet digest is computed over ``json.dumps(blind)`` WITHOUT
    sort_keys, so dict ORDER changes the digest. Freezing through a
    canonical key-sorted round-trip makes the registry's stored payload and
    its in-memory first-pass form serialize identically — the pinned digest
    is byte-stable across the registry write/read round-trip (Issue #478).
    """
    return json.loads(json.dumps(entry, ensure_ascii=False, sort_keys=True))


def semantic_case_key(case_id: str, market_id: str, cutoff_at: str) -> str:
    """Stable identity for a judge case, immune to ``-t24-<hex>`` drift.

    Identity = batch+subject (the variant base of the case id) + market +
    cutoff (Issue #478 reconciliation contract: same batch + subject +
    market + cutoff ⟹ same case).  The cutoff component is microsecond-
    normalized (Issue #480 P3-2) so sub-second precision jitter cannot
    split one semantic case into two registry identities.
    """
    return (
        f"{_variant_base(case_id)}|{market_id}"
        f"|{_normalize_cutoff_key(cutoff_at)}"
    )


def _migrate_legacy_keys(registry: dict[str, Any]) -> dict[str, Any]:
    """Re-key legacy microsecond-precision semantic keys (Issue #480 P3-2).

    Registries written before cutoff normalization carry keys like
    ``base|m|2026-09-18T12:06:15.781020+00:00``; the same case now derives
    ``base|m|2026-09-18T12:06:15+00:00``.  Re-key in place (keeping the
    pinned payload byte-identical) so EXISTING pinned identities survive
    the upgrade — registry keys change, pinned case_ids and packet digests
    DO NOT (no digest drift).  Idempotent.
    """
    for key in sorted(registry):
        if key == "schema_version" or "|" not in key:
            continue
        base, _, cutoff = key.rpartition("|")
        normalized = f"{base}|{_normalize_cutoff_key(cutoff)}"
        if normalized == key:
            continue
        if normalized in registry:
            print(
                f"WARN registry-migrate: both {key!r} and {normalized!r} "
                "present; keeping the already-normalized entry and DROPPING "
                f"legacy entry with case_id "
                f"{registry[key].get('case_id')!r} (merge manually if the "
                "dropped one was judged; Issue #480)"
            )
            continue
        registry[normalized] = registry.pop(key)
        print(
            f"WARN registry-migrate: re-keyed {key!r} -> {normalized!r} "
            "(cutoff microsecond normalization, Issue #480 P3-2)"
        )
    return registry


def load_identity_registry(path: Path) -> dict[str, Any]:
    """Load the case-identity registry, failing CLOSED on corruption.

    An unparsable registry never silently restarts identity minting (that
    is exactly the #478 drift loop); it raises and prepare exits nonzero.

    Issue #480 P3-1 schema handling:
    - ``schema_version`` absent → legacy pre-v1 registry: treated as v1,
      WARNed, and transparently migrated (schema field + key normalization
      are added by the next write) — fail-closing here would break the
      nightly cron against every already-deployed registry.
    - ``schema_version`` present but != 1 → fail CLOSED (raise): this tool
      must never silently misread a schema a newer writer produced.
    """
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"case-identity registry corrupt: {path}: {exc} "
            "(fail-closed, Issue #478)"
        ) from exc
    if not isinstance(raw, dict):
        raise ValueError(
            f"case-identity registry root is not a JSON object: {path}"
        )
    schema = raw.get("schema_version")
    if schema is None:
        print(
            f"WARN: case-identity registry {path} lacks schema_version; "
            "treating as legacy v1 and migrating on next write "
            "(Issue #480 P3-1)"
        )
    elif schema != REGISTRY_SCHEMA_VERSION:
        raise ValueError(
            f"case-identity registry {path} has unsupported schema_version "
            f"{schema!r} (this tool supports "
            f"{REGISTRY_SCHEMA_VERSION!r}); refusing to run against an "
            "incompatible registry (fail-closed, Issue #480 P3-1)"
        )
    return _migrate_legacy_keys(raw)


_LOCK_STATE = threading.local()


def _lock_depth(lock_path: Path) -> int:
    return getattr(_LOCK_STATE, "depths", {}).get(lock_path, 0)


def _set_lock_depth(lock_path: Path, depth: int) -> None:
    depths = getattr(_LOCK_STATE, "depths", None)
    if depths is None:
        depths = {}
        _LOCK_STATE.depths = depths
    depths[lock_path] = depth


@contextlib.contextmanager
def registry_lock(registry_path: Path):
    """Exclusive advisory lock for registry read-modify-write cycles.

    Issue #480 P2-2: two concurrent prepares (cron + manual run) reading
    the registry, minting identities independently, and last-write-winning
    would silently drop the other's pin.  fcntl.flock on a sibling
    ``<name>.lock`` file serializes the whole read→build→write cycle.
    Re-entrant within one thread (thread-local depth counter): build_judge_task_plan
    holds it across its whole cycle and the inner write path re-enters
    instead of deadlocking against itself. Thread-locality (Issue #480
    review P3) means sibling threads take the real flock instead of
    silently bypassing it.
    """
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = registry_path.with_name(registry_path.name + ".lock")
    depth = _lock_depth(lock_path)
    if depth:
        _set_lock_depth(lock_path, depth + 1)
        try:
            yield
        finally:
            _set_lock_depth(lock_path, _lock_depth(lock_path) - 1)
        return
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        _set_lock_depth(lock_path, 1)
        try:
            yield
        finally:
            _set_lock_depth(lock_path, 0)
    finally:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def _serialize_registry(registry: dict[str, Any]) -> str:
    out = dict(registry)
    out.setdefault("schema_version", REGISTRY_SCHEMA_VERSION)
    return json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _write_identity_registry_unlocked(
    path: Path, registry: dict[str, Any]
) -> bool:
    """Atomic registry persist; True iff bytes changed and were written.

    Issue #480 P2-2 hardening:
    - tempfile.mkstemp UNIQUE temp name in the SAME directory (a fixed
      ``.tmp`` suffix let two concurrent writers clobber each other's
      partial file) + os.replace atomic swap;
    - byte-compare against the current file: an unchanged registry is
      never rewritten (stable mtime, no gratuitous churn).
    Caller must hold registry_lock.
    """
    payload = _serialize_registry(registry)
    if path.is_file() and path.read_text(encoding="utf-8") == payload:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return True


def write_identity_registry(path: Path, registry: dict[str, Any]) -> None:
    """Atomically persist the registry (sorted keys → byte-deterministic)."""
    with registry_lock(path):
        _write_identity_registry_unlocked(path, registry)


def judged_transcript_families(judges_dir: Path) -> dict[str, set[str]]:
    """Map case_id → set of judge ids with a transcript on disk."""
    families: dict[str, set[str]] = {}
    if not judges_dir.is_dir():
        return families
    for p in sorted(judges_dir.iterdir()):
        if not p.is_file():
            continue
        m = _TRANSCRIPT_NAME_RE.match(p.name)
        if m:
            families.setdefault(m.group("case"), set()).add(m.group("judge"))
    return families


def _is_fully_judged(judges: set[str]) -> bool:
    """Both seats (judge-a AND judge-b, any naming variant) covered."""
    return bool({"judge-a", "polymarket-judge-a"} & judges) and bool(
        {"judge-b", "polymarket-judge-b"} & judges
    )


def _materialize_research_row(
    db_path: Path, case_id: str, template_version: str
) -> dict[str, Any] | None:
    """Re-materialize ONE research_runs row into the canonical case shape.

    Mirrors discover_pending_judge_cases' row → canonical-entry logic
    verbatim (classify_case + top-level merge) so a pinned sibling's frozen
    case is byte-identical to what discovery would have produced.
    Returns None when the row is missing or not READY (fail-closed: an
    unknown sibling never pins).
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT id, market_id, phase, created_at, assessment_json "
            "FROM research_runs WHERE id = ?",
            (case_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    try:
        assessment = json.loads(str(row["assessment_json"]))
    except json.JSONDecodeError:
        return None
    classification = classify_case({
        "case_id": case_id,
        "market_id": str(row["market_id"]),
        "phase": str(row["phase"]),
        "cutoff_at": assessment.get("cutoff_at") or assessment.get("researched_at"),
        "research": assessment,
    })
    if classification["status"] != STATUS_READY:
        return None
    cutoff_at = classification["cutoff_at"]
    entry = dict(classification["case"])
    entry.update({
        "case_id": case_id,
        "market_id": str(row["market_id"]),
        "phase": str(row["phase"]),
        "created_at": str(row["created_at"]),
        "cutoff_at": cutoff_at,
        "case_hash": _compute_case_hash(
            case_id, str(row["market_id"]), str(row["phase"]), cutoff_at,
            str(row["assessment_json"]),
        ),
        "template_version": template_version,
        "status": STATUS_PENDING,
    })
    return entry


def _judged_sibling_for(
    db_path: Path,
    entry: dict[str, Any],
    families: dict[str, set[str]],
    template_version: str,
) -> dict[str, Any] | None:
    """#478 reconciliation match: a fully-judged sibling of the same case.

    A sibling counts ONLY when it shares the variant base (batch+subject)
    AND its re-materialized row matches market_id + cutoff_at exactly
    (semantic-equality contract). Anything less is NOT the same case —
    fail-closed, no fuzzy match.
    """
    base = _variant_base(str(entry["case_id"]))
    for sibling_id, judges in sorted(families.items()):
        if sibling_id == entry["case_id"] or _variant_base(sibling_id) != base:
            continue
        if not _is_fully_judged(judges):
            continue
        materialized = _materialize_research_row(
            db_path, sibling_id, template_version
        )
        if materialized is None:
            continue
        if (
            materialized["market_id"] == entry["market_id"]
            and materialized["cutoff_at"] == entry["cutoff_at"]
        ):
            return materialized
    return None


_HASH_EXCLUDE = frozenset(
    {
        # discovery/materialization-added identity + bookkeeping keys — NOT
        # research content. ``case_hash`` itself must be excluded (it embeds
        # the drifting case_id); ``created_at`` differs per sibling row;
        # ``id`` is setdefault-ed to the case_id by materialize_case.
        "case_id", "id", "market_id", "phase", "created_at",
        "cutoff_at", "case_hash", "template_version", "status",
        "research",
    }
)


def _variant_insensitive_case_hash(payload: dict[str, Any]) -> str:
    """Content hash with the drifting ``-t24-<hex>`` id component stripped.

    Issue #480 P3-4: ``case_hash`` includes the case_id verbatim, so a
    re-researched sibling row with byte-identical content still hashes
    differently (only the fingerprint suffix differs) and fired the
    FROZEN-DIVERGENCE WARN every single night — pure noise.  Recomputing
    the hash over the variant-stripped id (via the same ``_variant_base``
    logic the semantic key uses) and the pure research CONTENT (all
    identity/bookkeeping keys excluded) leaves only REAL content
    divergence (research JSON) able to trip the WARN.
    """
    research = payload.get("research")
    if not isinstance(research, dict):
        research = payload
    content = {k: v for k, v in research.items() if k not in _HASH_EXCLUDE}
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True)
    return _compute_case_hash(
        _variant_base(str(payload.get("case_id", ""))),
        str(payload.get("market_id", "")),
        str(payload.get("phase", "")),
        _normalize_cutoff_key(str(payload.get("cutoff_at", ""))),
        canonical,
    )


def _append_reconcile_events(
    journal_path: Path | None,
    records: list[dict[str, Any]],
) -> None:
    """Idempotently journal reconciliation decisions (#478 operator trail)."""
    if journal_path is None or not records:
        return
    from scripts.respawn_missing_judges import (  # noqa: E402 (lazy: no cycle)
        _has_event,
        append_event,
        load_journal,
    )

    events = load_journal(journal_path)
    for rec in records:
        if _has_event(events, rec["key"], rec["event"]):
            continue
        append_event(journal_path, rec)
        events.append(rec)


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


# ---------------------------------------------------------------------------
# Issue #590: fail-closed plan validation + atomic write.
# A degenerate plan (empty template_version / counts.ready != len(cases))
# must NEVER reach judge-plan.json: a 0-case plan overwrites a good one and
# judge production silently idles night after night (9/18 outage).
# ---------------------------------------------------------------------------


class PlanValidationError(ValueError):
    """Plan failed the fail-closed pre-write checks (Issue #590)."""


def validate_judge_plan(plan: dict[str, Any]) -> None:
    """Issue #590 P1-a: validate a built plan BEFORE it hits disk.

    Checks:
      * ``template_version`` is a non-empty string (a degenerate build
        yields "" when no READY case pinned one);
      * ``counts.ready == len(cases)``;
      * every case entry carries a non-empty case_id, case_hash,
        template_version, and a NON-EMPTY spawn list whose entries carry
        spawn_task_text + expected_output_path (a2 gate).

    Raises PlanValidationError on any violation (fail-closed: the caller
    must NOT overwrite the existing plan file).
    """
    tv = plan.get("template_version")
    if not isinstance(tv, str) or not tv.strip():
        raise PlanValidationError(
            "judge plan template_version is empty/invalid: "
            f"{tv!r} (Issue #590 fail-closed; refusing to write plan)"
        )
    counts = plan.get("counts") or {}
    ready = counts.get("ready")
    cases = plan.get("cases")
    if not isinstance(cases, list):
        raise PlanValidationError(
            f"judge plan cases is not a list: {type(cases).__name__}"
        )
    if ready != len(cases):
        raise PlanValidationError(
            f"judge plan counts.ready={ready!r} != len(cases)={len(cases)} "
            "(Issue #590 fail-closed; refusing to write plan)"
        )
    for case in cases:
        if not isinstance(case, dict) or not case.get("case_id"):
            raise PlanValidationError(
                "judge plan case entry lacks case_id (Issue #590 fail-closed)"
            )
        if not case.get("case_hash"):
            raise PlanValidationError(
                f"judge plan case {case.get('case_id')!r} lacks case_hash "
                "(Issue #590 fail-closed)"
            )
        if not case.get("template_version"):
            raise PlanValidationError(
                f"judge plan case {case.get('case_id')!r} lacks "
                "template_version (Issue #590 fail-closed)"
            )
        spawn = case.get("spawn")
        if not isinstance(spawn, list) or not spawn:
            raise PlanValidationError(
                f"judge plan case {case.get('case_id')!r} has an empty "
                "spawn list (Issue #590 fail-closed)"
            )
        for sp in spawn:
            if not isinstance(sp, dict):
                raise PlanValidationError(
                    f"judge plan case {case.get('case_id')!r} spawn entry "
                    "is not an object (Issue #590 fail-closed)"
                )
            if not sp.get("spawn_task_text") or not sp.get("expected_output_path"):
                raise PlanValidationError(
                    f"judge plan case {case.get('case_id')!r} spawn entry "
                    "lacks spawn_task_text/expected_output_path "
                    "(Issue #590 fail-closed)"
                )


def write_plan_atomic(plan_path: Path, plan: dict[str, Any]) -> None:
    """Issue #590 P1-b: atomic plan write (temp file + rename).

    A crash or partial write mid-``write_text`` can leave a truncated or
    empty plan on disk; consumers would then read a corrupt file with no
    way to distinguish it from a real NOOP. Writing to a sibling temp
    file and ``os.replace``-ing it into place makes the on-disk plan
    always either the previous complete file or the new complete one.
    """
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        dir=str(plan_path.parent), prefix=plan_path.name + ".tmp-"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, plan_path)
        # Issue #590 review P3-1: fsync the parent directory so the rename
        # itself is durable (file fsync alone does not persist the dirent).
        with contextlib.suppress(OSError):
            dir_fd = os.open(str(plan_path.parent), os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise

def _load_reported_unjudgeable_ids(report_path: Path) -> set[str]:
    """Issue #593 P2: load the durable discovery report's terminal
    unjudgeable case_ids for plan-side dedup.

    The plan-layer distinction only matters when the nightly cron path is
    used; the report is written by ``scripts/discover_judge_cases.py``
    (deterministic: same input → same output, so comparing case_ids is
    stable). A missing/corrupt report simply disables dedup for the run
    (plan lists all unjudgeable entries, exactly the pre-#593 behaviour)
    — never a hard failure for a reporting-side optimization.
    """
    try:
        raw = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if not isinstance(raw, list):
        return set()
    return {
        str(item.get("case_id"))
        for item in raw
        if isinstance(item, dict) and item.get("case_id")
    }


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
    registry_path: Path | None = None,
    reconcile: bool = False,
    dry_run: bool = False,
):
    """Build the deterministic judge task plan (pure discovery+materialization).

    Reuses ``discover_pending_judge_cases`` (the canonical authority for
    discovery + idempotency + cutoff classification) and
    ``trader.dual_judge.prepare_blind_packet`` /
    ``format_blind_packet_for_prompt`` verbatim — no parallel logic.

    Issue #480 P2-2: the whole registry read-modify-write cycle holds the
    exclusive registry lock, so concurrent prepare invocations cannot
    mint independent identities and last-write-win (dry-run skips the
    lock entirely — it writes nothing, not even the .lock file).
    """
    if dry_run:
        return _build_plan_inner(
            db_path,
            bench_root,
            template_version=template_version,
            completion_state_path=completion_state_path,
            bootstrap_state=bootstrap_state,
            judge_ids=judge_ids,
            agent_ids=agent_ids,
            max_batch=max_batch,
            registry_path=registry_path,
            reconcile=reconcile,
            dry_run=True,
        )
    registry_file = registry_path or (bench_root / REGISTRY_NAME)
    # Read-only/nonexistent bench (tests, dry inspection): the write step
    # below is skipped when the parent dir does not exist, so taking the
    # lock (which would CREATE the dir + .lock file) is unnecessary.
    lock_cm = (
        registry_lock(registry_file)
        if registry_file.parent.is_dir()
        else contextlib.nullcontext()
    )
    with lock_cm:
        return _build_plan_inner(
            db_path,
            bench_root,
            template_version=template_version,
            completion_state_path=completion_state_path,
            bootstrap_state=bootstrap_state,
            judge_ids=judge_ids,
            agent_ids=agent_ids,
            max_batch=max_batch,
            registry_path=registry_path,
            reconcile=reconcile,
            dry_run=False,
        )


def _build_plan_inner(
    db_path: Path,
    bench_root: Path,
    *,
    template_version: str | None = None,
    completion_state_path: Path | None = None,
    bootstrap_state: bool = False,
    judge_ids: tuple[str, ...] = DEFAULT_JUDGE_IDS,
    agent_ids: dict[str, str] | None = None,
    max_batch: int | None = None,
    registry_path: Path | None = None,
    reconcile: bool = False,
    dry_run: bool = False,
):
    if agent_ids is None:
        agent_ids = dict(DEFAULT_AGENT_IDS)
    judges_dir = bench_root / "judges"

    # Issue #478: semantic-identity pinning. Load (fail-closed) the durable
    # registry and pre-scan transcript families once for reconciliation.
    registry_file = registry_path or (bench_root / REGISTRY_NAME)
    registry = load_identity_registry(registry_file)
    transcript_families = judged_transcript_families(judges_dir)

    # Issue #593: the batch budget must count only cases that SURVIVE
    # the registry suppression loop below (i.e. actual spawn entries),
    # not raw discovery rows. Discovery's own max_batch truncates the
    # PENDING queue BEFORE the #478 identity layer sees them, so a nightly
    # budget of N could be eaten entirely by drifting sibling rows that
    # the plan then suppresses — ready=0 forever (judge dispatch stall
    # since 2026-09-20). So: fetch the full (hard-capped) PENDING queue
    # from discovery and apply max_batch to the post-suppression ready
    # list, where "batch" == actual spawn count, its documented meaning.
    discovered = discover_pending_judge_cases(
        db_path,
        judges_dir,
        template_version=template_version,
        required_judge_ids=judge_ids,
        completion_state_path=completion_state_path,
        fail_closed_on_state_error=not bootstrap_state,
        max_batch=None,
    )

    ready_cases: list[dict[str, Any]] = []
    # Review P1 (#142): full materialized cases (incl. hindsight fields and
    # post-cutoff evidence) travel via a SEPARATE private file consumed by
    # finalize — never via the orchestrator-facing plan.
    private_cases: dict[str, dict[str, Any]] = {}
    unjudgeable: list[dict[str, Any]] = []
    # Issue #593 P2: discovery-level UNJUDGEABLE classifications are
    # terminal (deterministic function of immutable history: pre-cutoff
    # evidence cannot appear retroactively). Re-listing all 46 legacy
    # entries in every nightly plan bloats the file for zero information;
    # deduplicate against the durable unjudgeable report below and surface
    # only the delta (newly-unjudgeable) plus a deferred counter.
    unjudgeable_report_path = bench_root / "unjudgeable-cases.json"
    previously_reported_unjudgeable = _load_reported_unjudgeable_ids(
        unjudgeable_report_path
    )
    unjudgeable_terminal: list[dict[str, Any]] = []
    # Issue #478 bookkeeping: identity decisions surfaced in the plan and
    # the reconcile report / journal trail.
    identity_pinned: list[dict[str, str]] = []
    identity_suppressed: list[dict[str, str]] = []
    reconcile_records: list[dict[str, Any]] = []
    seen_case_ids: set[str] = set()
    # Issue #593: clamp the batch budget the same way discovery does
    # (negative/None/oversized → hard cap), then apply it to the
    # post-suppression ready list (see comment at the discovery call).
    effective_batch = (
        MAX_BATCH_DEFAULT
        if max_batch is None or max_batch > MAX_BATCH_DEFAULT
        else (max_batch if max_batch > 0 else 0)
    )
    for entry in discovered:
        if entry.get("status") == STATUS_UNJUDGEABLE:
            # Issue #593 P2: split terminal (previously reported) legacy
            # entries out of the nightly plan list — report-only, never a
            # spawn candidate. The counts stay consistent: unjudgeable
            # counts NEW (delta) entries only, unjudgeable_deferred carries
            # the suppressed terminal remainder.
            record = {
                "case_id": entry.get("case_id"),
                "reason": entry.get("reason"),
            }
            if entry.get("case_id") in previously_reported_unjudgeable:
                unjudgeable_terminal.append(record)
                continue
            unjudgeable.append(record)
            continue
        if entry.get("status") != STATUS_PENDING:
            continue

        # ------------------------------------------------------------
        # Issue #478: pin case identity to the semantic registry BEFORE any
        # packet materialization, so case_id + packet digest are stable
        # across nights even when research_runs mints a fresh
        # ``-t24-<fingerprint>`` sibling row for the same case.
        # ------------------------------------------------------------
        semantic_key = semantic_case_key(
            str(entry["case_id"]),
            str(entry.get("market_id", "")),
            str(entry.get("cutoff_at", "")),
        )
        reg = registry.get(semantic_key)
        if reg is None:
            # First sight of this semantic key. Before minting a new
            # identity, check for an already-judged sibling (reconciliation:
            # same variant base + market + cutoff with both transcripts on
            # disk). A judged sibling closes the case family — register it
            # as the pinned (judged) identity and suppress re-spawning.
            own_judges = transcript_families.get(str(entry["case_id"]), set())
            judged_mat = (
                dict(entry)
                if _is_fully_judged(own_judges)
                else _judged_sibling_for(
                    db_path, entry, transcript_families,
                    entry.get("template_version") or "1",
                )
            )
            if judged_mat is not None:
                registry[semantic_key] = {
                    "case_id": str(judged_mat["case_id"]),
                    "case_hash": judged_mat.get("case_hash"),
                    "market_id": str(judged_mat["market_id"]),
                    "cutoff_at": str(judged_mat["cutoff_at"]),
                    "judged": True,
                    "case": _canonical_frozen(judged_mat),
                }
                reg = registry[semantic_key]
            else:
                # Genuinely new case: mint + freeze the identity.
                registry[semantic_key] = {
                    "case_id": str(entry["case_id"]),
                    "case_hash": entry.get("case_hash"),
                    "market_id": str(entry.get("market_id", "")),
                    "cutoff_at": str(entry.get("cutoff_at", "")),
                    "judged": False,
                    "case": _canonical_frozen(entry),
                }
                reg = registry[semantic_key]

        if reg.get("judged"):
            # Already judged under the pinned identity — a drifting sibling
            # row must NEVER re-enter the spawn plan (#478 loop breaker).
            identity_suppressed.append({
                "semantic_key": semantic_key,
                "case_id": str(reg.get("case_id")),
                "superseded_case_id": str(entry["case_id"]),
            })
            reconcile_records.append({
                "key": semantic_key,
                "event": "reconciled-suppressed",
                "semantic_key": semantic_key,
                "case_id": str(reg.get("case_id")),
                "superseded_case_id": str(entry["case_id"]),
            })
            continue

        pinned_id = str(reg.get("case_id"))
        if pinned_id in seen_case_ids:
            # Duplicate sibling of an already-pinned pending case in this
            # same pass — one spawn entry per semantic case, not per row.
            identity_suppressed.append({
                "semantic_key": semantic_key,
                "case_id": pinned_id,
                "superseded_case_id": str(entry["case_id"]),
            })
            continue
        seen_case_ids.add(pinned_id)

        frozen_case = reg.get("case")
        if not isinstance(frozen_case, dict):
            raise ValueError(
                f"case-identity registry entry for {semantic_key!r} lacks a "
                "frozen case payload (fail-closed, Issue #478)"
            )
        if (
            str(reg.get("market_id")) != str(entry.get("market_id", ""))
            or _normalize_cutoff_key(str(reg.get("cutoff_at")))
            != _normalize_cutoff_key(str(entry.get("cutoff_at", "")))
        ):
            # Semantic components disagree with the registry — this must be
            # impossible (they are part of the key); fail loud, never pin.
            raise ValueError(
                f"case-identity registry key mismatch for {semantic_key!r}: "
                f"registry ({reg.get('market_id')!r}, {reg.get('cutoff_at')!r}) "
                f"vs silver row ({entry['market_id']!r}, {entry['cutoff_at']!r}) "
                "(fail-closed, Issue #478)"
            )
        if str(entry.get("case_hash")) != str(reg.get("case_hash")):
            # Frozen content diverges from tonight's silver re-research:
            # keep the frozen identity (stability wins, #478) but surface
            # the divergence explicitly — never silently overwrite.
            # Issue #480 P3-4: compare with the drifting ``-t24-<hex>`` id
            # component stripped first; a sibling whose ONLY difference is
            # the fingerprint suffix (byte-identical research) is NOT a
            # divergence and must not re-WARN every night.
            if _variant_insensitive_case_hash(entry) != _variant_insensitive_case_hash(
                frozen_case
            ):
                print(
                    f"WARN FROZEN-DIVERGENCE: {semantic_key} silver row "
                    f"{entry['case_id']} hash {entry.get('case_hash')} != frozen "
                    f"{pinned_id} hash {reg.get('case_hash')}; keeping frozen "
                    "packet (Issue #478)"
                )
        if str(entry["case_id"]) != pinned_id:
            identity_pinned.append({
                "semantic_key": semantic_key,
                "case_id": pinned_id,
                "superseded_case_id": str(entry["case_id"]),
            })
            reconcile_records.append({
                "key": semantic_key,
                "event": "reconciled-pinned",
                "semantic_key": semantic_key,
                "case_id": pinned_id,
                "superseded_case_id": str(entry["case_id"]),
            })
        # Swap in the frozen materialized case: packets (and therefore
        # packet digests) are generated from the pinned content only.
        entry = dict(frozen_case)

        case_id = pinned_id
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

        if len(ready_cases) >= effective_batch:
            # Issue #593: budget reached (0 = queue nothing) — stop MATERIALIZING new spawn
            # entries but keep iterating so already-judged siblings still
            # get their identity_suppressed bookkeeping (the plan report
            # stays accurate even when the budget is fully consumed).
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
        # Issue #590: an empty-READY plan must still carry the REAL
        # template_version (from the template file / discovery), never ""
        # — the 2026-11-29 bad archive (cases=0 + template_version="") was
        # produced by a legitimate empty-READY run: ready_cases was empty so
        # the else-branch fell back to (template_version or "") and
        # build_judge_task_plan default is None, so the plan carried "".
        "template_version": ready_cases[0]["template_version"]
        if ready_cases
        else (template_version or get_judge_template_version()),
        "judge_ids": list(judge_ids),
        "agent_ids": {jid: agent_ids.get(jid, jid) for jid in judge_ids},
        "cases": ready_cases,
        "unjudgeable": unjudgeable,
        "counts": {"ready": len(ready_cases), "unjudgeable": len(unjudgeable)},
        # Issue #593 P2: terminal unjudgeable entries already reported by
        # discovery (they pre-date the batch and can never flip back to
        # READY — pre-cutoff evidence is immutable history) are excluded
        # from the nightly plan list; only the delta travels. Additive:
        # consumers ignore unknown fields.
        "unjudgeable_deferred": len(unjudgeable_terminal),
        # Issue #478: identity decisions (additive; consumers ignore
        # unknown fields — audit/collect read only cases/spawn/counts).
        "identity_pinned": identity_pinned,
        "identity_suppressed": identity_suppressed,
    }

    if not dry_run and registry_file.parent.is_dir():
        # (bench root missing → let the caller's plan write surface the
        # error; build itself stays filesystem-clean for read-only benches)
        write_identity_registry(registry_file, registry)
        # Issue #593 P2: persist the FULL unjudgeable report (delta +
        # terminal) so the plan-side dedup is self-sustaining — the
        # nightly cron path is prepare_dual_judge (not discovery's CLI
        # writer), so without this the same terminal entries would be
        # re-listed as "new" every night forever. Same file, same shape
        # as discovery's report (id/reason rows, research stripped).
        unjudgeable_report_records = [
            {"case_id": rec.get("case_id"), "reason": rec.get("reason")}
            for rec in (unjudgeable + unjudgeable_terminal)
        ]
        write_plan_atomic(
            unjudgeable_report_path,
            unjudgeable_report_records,
        )
    if reconcile:
        journal_file = bench_root / "respawn-journal.jsonl"
        if not dry_run:
            _append_reconcile_events(journal_file, reconcile_records)
        for rec in reconcile_records:
            print(
                f"RECONCILE: {rec['event']} semantic_key={rec['semantic_key']} "
                f"case_id={rec['case_id']} "
                f"superseded={rec['superseded_case_id']}"
            )
    return plan, private_cases


def reset_identity(
    registry_path: Path,
    journal_path: Path,
    target: str,
    *,
    confirmed: bool = False,
) -> int:
    """Escape hatch: drop pinned/judged identity records (Issue #480 P2-1).

    Removes the registry entry for one semantic key (or, with ``all``,
    every semantic entry — the ``schema_version`` field is preserved) so a
    ``template_version`` upgrade or an intentional re-judge can mint a
    fresh identity instead of being pinned to the frozen one forever.

    Semantics / exit codes (explicit and stable):
    - 0  — success (including "nothing to remove": fully idempotent — a
      re-run never duplicates journal events or rewrites an unchanged
      registry; an absent single key is reported as NOTE, not an error);
    - 1  — refused: ``all`` without ``confirmed`` (misfire guard);
    - 2  — fail-closed: corrupt/incompatible registry (see
      load_identity_registry).

    Every actual deletion journals an ``identity-reset`` event to the
    respawn journal (operator audit trail, same append_event idempotence
    contract as the reconcile events).
    """
    # Corrupt/unsupported-schema registry raises ValueError → caller (CLI
    # main) maps it to exit 2 (fail-closed).
    with registry_lock(registry_path):
        registry = load_identity_registry(registry_path)
        semantic_keys = [k for k in registry if k != "schema_version"]
        if target == "all":
            if not confirmed:
                print(
                    "ERROR: --reset-identity all requires --yes "
                    "(destructive: drops EVERY pinned identity; Issue "
                    "#480 P2-1)",
                    file=sys.stderr,
                )
                return 1
            victims = semantic_keys
        else:
            key = target
            if key not in registry:
                # Accept legacy microsecond-precision key spellings too.
                base, _, cutoff = key.rpartition("|")
                legacy = f"{base}|{cutoff}"
                normalized = f"{base}|{_normalize_cutoff_key(cutoff)}"
                key = next(
                    (k for k in (legacy, normalized) if k in registry),
                    target,
                )
            if key not in registry:
                print(
                    f"NOTE: semantic key not present (already reset or "
                    f"never pinned): {target}"
                )
                return 0
            victims = [key]
        removed: list[dict[str, Any]] = []
        for key in victims:
            entry = registry.pop(key)
            if entry.get("judged"):
                # Issue #480 review P2: resetting a judged identity does
                # NOT mint a fresh one while the transcripts stay on disk —
                # the next prepare re-pins the judged family via
                # _judged_sibling_for.  Say so loudly instead of silently
                # no-op'ing the operator's escape hatch.
                print(
                    f"WARN: resetting JUDGED identity {key!r} "
                    f"(case_id {entry.get('case_id')!r}); the on-disk "
                    "transcripts will re-pin this family on the next "
                    "prepare — archive/remove the matching judges/ "
                    "transcript files first if you truly want a fresh "
                    "identity (Issue #480)"
                )
            removed.append({
                "key": "identity-reset",
                "event": "identity-reset",
                "semantic_key": key,
                "case_id": entry.get("case_id"),
                "ts": datetime.now(timezone.utc).isoformat(),
            })
        if removed:
            _write_identity_registry_unlocked(registry_path, registry)
        if removed:
            from scripts.respawn_missing_judges import append_event  # noqa: E402

            journal_path.parent.mkdir(parents=True, exist_ok=True)
            for rec in removed:
                append_event(journal_path, rec)
        for rec in removed:
            print(
                f"RESET: {rec['semantic_key']} "
                f"(was pinned case_id {rec['case_id']})"
            )
        print(
            f"RESET-IDENTITY: removed={len(removed)} "
            f"remaining={len(semantic_keys) - len(removed)}"
        )
        return 0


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
    parser.add_argument(
        "--registry", type=Path, default=None,
        help=(
            "case-identity registry (default: <bench-root>/"
            f"{REGISTRY_NAME}); pins case_id + packet digest per semantic "
            "case identity (Issue #478)"
        ),
    )
    parser.add_argument(
        "--reconcile", action="store_true",
        help=(
            "Issue #478 reconciliation pass: match drifting "
            "-t24-<fingerprint> sibling rows to already-judged transcript "
            "families (same batch+subject+market+cutoff), print a per-case "
            "report and journal reconciled-* events to respawn-journal.jsonl"
        ),
    )
    parser.add_argument(
        "--reset-identity",
        type=str,
        default=None,
        metavar="KEY|all",
        help=(
            "Issue #480 P2-1 escape hatch: remove pinned/judged records for "
            "one semantic key (as printed by FROZEN-DIVERGENCE/SUPPRESSED "
            "lines) or 'all' (requires --yes); journals an identity-reset "
            "event per removal. Exits 0 on success (an unknown key is "
            "reported as NOTE, still exit 0), 1 on refusal ('all' without "
            "--yes), 2 on corrupt/incompatible registry. No plan is built "
            "in this mode. Ignored under --dry-run."
        ),
    )
    parser.add_argument(
        "--yes", action="store_true",
        help="explicit confirmation for --reset-identity all",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help=(
            "build the plan + registry in memory and report, writing NOTHING "
            "(plan, private cases, registry, journal all stay untouched)"
        ),
    )
    args = parser.parse_args()

    bench_root = args.bench_root

    if args.reset_identity is not None:
        # Issue #480 review P3: --dry-run must never mutate the registry or
        # journal through the reset escape hatch.
        if args.dry_run:
            print(
                "NOTE: --reset-identity ignored under --dry-run "
                "(registry and journal untouched)"
            )
            return 0
        # Issue #480 P2-1: registry escape hatch runs BEFORE any DB/plan
        # work — it needs neither the DB nor the adjudication state.
        try:
            return reset_identity(
                args.registry or (bench_root / REGISTRY_NAME),
                bench_root / "respawn-journal.jsonl",
                args.reset_identity,
                confirmed=args.yes,
            )
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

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
            registry_path=args.registry,
            reconcile=args.reconcile,
            dry_run=args.dry_run,
        )
    except AdjudicationStateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        # Issue #478 fail-closed: corrupt registry / semantic-key mismatch.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(
            "DRY-RUN: no files written (plan, private cases, registry, "
            "journal untouched)"
        )
    else:
        # Issue #590 P1-a: fail-closed validation BEFORE any disk write
        try:
            validate_judge_plan(plan)
        except PlanValidationError as exc:
            print(f'ERROR: {exc}', file=sys.stderr)
            print('ERROR: refusing to overwrite judge-plan (fail-closed, Issue #590)', file=sys.stderr)
            return 3
        # Issue #590 P1-b: atomic write (temp file + rename)
        write_plan_atomic(plan_path, plan)
        # Private cases file (review P1): full materialized cases including
        # hindsight/post-cutoff context — consumed ONLY by finalize_dual_judge,
        # never referenced by the orchestrator prompt. Restricted permissions.
        cases_path = plan_path.with_name('judge-cases-private.json')
        write_plan_atomic(cases_path, private_cases)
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
    if plan.get("unjudgeable_deferred"):
        print(
            f"UNJUDGEABLE-DEFERRED: {plan['unjudgeable_deferred']} "
            "terminal unjudgeable case(s) pre-reported, not re-listed "
            "in this plan (Issue #593 P2)"
        )
    for rec in plan.get("identity_suppressed", []):
        print(
            f"SUPPRESSED: {rec['case_id']} (semantic duplicate of "
            f"{rec['superseded_case_id']}, Issue #478)"
        )
    # NOTE: the ``SUMMARY: ready= unjudgeable=`` line below is a parsed
    # contract (orchestrator spawn-count self-check, PR #257) — never
    # append fields to it; extra identity counters get their own line.
    print(
        f"SUMMARY: ready={plan['counts']['ready']} "
        f"unjudgeable={plan['counts']['unjudgeable']}"
    )
    print(
        f"IDENTITY: pinned={len(plan.get('identity_pinned', []))} "
        f"suppressed={len(plan.get('identity_suppressed', []))} "
        "(Issue #478)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
