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
