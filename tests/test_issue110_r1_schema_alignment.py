"""R1 (PR #118 P1): schema ↔ runtime validator two-way alignment.

The v2 research JSON Schema historically under-expressed the runtime
contract: ``sum≈1 within tolerance`` and ``tie fail-closed`` existed
only in the Pydantic validators, so a schema consumer (producer gate,
promotion checks) could accept artifacts the runtime would reject.

Fix contract:
- the runtime-only constraints are declared INSIDE the schema
  (``x-runtime-constraints`` + description), sourced from the same
  ``RUNTIME_ONLY_CONSTRAINTS`` constants the validator messages tag;
- a corpus alignment test locks BOTH directions: a payload conforms
  to the (projection + declared runtime constraints) checker ⇔ the
  runtime ``ResearchAssessmentV2`` validator accepts it.

No jsonschema dependency (repo convention): the checker mirrors the
projection surface and READS the tolerance/policy values out of the
schema itself, so a schema/runtime drift fails this test.
"""

from __future__ import annotations

import copy
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from trader.research_v2 import (
    RUNTIME_ONLY_CONSTRAINTS,
    ResearchAssessmentV2,
    current_research_v2_json_schema,
    research_v2_schema_hash,
)

VALID_PAYLOAD: dict = {
    "market_id": "m-001",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.5", "draw": "0.3", "away": "0.2"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side has full squad",
            "source_url": "https://example.com/news",
            "source_name": "Example",
        }
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}


def _schema() -> dict:
    return current_research_v2_json_schema()


def _passes_projection(payload: dict) -> tuple[bool, str | None]:
    """Structural check mirroring the schema + its DECLARED runtime
    constraints (tolerance/policy are read FROM the schema, not
    re-implemented — that is the whole point of the P1 fix)."""
    schema = _schema()
    fp_schema = schema["properties"]["forecast_probabilities"]
    if set(payload) != set(schema["properties"]):
        return False, "top-level fields"
    fp = payload["forecast_probabilities"]
    fp_props = fp_schema["properties"]
    if set(fp) != set(fp_props):
        return False, "forecast_probabilities fields"
    values = {}
    for key, node in fp_props.items():
        raw = fp[key]
        try:
            value = Decimal(str(raw))
        except Exception:
            return False, f"{key} not numeric"
        if value < Decimal(str(node["anyOf"][0]["minimum"])) or value > Decimal(
            str(node["anyOf"][0]["maximum"])
        ):
            return False, f"{key} out of [0,1]"
        values[key] = value
    declared = fp_schema["x-runtime-constraints"]
    tolerance = Decimal(declared["sum"]["tolerance"])
    total = values["home"] + values["draw"] + values["away"]
    if abs(total - Decimal(1)) > tolerance:
        return False, "sum≈1 (declared x-runtime-constraints.sum)"
    # R2 (PR #118 P1-3): ties are NOT a runtime constraint anymore —
    # tied distributions are valid samples; nothing else to check.
    # enums declared in the schema (confidence, top-level types)
    for key, node in schema["properties"].items():
        if "enum" in node and payload.get(key) not in node["enum"]:
            return False, f"{key} enum"
    return True, None


def _runtime_ok(payload: dict) -> bool:
    try:
        ResearchAssessmentV2.model_validate(payload)
        return True
    except ValidationError:
        return False


def _mutate(**changes) -> dict:
    payload = copy.deepcopy(VALID_PAYLOAD)
    for path, value in changes.items():
        keys = path.split("__")
        node = payload
        for key in keys[:-1]:
            node = node[key]
        if value is ...:
            del node[keys[-1]]
        else:
            node[keys[-1]] = value
    return payload


CORPUS: list[tuple[str, dict]] = [
    ("valid", VALID_PAYLOAD),
    ("sum off by 0.01", _mutate(forecast_probabilities__home="0.51")),
    ("sum within tolerance (0.0005)", _mutate(forecast_probabilities__home="0.5005", forecast_probabilities__draw="0.2995")),
    ("tie top-two", _mutate(forecast_probabilities__home="0.5", forecast_probabilities__draw="0.5", forecast_probabilities__away="0")),
    ("tie bottom-two", _mutate(forecast_probabilities__home="0.6", forecast_probabilities__draw="0.2", forecast_probabilities__away="0.2")),
    ("probability above 1", _mutate(forecast_probabilities__home="1.1", forecast_probabilities__draw="0.0", forecast_probabilities__away="-0.1")),
    ("missing summary", _mutate(summary=...)),
    ("extra field", _mutate(surprise="x")),
    ("bad confidence", _mutate(confidence="supreme")),
]


def test_schema_declares_runtime_only_constraints_from_same_source() -> None:
    fp = _schema()["properties"]["forecast_probabilities"]
    assert fp["x-runtime-constraints"] == RUNTIME_ONLY_CONSTRAINTS
    assert RUNTIME_ONLY_CONSTRAINTS["sum"]["tolerance"] == "0.001"
    # R2 (PR #118 P1-3): the tie fail-closed runtime constraint is
    # REMOVED — ties are valid samples, ranking is deterministic.
    assert "ties" not in RUNTIME_ONLY_CONSTRAINTS
    assert "ties" not in fp["x-runtime-constraints"]
    assert "x-runtime-constraints" in fp["description"]


def test_validator_rejection_messages_carry_same_source_tags() -> None:
    with pytest.raises(ValidationError, match=r"x-runtime-constraints:sum"):
        ResearchAssessmentV2.model_validate(
            _mutate(forecast_probabilities__home="0.6")
        )
    # R2 (PR #118 P1-3): tied distributions no longer raise at all
    tied = ResearchAssessmentV2.model_validate(
        _mutate(
            forecast_probabilities__home="0.5",
            forecast_probabilities__draw="0.5",
            forecast_probabilities__away="0",
        )
    )
    assert tied.derived_ranking()[0] is not None


@pytest.mark.parametrize("name,payload", CORPUS, ids=[n for n, _ in CORPUS])
def test_schema_and_runtime_agree_both_directions(name: str, payload: dict) -> None:
    schema_ok, reason = _passes_projection(payload)
    runtime_ok = _runtime_ok(payload)
    assert schema_ok == runtime_ok, (
        f"corpus case {name!r} diverged: projection={schema_ok} "
        f"({reason}) runtime={runtime_ok}"
    )


def test_schema_hash_is_registered_snapshot() -> None:
    from trader.research_contract import RESEARCH_SNAPSHOT_HASHES

    assert RESEARCH_SNAPSHOT_HASHES[2] == research_v2_schema_hash()


def test_evidence_minitems_projection_matches_load_gate(tmp_path) -> None:
    # ``evidence minItems=1`` is projected into the schema and lives
    # in the runtime LOAD path (load_research_v2), not the bare model
    # validator — both authorities reject the empty-evidence artifact.
    from trader.research_v2 import ResearchV2Error, load_research_v2

    schema = _schema()
    assert schema["properties"]["evidence"]["minItems"] == 1
    artifact = tmp_path / "m.json"
    artifact.write_text(json.dumps(_mutate(evidence=[])), encoding="utf-8")
    with pytest.raises(ResearchV2Error, match="at least one evidence"):
        load_research_v2(artifact, "m-001")
