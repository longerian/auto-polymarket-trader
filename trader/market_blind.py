"""Issue #110 Phase A: market-blind research producer contract.

P0 rule (issue #110 §2.2): the research producer must NEVER see the
decision-time Polymarket quote — no q / q_mid, best_bid / best_ask,
spread, market-derived ranking (market leader), or
``market_consistency`` — before it outputs its raw probability
distribution ``p_raw``. Everything market-priced joins AFTER the
research artifact is frozen (Market Join, Phase B).

This module provides:

- ``FORBIDDEN_MARKET_CONTEXT_KEYS``: the normative deny-list of
  context keys (checked case-insensitively against every key of every
  nested mapping).
- ``assert_market_blind(payload)``: recursive fail-closed guard used
  by the v2 envelope builder and by contract tests. Unknown-but
  suspicious keys fail-closed (deny by key-name membership only — we
  never inspect values, which could be arbitrary research text).
- ``build_t24_envelope_v2``: the Phase A v2 delegation envelope —
  same envelope skeleton as the v1 ``build_t24_envelope`` (#108) but
  with the v2 schema descriptor and an explicit
  ``market_blind_contract`` marker, and guarded so a future envelope
  edit that leaks a market key cannot pass silently.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trader.football.research_wiring import (
    FEATURE_SNAPSHOT_HONESTY_NOTE,
    attach_feature_snapshot,
)
from trader.lessons.injection import attach_lesson_context
from trader.research_v2 import research_v2_schema_descriptor
from trader.snapshot_pointer import (
    SNAPSHOT_POINTER_CONTRACT,
    SNAPSHOT_POINTER_KEY,
)

#: Normative deny-list: any of these key names appearing ANYWHERE in
#: the research producer context (envelope, candidate block, manifest)
#: violates the market-blind contract. Values are lowercase; lookups
#: are case-insensitive.
FORBIDDEN_MARKET_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "q",
        "q_market",
        "q_mid",
        "qmid",
        "mid",
        "midpoint",
        "bid",
        "ask",
        "best_bid",
        "best_ask",
        "bids",
        "asks",
        "quotes",
        "quote",
        "price",
        "prices",
        "orderbook",
        "order_book",
        "book",
        "spread",
        "implied_probability",
        "market_price",
        "market_prices",
        "market_probability",
        "market_probabilities",
        "market_ranking",
        "market_leader",
        "leader_probability",
        "market_consistency",
        "market_strength",
        "odds",
    }
)


class MarketBlindnessViolation(Exception):
    """Raised when market-priced context leaks into research input."""


def assert_market_blind(payload: Any) -> None:
    """Fail-closed recursive scan of *payload* mappings for leaks.

    Raises ``MarketBlindnessViolation`` naming the offending key path.
    Returns ``None`` when the payload is clean.
    """
    _scan(payload, ())


def _scan(node: Any, path: tuple[str, ...]) -> None:
    if isinstance(node, Mapping):
        for key, value in node.items():
            key_name = str(key)
            if key_name.lower() in FORBIDDEN_MARKET_CONTEXT_KEYS:
                location = ".".join((*path, key_name)) or key_name
                raise MarketBlindnessViolation(
                    f"market-blind contract violated: forbidden context "
                    f"key '{key_name}' at '{location}' (issue #110 §2.2: "
                    "research producer must not see decision-time market "
                    "price before p_raw is frozen)"
                )
            _scan(value, (*path, key_name))
    elif isinstance(node, (list, tuple)):
        for item in node:
            _scan(item, path)


#: Header line of the v2 envelope message (mirrors v1 #108 shape).
_ENVELOPE_HEADER_V2 = (
    "POLYMARKET T-24 RESEARCH DELEGATION (v2 market-blind contract, "
    "issue #110)"
)

_T24_DELEGATION_PHASE = "T24"


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def build_t24_envelope_v2(
    *,
    run_id: str,
    workflow_id: str,
    candidate,
    research_dir: str | Path,
    time_budget_seconds: int,
    now: datetime | None = None,
    attempt: int = 1,
    dispatch_id: str | None = None,
    feature_snapshot: dict | None = None,
    lesson_context: dict | None = None,
    # #420 V1L: shadow-arm identity stamp ("v1l-shadow"). None keeps
    # the envelope byte-identical to the pre-#420 live shape.
    experiment_arm: str | None = None,
    # Issue #580 ②: pointer-based snapshot delivery. When a pointer
    # block (path + sha256 + size_bytes, see
    # trader.snapshot_pointer.write_snapshot_file) is supplied the
    # envelope does NOT embed the payload inline — the full snapshot
    # travels by file reference with the fail-closed sha/size contract
    # (specialist refuses to proceed on mismatch). ``None`` (the
    # default) keeps the historical inline shape byte-for-byte.
    snapshot_pointer: dict | None = None,
) -> tuple[str, Path]:
    """Render the Phase A v2 (market-blind) T-24 envelope.

    Same skeleton/authority boundaries as the v1
    ``trader.k3_dispatch.build_t24_envelope`` (#108) — the candidate
    block stays identity-only (competition / teams / kickoff /
    question / market_id / rules) — but:

    - the producer contract is the v2 ``ResearchAssessmentV2`` schema
      (full H/D/A probability distribution, no ``market_consistency``);
    - ``market_blind_contract`` marks the envelope explicitly and the
      built envelope is re-checked with ``assert_market_blind`` before
      the message is written (defense in depth: a caller-injected
      candidate/context leak fails here, fail-closed).
    """
    now = now or datetime.now(tz=UTC)
    task_id = (
        f"{run_id}-t24-v2-{experiment_arm}-{candidate.candidate_key}"
        if experiment_arm is not None
        else f"{run_id}-t24-v2-{candidate.candidate_key}"
    )
    staging = (
        Path(research_dir) / ".staging" / f"{candidate.candidate_key}.json"
    ).resolve()
    forbidden = (
        Path(research_dir) / f"{candidate.candidate_key}.json"
    ).resolve()
    deadline = candidate.kickoff_utc.timestamp() - 60
    descriptor = research_v2_schema_descriptor()
    envelope: dict[str, Any] = {
        "task_id": task_id,
        "phase": _T24_DELEGATION_PHASE,
        "parent_run_id": run_id,
        "workflow_id": workflow_id,
        "subject_id": candidate.candidate_key,
        "candidate": {
            "competition": candidate.competition,
            "home_team": candidate.home_team,
            "away_team": candidate.away_team,
            "kickoff_utc": candidate.kickoff_utc.isoformat(),
            "question": candidate.question,
            "market_id": candidate.market_id,
            "rules": candidate.rules,
        },
        "deadline_epoch": deadline,
        "time_budget_seconds": time_budget_seconds,
        "created_at": _now_iso(),
        "output_path": str(staging),
        "forbidden_path": str(forbidden),
        "output_contract": (
            "research JSON v2 per trader.research_v2.load_research_v2: "
            "forecast_probabilities{home,draw,away}, confidence, "
            "veto_reasons, limitations, evidence[], non-empty "
            "contrary_case, summary — NO market_consistency (market is "
            "not visible to the producer)"
        ),
        "output_schema_id": descriptor["schema_id"],
        "output_schema_version": descriptor["schema_version"],
        "output_schema_hash": descriptor["schema_hash"],
        "output_schema": descriptor["json_schema"],
        "output_constraints": {
            "expected_market_id": candidate.market_id,
        },
        "market_blind_contract": True,
        "market_blind_note": (
            "the producer must NOT receive or infer any decision-time "
            "market price (q/bid/ask/leader); ranking is derived "
            "deterministically from forecast_probabilities by the "
            "validator, not by the model"
        ),
        "authority_boundary": (
            "specialist has zero trading/config/scheduler authority"
        ),
    }
    if experiment_arm is not None:
        # #420 V1L: durable arm identity INSIDE the exact producer
        # payload — schema-parity audits can always tell a v1l-shadow
        # envelope from a live v1.1.1 envelope by the payload itself,
        # not by its directory location. Stamped before the blindness
        # assert so a leaky future arm payload fails closed here.
        envelope["experiment_arm"] = experiment_arm
    # #126 Phase D: feature-snapshot wiring into the market-blind
    # research input (input_refs + feature block). ``None`` (flag OFF)
    # leaves the envelope unchanged. Attached BEFORE the blindness
    # assert so a leaky future feature payload fails closed here.
    #
    # Issue #580 ②: pointer mode. When a snapshot pointer block is
    # supplied the wiring's input_ref + honesty note still attach (the
    # identity/hash semantics are unchanged) but the payload itself
    # is REPLACED by the pointer + fail-closed verification contract —
    # the 17k+ character inline block was what pushed the v1s envelope
    # past the sessions_spawn task length cap (issue #576).
    if snapshot_pointer is not None and feature_snapshot is not None:
        feature_snapshot = {
            **feature_snapshot,
            "feature_snapshot": None,
        }
        attach_feature_snapshot(envelope, feature_snapshot)
        envelope[SNAPSHOT_POINTER_KEY] = dict(snapshot_pointer)
        envelope["feature_snapshot_note"] = (
            (feature_snapshot.get("note") or FEATURE_SNAPSHOT_HONESTY_NOTE)
            + " "
            + SNAPSHOT_POINTER_CONTRACT
        )
    else:
        attach_feature_snapshot(envelope, feature_snapshot)
    # #253: market-blind lesson-context wiring (whitelisted,
    # content-scrubbed lesson block from the #215 registry). Attached
    # BEFORE the blindness assert so a leaky future lesson payload
    # fails closed here, exactly like the feature snapshot.
    attach_lesson_context(envelope, lesson_context)
    assert_market_blind(envelope)
    lines = [_ENVELOPE_HEADER_V2, json.dumps(envelope, indent=2, sort_keys=True)]
    if dispatch_id:
        envelope_name = (
            f"{candidate.candidate_key}.v2.envelope.{dispatch_id}"
            f".attempt-{max(1, attempt)}.json"
        )
    else:
        envelope_name = (
            f"{candidate.candidate_key}.v2.envelope.attempt-{max(1, attempt)}.json"
        )
    msg_path = staging.parent / envelope_name
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _ = now, timedelta
    return task_id, msg_path
