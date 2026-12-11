"""V3-09A4: per-candidate research-result fixture contract tests (#650).

Frozen synthetic coverage of the #650 semantic absorption: strict
decode of exactly one market-blind forecast document (duplicate keys,
non-UTF-8, surrogates, floats, noncanonical integers rejected); the
pinned artifact type and schema version contracts; exact market
attribution so a record bound to one market can never silently
satisfy another; typed producer/source identity with lifecycle as a
first-class RETIRED member; and the core #650 invariant that a valid
record's completeness verdict is unchanged by any producer lifecycle
transition, tested across every lifecycle member. Consumer
compatibility is exercised with no workflow stage, sibling candidate,
or clock involved at all.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.application import candidate_research_result as module
from trader.application.candidate_research_result import (
    CANDIDATE_RESEARCH_ARTIFACT_TYPES,
    CANDIDATE_RESEARCH_RESULT_CONTRACT_VERSION,
    CANDIDATE_RESEARCH_SCHEMA_VERSION,
    CandidateResearchFailure,
    CandidateResearchFailureKind,
    CandidateResearchRecord,
    CandidateResearchResult,
    ProducerIdentity,
    ProducerStrategyLifecycle,
    consume_candidate_research,
    decode_candidate_research_document,
)

RECORDED_AT = datetime(2026, 12, 11, 6, 0, tzinfo=UTC)
PRODUCER = ProducerIdentity(
    source="synthetic-research-producer",
    strategy_id="strategy-synth-1",
    lifecycle=ProducerStrategyLifecycle.ACTIVE,
)
ARTIFACT_TYPE = "per-candidate-research-forecast"
MARKET_ID = "mkt-09a4"


def _document(**overrides: object) -> dict:
    fields: dict[str, object] = {
        "schema_version": CANDIDATE_RESEARCH_SCHEMA_VERSION,
        "market_id": MARKET_ID,
        "researched_at": "2026-12-11T05:00:00Z",
        "forecast_probabilities": {"home": "0.2", "draw": "0.3", "away": "0.5"},
    }
    fields.update(overrides)
    return fields


def _render(document: dict) -> bytes:
    return json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _consume(
    payload: bytes | None = None,
    *,
    document: dict | None = None,
    producer: ProducerIdentity = PRODUCER,
    artifact_type: str = ARTIFACT_TYPE,
    recorded_at: datetime = RECORDED_AT,
    expected_market_id: str = MARKET_ID,
) -> object:
    if payload is None:
        payload = _render(document if document is not None else _document())
    return consume_candidate_research(
        payload,
        producer=producer,
        artifact_type=artifact_type,
        recorded_at=recorded_at,
        expected_market_id=expected_market_id,
    )


def _assert_success(result: object) -> CandidateResearchResult:
    assert type(result) is CandidateResearchResult
    assert result.complete is True
    return result


def _assert_failure(result: object, kind: CandidateResearchFailureKind) -> None:
    assert type(result) is CandidateResearchFailure
    assert result.kind is kind
    assert result.detail


# --- decode contract ---


def test_decode_accepts_one_canonical_document() -> None:
    document = decode_candidate_research_document(_render(_document()))
    assert document == _document()


def test_decode_rejects_non_bytes() -> None:
    with pytest.raises(ValueError):
        decode_candidate_research_document("not bytes")  # type: ignore[arg-type]


def test_decode_rejects_non_utf8() -> None:
    with pytest.raises(ValueError):
        decode_candidate_research_document(b"\xff\xfe")


def test_decode_rejects_surrogates() -> None:
    with pytest.raises(ValueError):
        decode_candidate_research_document('"\ud800"'.encode("utf-8"))


def test_decode_rejects_duplicate_top_level_keys() -> None:
    payload = b'{"schema_version":2,"schema_version":2}'
    with pytest.raises(ValueError):
        decode_candidate_research_document(payload)


def test_decode_rejects_duplicate_nested_keys() -> None:
    payload = (
        b'{"schema_version":2,"market_id":"m","researched_at":"x",'
        b'"forecast_probabilities":{"home":"1","home":"1"}}'
    )
    with pytest.raises(ValueError):
        decode_candidate_research_document(payload)


def test_decode_rejects_floats() -> None:
    payload = _render(_document()).replace(b'"home":"0.2"', b'"home":0.2')
    with pytest.raises(ValueError):
        decode_candidate_research_document(payload)


def test_decode_rejects_noncanonical_integers() -> None:
    payload = _render(_document()).replace(
        b'"schema_version":2', b'"schema_version":02'
    )
    with pytest.raises(ValueError):
        decode_candidate_research_document(payload)


def test_decode_rejects_non_object() -> None:
    with pytest.raises(ValueError):
        decode_candidate_research_document(b"[]")


# --- document contract ---


def test_consume_succeeds_for_the_closed_field_set() -> None:
    result = _assert_success(_consume())
    assert result.record.market_id == MARKET_ID
    assert result.record.producer is PRODUCER
    assert result.record.artifact_type in CANDIDATE_RESEARCH_ARTIFACT_TYPES


def test_consume_rejects_extra_fields() -> None:
    document = _document(ranking=["home", "draw", "away"])
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_consume_rejects_missing_fields() -> None:
    document = _document()
    del document["researched_at"]
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_consume_rejects_wrong_schema_version() -> None:
    document = _document(schema_version=1)
    result = _consume(document=document)
    assert type(result) is CandidateResearchFailure
    assert result.kind is CandidateResearchFailureKind.WRONG_SCHEMA_VERSION


def test_consume_rejects_wrong_artifact_type() -> None:
    result = _consume(artifact_type="other-artifact")
    assert type(result) is CandidateResearchFailure
    assert result.kind is CandidateResearchFailureKind.WRONG_ARTIFACT_TYPE


def test_probabilities_must_sum_to_one() -> None:
    document = _document(
        forecast_probabilities={"home": "0.2", "draw": "0.3", "away": "0.4"}
    )
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_probabilities_summing_to_one_within_tolerance_succeeds() -> None:
    document = _document(
        forecast_probabilities={"home": "0.2", "draw": "0.3", "away": "0.5000005"}
    )
    _assert_success(_consume(document=document))


def test_probabilities_out_of_range_rejected() -> None:
    document = _document(
        forecast_probabilities={"home": "1.2", "draw": "-0.1", "away": "-0.1"}
    )
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_probability_nan_strings_rejected() -> None:
    document = _document(
        forecast_probabilities={"home": "NaN", "draw": "0.3", "away": "0.5"}
    )
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_probability_non_string_rejected() -> None:
    document = _document(forecast_probabilities={"home": 0.2, "draw": 0.3, "away": 0.5})
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_probability_exponent_form_is_a_valid_decimal() -> None:
    document = _document(
        forecast_probabilities={"home": "2e-1", "draw": "0.3", "away": "0.5"}
    )
    _assert_success(_consume(document=document))


def test_researched_at_must_be_canonical_utc_rendering() -> None:
    document = _document(researched_at="2026-12-11 05:00:00")
    assert type(_consume(document=document)) is CandidateResearchFailure
    document = _document(researched_at="2026-12-11T05:00:00+00:00")
    assert type(_consume(document=document)) is CandidateResearchFailure


def test_market_id_must_be_nonempty() -> None:
    document = _document(market_id="")
    assert type(_consume(document=document)) is CandidateResearchFailure


# --- exact attribution ---


def test_record_bound_to_a_different_market_fails() -> None:
    result = _consume(expected_market_id="mkt-other")
    assert type(result) is CandidateResearchFailure
    assert result.kind is CandidateResearchFailureKind.BAD_DOCUMENT


def test_record_constructor_rejects_bad_producer() -> None:
    with pytest.raises(ValueError):
        CandidateResearchRecord(
            document=_document(),
            producer="not-a-producer",  # type: ignore[arg-type]
            artifact_type=ARTIFACT_TYPE,
            recorded_at=RECORDED_AT,
        )


def test_record_constructor_rejects_unpinned_artifact_type() -> None:
    with pytest.raises(ValueError):
        CandidateResearchRecord(
            document=_document(),
            producer=PRODUCER,
            artifact_type="unpinned",
            recorded_at=RECORDED_AT,
        )


def test_record_constructor_rejects_naive_recorded_at() -> None:
    with pytest.raises(ValueError):
        CandidateResearchRecord(
            document=_document(),
            producer=PRODUCER,
            artifact_type=ARTIFACT_TYPE,
            recorded_at=datetime(2026, 12, 11, 6, 0),
        )


def test_producer_identity_rejects_bad_lifecycle() -> None:
    with pytest.raises(ValueError):
        ProducerIdentity(source="s", strategy_id="t", lifecycle="active")  # type: ignore[arg-type]


def test_producer_identity_rejects_empty_source() -> None:
    with pytest.raises(ValueError):
        ProducerIdentity(
            source="", strategy_id="t", lifecycle=ProducerStrategyLifecycle.ACTIVE
        )


# --- the #650 invariant: lifecycle independence ---


@pytest.mark.parametrize(
    "lifecycle",
    [
        ProducerStrategyLifecycle.ACTIVE,
        ProducerStrategyLifecycle.SHADOW,
        ProducerStrategyLifecycle.RETIRED,
    ],
)
def test_valid_output_survives_every_producer_lifecycle(
    lifecycle: ProducerStrategyLifecycle,
) -> None:
    lifecycle_producer = ProducerIdentity(
        source=PRODUCER.source,
        strategy_id=PRODUCER.strategy_id,
        lifecycle=lifecycle,
    )
    result = _assert_success(_consume(producer=lifecycle_producer))
    assert result.record.producer.lifecycle is lifecycle


def test_the_same_document_succeeds_before_and_after_lifecycle_change() -> None:
    payload = _render(_document())
    before = _assert_success(_consume(payload=payload))
    after = _assert_success(
        _consume(
            payload=payload,
            producer=ProducerIdentity(
                source=PRODUCER.source,
                strategy_id=PRODUCER.strategy_id,
                lifecycle=ProducerStrategyLifecycle.RETIRED,
            ),
        )
    )
    assert before.record.document == after.record.document
    assert before.complete is after.complete


def test_completeness_verdict_reads_no_workflow_stage_or_sibling() -> None:
    # The projection is derived from the record alone: consuming with
    # zero workflow objects in scope at all.
    result = consume_candidate_research(
        _render(_document()),
        producer=PRODUCER,
        artifact_type=ARTIFACT_TYPE,
        recorded_at=RECORDED_AT,
        expected_market_id=MARKET_ID,
    )
    _assert_success(result)


# --- module hygiene ---


def test_contract_versions_are_pinned() -> None:
    assert CANDIDATE_RESEARCH_RESULT_CONTRACT_VERSION == 1
    assert CANDIDATE_RESEARCH_SCHEMA_VERSION == 2
    assert CANDIDATE_RESEARCH_ARTIFACT_TYPES == frozenset(
        {"per-candidate-research-forecast"}
    )


def test_module_is_architecture_decoupled_from_l014() -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "decision_evidence" not in source
    assert "DecisionEvidence" not in source


def test_module_never_imports_or_runs_the_v2_backfill() -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "import scripts" not in source
    assert "subprocess" not in source
    assert "scripts.t24" not in source


def test_result_dataclass_validates_shapes() -> None:
    with pytest.raises(ValueError):
        CandidateResearchResult(record="x", complete=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CandidateResearchResult(record=None, complete="yes")  # type: ignore[arg-type]


def test_bad_bytes_yield_the_typed_failure_not_an_exception() -> None:
    result = _consume(payload=b"\xff")
    assert type(result) is CandidateResearchFailure
    assert result.kind is CandidateResearchFailureKind.BAD_BYTES
    result = _consume(payload=b"{")
    assert type(result) is CandidateResearchFailure
    assert result.kind is CandidateResearchFailureKind.BAD_BYTES
