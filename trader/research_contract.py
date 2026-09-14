"""Issue #104: versioned schema contract for research assessment fields.

Negative results are first-class research data (Kimi comment on #104,
mapping to Hypothesis-Tree Refinement and 翁荔 harness taxonomy): vetoed
directions, overturned assumptions, limitations and the contrary case
must survive future "simplifications" — a later schema that quietly
drops ``veto_reasons`` would silently orphan every historical sample
for hindsight backtests.

Contract rules:
- Every contract version is immutable once registered. New versions are
  ADDED alongside (``RESEARCH_ASSESSMENT_CONTRACTS[v+1]``); existing
  versions are never edited or removed without an explicit migration.
- ``validate_research_assessment_payload`` fail-closed checks a decoded
  research JSON payload against its declared schema version.
- The contract test (tests/test_issue104_research_contract.py) locks the
  exact v1 field set so any unversioned edit fails CI.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

#: Contract schema version of the current research assessment shape.
RESEARCH_ASSESSMENT_CONTRACT_VERSION = 1


#: Required top-level fields of the research assessment payload.
#: Negative-result fields are flagged so contract tests can lock them
#: specifically (issue #104 Kimi acceptance 3).
_CONTRACT_V1_TOP_LEVEL: dict[str, str] = {
    "market_id": "non-empty string",
    "researched_at": "ISO timestamp",
    "ranking": "three unique outcomes",
    "confidence": "enum",
    "market_consistency": "enum",
    "evidence": "list of evidence objects",
    "veto_reasons": "list of strings (NEGATIVE RESULT)",
    "limitations": "list of strings (NEGATIVE RESULT)",
    "contrary_case": "non-empty string (NEGATIVE RESULT)",
    "summary": "non-empty string",
}

#: Required fields of each evidence item (issue #104: evidence contract
#: is part of the same lock; optional fields stay optional).
_CONTRACT_V1_EVIDENCE_ITEM: dict[str, str] = {
    "claim": "non-empty string",
    "source_url": "non-empty string",
    "source_name": "non-empty string",
}

#: Fields that must NEVER be removed without a new contract version —
#: the negative-result core of the contract (issue #104).
NEGATIVE_RESULT_FIELDS: frozenset[str] = frozenset(
    {"veto_reasons", "limitations", "contrary_case"}
)

#: Immutable registry: version → contract definition. Add-only.
RESEARCH_ASSESSMENT_CONTRACTS: dict[int, dict[str, Any]] = {
    1: {
        "top_level": _CONTRACT_V1_TOP_LEVEL,
        "evidence_item": _CONTRACT_V1_EVIDENCE_ITEM,
        "negative_result_fields": NEGATIVE_RESULT_FIELDS,
    }
}


#: Issue #110 Phase A: v2 contract (add-only; v1 above is immutable).
#: The v2 research payload replaces model-authored ``ranking`` /
#: ``market_consistency`` with a full market-blind probability
#: distribution; ranking is derived deterministically by the
#: validator (see trader.research_v2.derived_ranking).
_CONTRACT_V2_TOP_LEVEL: dict[str, str] = {
    "market_id": "non-empty string",
    "researched_at": "ISO timestamp",
    "forecast_probabilities": "home/draw/away in [0,1], sum=1 within tolerance",
    "confidence": "enum",
    "evidence": "list of evidence objects",
    "veto_reasons": "list of strings (NEGATIVE RESULT)",
    "limitations": "list of strings (NEGATIVE RESULT)",
    "contrary_case": "non-empty string (NEGATIVE RESULT)",
    "summary": "non-empty string",
}

RESEARCH_ASSESSMENT_CONTRACTS[2] = {
    "top_level": _CONTRACT_V2_TOP_LEVEL,
    "evidence_item": _CONTRACT_V1_EVIDENCE_ITEM,
    "negative_result_fields": NEGATIVE_RESULT_FIELDS,
}


def contract_for(schema_version: int) -> dict[str, Any]:
    """Return the registered contract for *schema_version* (fail-closed)."""
    try:
        return RESEARCH_ASSESSMENT_CONTRACTS[schema_version]
    except KeyError:
        known = sorted(RESEARCH_ASSESSMENT_CONTRACTS)
        raise ValueError(
            f"unknown research assessment schema_version={schema_version}; "
            f"registered versions: {known} (issue #104: add a new contract "
            "version instead of editing an existing one)"
        ) from None


def validate_research_assessment_payload(
    payload: dict[str, Any],
    *,
    schema_version: int = RESEARCH_ASSESSMENT_CONTRACT_VERSION,
) -> tuple[str, ...]:
    """Return violation messages (empty tuple = payload conforms).

    Fail-closed: unknown schema versions raise; missing/renamed fields
    and malformed negative-result fields are reported as violations so
    callers (contract tests, promotion gates) can refuse the payload.
    """
    contract = contract_for(schema_version)
    errors: list[str] = []
    for field_name in contract["top_level"]:
        if field_name not in payload:
            errors.append(f"missing top-level field: {field_name}")
    list_fields = NEGATIVE_RESULT_FIELDS - {"contrary_case"}
    for field_name in list_fields:
        value = payload.get(field_name)
        if value is None:
            continue  # already reported as missing above
        if not isinstance(value, list) or not all(
            isinstance(item, str) for item in value
        ):
            errors.append(
                f"negative-result field {field_name} must be a list of "
                f"strings, got {type(value).__name__}"
            )
    contrary = payload.get("contrary_case")
    if isinstance(contrary, str) and not contrary.strip():
        errors.append("contrary_case must be a non-empty string")
    evidence = payload.get("evidence")
    if isinstance(evidence, list):
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                errors.append(f"evidence[{index}] must be an object")
                continue
            for field_name in contract["evidence_item"]:
                if field_name not in item:
                    errors.append(
                        f"evidence[{index}] missing field: {field_name}"
                    )
    return tuple(errors)


# ---------------------------------------------------------------------------
# Issue #108: machine-readable producer contract (delegated producer/
# validator API). SSOT = ResearchAssessment Pydantic model; the JSON
# Schema below is a RUNTIME ACCEPTANCE PROJECTION: Pydantic-generated
# plus the model's explicit validator constraints that are expressible
# as schema metadata (``evidence`` non-empty lives on the Pydantic
# field itself; ``ranking`` uniqueness comes from
# ``ResearchAssessment.require_complete_unique_ranking`` and is
# projected here as ``uniqueItems`` — never hand-written, never a
# second authority). Runtime validation stays on
# ResearchAssessment.model_validate (no jsonschema validator drift).
# ---------------------------------------------------------------------------

#: Stable identifier of the research assessment producer contract.
RESEARCH_SCHEMA_ID = "research-assessment"


def _canonical_json(payload: Any) -> str:
    """Canonical serialization for hashing (sorted keys, no whitespace)."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


@lru_cache(maxsize=1)
def current_research_json_schema() -> dict[str, Any]:
    """CURRENT schema projection derived from ``ResearchAssessment``.

    Uses ``mode="validation"`` (the validator's view of the model: no
    serialization-only conveniences) and is kept self-contained ($defs
    inlined) so envelope consumers never chase remote definitions.
    """
    from trader.models import ResearchAssessment

    schema = ResearchAssessment.model_json_schema(mode="validation")

    def _inline(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.split("/", 3)[2]
                return _inline(schema["$defs"][name])
            return {k: _inline(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_inline(x) for x in node]
        return node

    schema = _inline(schema)
    schema.pop("$defs", None)
    schema.pop("title", None)
    # R1 P0-1: project the FULL runtime acceptance surface of
    # load_research() / the model validator, so a payload satisfying
    # this schema cannot be rejected by the deterministic validator on
    # these constraints:
    # - require_complete_unique_ranking(): exactly three UNIQUE
    #   outcomes -> uniqueItems (the authoritative constraint is the
    #   ResearchAssessment.require_complete_unique_ranking runtime
    #   validator — co-located metadata here, kept in sync with it)
    # - evidence non-empty is enforced at runtime by load_research()
    #   (ResearchError, not a pydantic ValidationError) — projected
    #   here as minItems; deliberately kept OUT of the Pydantic field
    #   so the error class stays truthful (semantic vs structural).
    # - load_research(): task-bound exact market_id is NOT projectable
    #   into the versioned schema; it is carried per-envelope in
    #   output_constraints.expected_market_id (#108 R1 P0-1).
    #   => this is a Pydantic + explicit validator constraints
    #   "runtime acceptance projection", not a purely generated schema.
    schema["properties"]["ranking"]["uniqueItems"] = True
    schema["properties"]["evidence"]["minItems"] = 1
    return schema


def research_schema_hash(
    schema: dict[str, Any] | None = None,
) -> str:
    """Stable sha256 over the canonical serialization of the schema."""
    import hashlib

    payload = current_research_json_schema() if schema is None else schema
    return "sha256:" + hashlib.sha256(
        _canonical_json(payload).encode("utf-8")
    ).hexdigest()


@lru_cache(maxsize=1)
def research_schema_descriptor() -> dict[str, Any]:
    """Envelope-facing descriptor: id + version + hash + full schema."""
    return {
        "schema_id": RESEARCH_SCHEMA_ID,
        "schema_version": RESEARCH_ASSESSMENT_CONTRACT_VERSION,
        "schema_hash": research_schema_hash(),
        "json_schema": current_research_json_schema(),
    }


#: Generated snapshot location (derivative artifact, never hand-edited).
RESEARCH_SCHEMA_SNAPSHOT_DIR = "schemas/research-assessment"


def snapshot_path(schema_version: int = RESEARCH_ASSESSMENT_CONTRACT_VERSION) -> Path:
    """Repo-relative snapshot path for a schema version."""
    from trader.provenance import REPO_ROOT

    return (
        REPO_ROOT / RESEARCH_SCHEMA_SNAPSHOT_DIR / f"v{schema_version}.json"
    )


#: R1 P1: immutable version -> expected canonical hash registry. Each
#: retained snapshot file must match its registered hash FOREVER —
#: editing a historical snapshot silently fails CI even after newer
#: versions exist. Add-only, exactly like the contract registry.
RESEARCH_SNAPSHOT_HASHES: dict[int, str] = {
    1: "sha256:80f80ec08fc0bc591f3df64e9bec87a76b9f25e3cbb58256ad8511955bd64877",
}
#: Issue #110 Phase A: v2 snapshot hash. R1 (PR #118 P1) declared the
#: runtime-only constraints inside the schema; R2 (PR #118 P1-3)
#: REMOVED the tie fail-closed runtime constraint (tied probability
#: distributions are legitimate forecasts; ranking uses a stable
#: deterministic tie-break and never gates sample acceptance). v2
#: still has not shipped, so revising its own unshipped snapshot (not
#: editing any historical v1 artifact) keeps the registry add-only
#: from a production standpoint. Immutable from merge onward.
#: Issue #199: declared the timezone-aware timestamp runtime-only
#: constraint on researched_at / evidence[].published_at (same
#: revision rationale as above — v2 still unshipped).
#: Issue #220: published_at upgraded to REQUIRED (non-null) at both
#: write boundaries — null values made cases permanently unjudgeable.
RESEARCH_SNAPSHOT_HASHES[2] = (
    "sha256:cb0f9d3a3d4cf84eecec8de72399be3966204ba39f3010f252feb2270b311ba6"
)
