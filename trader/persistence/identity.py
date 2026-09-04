"""Deterministic stable candidate ids for V3 persistence.

Legacy import identity defaults to ``(workflow_id, candidate_key)`` and
must map onto one opaque ``candidate_id`` without delimiter ambiguity:
``("a:b", "c")`` and ``("a", "b:c")`` are different candidates, so the
id is derived from a collision-safe canonical JSON serialization of the
pair, never from concatenated strings.
"""

from __future__ import annotations

import hashlib
import json

from trader.persistence.serialization import require_text

IDENTITY_SCHEMA = "v3.candidate.identity.v1"
CANDIDATE_ID_PREFIX = "cand_"


def derive_candidate_id(workflow_id: str, candidate_key: str) -> str:
    """Deterministically derive the stable candidate id for a legacy key."""
    require_text("workflow_id", workflow_id)
    require_text("candidate_key", candidate_key)
    payload = json.dumps(
        {
            "$schema": IDENTITY_SCHEMA,
            "candidate_key": candidate_key,
            "workflow_id": workflow_id,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return CANDIDATE_ID_PREFIX + hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()
