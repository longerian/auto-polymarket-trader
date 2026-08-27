"""Issue #108: delegated producer/validator API contract regression.

Root cause (evidence on #108, 2026-08-27): the envelope's
``output_contract`` was prose-only; specialists (both kimi/k3 and the
GLM semantic-retry) guessed the payload shape and every artifact failed
``ResearchAssessment`` validation, after which the dispatcher UNLINKED
the evidence. Acceptance locked here:

- the envelope carries a machine-readable JSON Schema projection
  derived from the Pydantic model (single source of truth), and the
  contract test locks the projection so schema drift fails CI;
- a validation failure quarantines the original artifact with a
  provenance sidecar (never deleted), keeping the producer/validator
  failure auditable and re-usable as a regression fixture;
- a genuinely absent staging file remains ``staging_artifact_missing``
  (distinct from ``schema_invalid``).
"""

import json
from pathlib import Path

from trader.delegation import (
    DelegationStatus,
    quarantine_invalid_research,
)
from trader.k3_dispatch import (
    build_t24_envelope,
    delegate_t24_candidate,
)
from trader.models import ResearchAssessment
from trader.research_contract import (
    RESEARCH_ASSESSMENT_JSON_SCHEMA_VERSION,
    research_assessment_json_schema,
    research_assessment_json_schema_json,
)

from test_k3_dispatch import (
    _WritingSpawn,
    _candidate,
    _k3_trace,
    _valid_research_payload,
)

#: Real specialist output extracted from the 2026-08-27 m013 session
#: log (5752 bytes) — plausible, well-researched, but 18 pydantic
#: violations: dict ranking, numeric confidence, missing researched_at.
_INVALID_M013_ARTIFACT = {
    "subject_id": "m013",
    "market_id": "3608394",
    "phase": "t24_research",
    "ranking": {"home_win": 0.64, "draw": 0.21, "away_win": 0.15},
    "confidence": 0.72,
    "market_consistency": "aligned",
    "evidence": [
        {
            "claim": "home side favored in form",
            "source_url": "https://example.com/x",
            "source_name": "example",
        }
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away side may steal a point",
    "summary": "home favored on form",
}


def test_issue108_schema_projection_is_self_contained() -> None:
    schema = research_assessment_json_schema()
    serialized = json.dumps(schema)
    assert "$ref" not in serialized
    assert "$defs" not in serialized
    assert schema["json_schema_projection_version"] == (
        RESEARCH_ASSESSMENT_JSON_SCHEMA_VERSION
    )


def test_issue108_schema_projection_matches_pydantic_model() -> None:
    """Single source of truth: projection MUST track the model exactly."""
    model_schema = ResearchAssessment.model_json_schema()
    schema = research_assessment_json_schema()
    assert set(schema["properties"]) == set(model_schema["properties"])
    assert set(schema["required"]) == set(model_schema["required"])
    # exact enum strings (the trap that produced all 18 violations)
    assert schema["properties"]["confidence"]["enum"] == (
        ["low", "medium", "high"]
    )
    assert schema["properties"]["market_consistency"]["enum"] == (
        ["aligned", "conflict"]
    )
    ranking = schema["properties"]["ranking"]
    assert ranking["type"] == "array"
    assert ranking["minItems"] == 3 and ranking["maxItems"] == 3
    assert all(
        item["enum"] == ["home", "draw", "away"]
        for item in ranking["prefixItems"]
    )
    assert schema["properties"]["researched_at"]["format"] == "date-time"


def test_issue108_schema_projection_is_deterministic() -> None:
    assert research_assessment_json_schema_json() == (
        research_assessment_json_schema_json()
    )


def test_issue108_envelope_carries_machine_schema(tmp_path: Path) -> None:
    task_id, msg_path = build_t24_envelope(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    assert task_id
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["output_json_schema_version"] == (
        RESEARCH_ASSESSMENT_JSON_SCHEMA_VERSION
    )
    assert envelope["output_json_schema"] == research_assessment_json_schema()
    assert "output_json_schema" in envelope["output_contract"]


def test_issue108_invalid_artifact_quarantined_not_deleted(
    tmp_path: Path,
) -> None:
    """Regression: the real m013-style failure must keep its evidence.

    Validation failure path moves the staged artifact into
    ``.staging/.invalid/`` with a provenance sidecar; the candidate
    stays fail-closed pending (COMPLETED_INVALID after the retry), and
    the original producer bytes survive verbatim.
    """
    research_dir = tmp_path / "research"
    staging = research_dir / ".staging" / "epl-a-b.json"
    staging.parent.mkdir(parents=True)
    original = json.dumps(_INVALID_M013_ARTIFACT, indent=2)
    staging.write_text(original, encoding="utf-8")

    destination = quarantine_invalid_research(
        staging,
        task_id="run-1-t24-epl-a-b",
        effective_model="kimi/k3",
        error_class="schema_invalid",
        validation_errors=("18 validation errors for ResearchAssessment",),
        schema_version=RESEARCH_ASSESSMENT_JSON_SCHEMA_VERSION,
    )
    assert destination is not None
    assert not staging.exists()  # moved out of the promote path
    assert destination.parent.name == ".invalid"
    assert destination.read_text(encoding="utf-8") == original

    sidecar = destination.parent / f"{destination.stem}.provenance.json"
    provenance = json.loads(sidecar.read_text(encoding="utf-8"))
    assert provenance["task_id"] == "run-1-t24-epl-a-b"
    assert provenance["effective_model"] == "kimi/k3"
    assert provenance["error_class"] == "schema_invalid"
    assert provenance["issue"] == 108
    assert provenance["sha256"]


def test_issue108_quarantine_missing_file_returns_none(tmp_path) -> None:
    """Genuinely missing artifact is NOT a quarantine case."""
    result = quarantine_invalid_research(
        tmp_path / "research" / ".staging" / "absent.json",
        task_id="t",
        effective_model="",
        error_class="staging_artifact_missing",
    )
    assert result is None


def test_issue108_dispatch_invalid_payload_quarantines_both_rounds(
    tmp_path: Path,
) -> None:
    """End-to-end: kimi/k3 writes an m013-style artifact -> schema
    fails -> artifact quarantined (not unlinked) -> one GLM semantic
    retry (same invalid payload) -> fail closed; both rounds' evidence
    preserved in .invalid/."""
    research_dir = tmp_path / "research"
    payload = json.dumps(_INVALID_M013_ARTIFACT)
    spawn = _WritingSpawn(payload, _k3_trace())
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_INVALID
    assert record.error_class == "schema_invalid_after_retry"
    quarantine_dir = research_dir / ".staging" / ".invalid"
    artifacts = sorted(
        p
        for p in quarantine_dir.glob("*.json")
        if not p.name.endswith(".provenance.json")
    )
    sidecars = sorted(quarantine_dir.glob("*.provenance.json"))
    assert len(artifacts) == 2  # initial round + semantic retry
    assert len(sidecars) == 2
    models = {
        json.loads(s.read_text(encoding="utf-8"))["effective_model"]
        for s in sidecars
    }
    assert "kimi/k3" in models
    assert "zai/glm-5.2" in models
    # the authoritative path was never touched
    assert not (research_dir / "epl-a-b.json").exists()


def test_issue108_valid_payload_unaffected(tmp_path: Path) -> None:
    """The happy path must not regress: valid payload still promotes."""
    research_dir = tmp_path / "research"
    spawn = _WritingSpawn(
        json.dumps(_valid_research_payload("market-1")), _k3_trace()
    )
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=research_dir,
        runs_dir=tmp_path / "runs",
        spawn=spawn,
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert (research_dir / "epl-a-b.json").is_file()
