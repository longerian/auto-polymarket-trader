"""V3-09A6: typed feature snapshot contract tests.

Synthetic in-memory coverage: the canonical render round-trips the
strict decoder with the pinned vocabulary; each failure kind (float,
duplicate key, non-UTF-8, surrogate, unknown field, missing field,
drifted schema version) is one typed rejected outcome with fixed text;
market attribution accepts an exact match and rejects a mismatch; the
dataclass invariants reject contradictory shapes; the pinned constants
stay decoupled from V2 and from the sibling V3-09A5 module.
"""

import json

import pytest

from trader.application import candidate_feature_snapshot_contract as _snapshot_module
from trader.application.candidate_feature_snapshot_contract import (
    FEATURE_SNAPSHOT_FIELD_VOCABULARY,
    FEATURE_SNAPSHOT_REQUIRED_FIELDS,
    FEATURE_SNAPSHOT_SCHEMA_VERSION,
    REASON_ATTRIBUTION_CONFIRMED,
    REASON_MARKET_MISMATCH,
    REASON_MISSING_FIELD,
    REASON_SCHEMA_VERSION_MISMATCH,
    REASON_UNDECODABLE_SNAPSHOT,
    REASON_UNKNOWN_FIELD,
    FeatureSnapshotContract,
    SnapshotValidation,
    SnapshotValidationStatus,
    check_market_attribution,
    decode_feature_snapshot_document,
    render_feature_snapshot_document,
)


@pytest.fixture
def contract() -> FeatureSnapshotContract:
    return FeatureSnapshotContract(
        market_id="mkt-09a6",
        captured_at="2026-12-12T04:00:00Z",
        fields=FEATURE_SNAPSHOT_REQUIRED_FIELDS,
        feature_values={"prob": 1, "volume": 0},
    )


def _document(**overrides: object) -> bytes:
    document: dict[str, object] = {
        "schema_version": FEATURE_SNAPSHOT_SCHEMA_VERSION,
        "market_id": "mkt-09a6",
        "captured_at": "2026-12-12T04:00:00Z",
        "feature_values": {"prob": 1, "volume": 0},
    }
    document.update(overrides)
    return json.dumps(document).encode("utf-8")


def test_canonical_render_round_trips_strict_decode(
    contract: FeatureSnapshotContract,
) -> None:
    payload = render_feature_snapshot_document(contract)
    validation = decode_feature_snapshot_document(payload)
    assert validation.status is SnapshotValidationStatus.ACCEPTED
    assert validation.field_set == frozenset(
        {"schema_version", "market_id", "captured_at", "feature_values"}
    )
    assert validation.reasons == ("pinned feature snapshot contract satisfied",)
    assert render_feature_snapshot_document(contract) == payload


def test_float_value_is_rejected() -> None:
    bad = (
        b'{"schema_version":"'
        + FEATURE_SNAPSHOT_SCHEMA_VERSION.encode()
        + b'","market_id":"mkt-09a6","captured_at":"t",'
        + b'"feature_values":{"p":1.5}}'
    )
    validation = decode_feature_snapshot_document(bad)
    assert validation.status is SnapshotValidationStatus.REJECTED
    assert validation.field_set is None
    assert validation.reasons == (REASON_UNDECODABLE_SNAPSHOT,)


def test_duplicate_key_is_rejected() -> None:
    bad = (
        b'{"market_id":"mkt-09a6","market_id":"other",'
        + b'"schema_version":"'
        + FEATURE_SNAPSHOT_SCHEMA_VERSION.encode()
        + b'","captured_at":"t","feature_values":{}}'
    )
    validation = decode_feature_snapshot_document(bad)
    assert validation.status is SnapshotValidationStatus.REJECTED
    assert validation.reasons == (REASON_UNDECODABLE_SNAPSHOT,)


def test_non_utf8_and_surrogate_are_rejected() -> None:
    validation = decode_feature_snapshot_document(b'{"market_id":"\xff"}')
    assert validation.status is SnapshotValidationStatus.REJECTED
    assert validation.reasons == (REASON_UNDECODABLE_SNAPSHOT,)
    surrogate = (
        b'{"market_id":"\ud800","schema_version":"'
        + FEATURE_SNAPSHOT_SCHEMA_VERSION.encode()
        + b'","captured_at":"t","feature_values":{}}'
    )
    validation = decode_feature_snapshot_document(surrogate)
    assert validation.status is SnapshotValidationStatus.REJECTED
    assert validation.reasons == (REASON_UNDECODABLE_SNAPSHOT,)


def test_unknown_missing_and_version_mismatch_are_rejected() -> None:
    validation = decode_feature_snapshot_document(_document(unexpected="x"))
    assert validation.status is SnapshotValidationStatus.REJECTED
    assert validation.reasons == (REASON_UNKNOWN_FIELD,)
    missing = json.dumps(
        {
            "schema_version": FEATURE_SNAPSHOT_SCHEMA_VERSION,
            "market_id": "mkt-09a6",
        }
    ).encode()
    validation = decode_feature_snapshot_document(missing)
    assert validation.reasons == (REASON_MISSING_FIELD,)
    validation = decode_feature_snapshot_document(_document(schema_version="v2"))
    assert validation.reasons == (REASON_SCHEMA_VERSION_MISMATCH,)


def test_attribution_is_exact(contract: FeatureSnapshotContract) -> None:
    accepted = check_market_attribution(contract, "mkt-09a6")
    assert accepted.status is SnapshotValidationStatus.ACCEPTED
    assert accepted.field_set == contract.fields
    assert accepted.reasons == (REASON_ATTRIBUTION_CONFIRMED,)
    rejected = check_market_attribution(contract, "mkt-other")
    assert rejected.status is SnapshotValidationStatus.REJECTED
    assert rejected.field_set is None
    assert rejected.reasons == (REASON_MARKET_MISMATCH,)
    with pytest.raises(ValueError):
        check_market_attribution(contract, "")
    with pytest.raises(ValueError):
        check_market_attribution("not-a-contract", "mkt-09a6")  # type: ignore[arg-type]


def test_contract_invariants_reject_contradictions() -> None:
    with pytest.raises(ValueError):
        FeatureSnapshotContract(
            market_id="",
            captured_at="t",
            fields=FEATURE_SNAPSHOT_REQUIRED_FIELDS,
            feature_values={},
        )
    with pytest.raises(ValueError):
        FeatureSnapshotContract(
            market_id="mkt",
            captured_at="t",
            fields=frozenset({"schema_version"}),
            feature_values={},
        )
    with pytest.raises(ValueError):
        FeatureSnapshotContract(
            market_id="mkt",
            captured_at="t",
            fields=frozenset(
                {"schema_version", "market_id", "captured_at", "feature_values", "nope"}
            ),
            feature_values={},
        )
    with pytest.raises(ValueError):
        FeatureSnapshotContract(
            market_id="mkt",
            captured_at="t",
            fields=FEATURE_SNAPSHOT_REQUIRED_FIELDS,
            feature_values={"p": True},
        )
    with pytest.raises(ValueError):
        SnapshotValidation(
            status=SnapshotValidationStatus.ACCEPTED,
            field_set=None,
            reasons=("r",),
        )
    with pytest.raises(ValueError):
        SnapshotValidation(
            status=SnapshotValidationStatus.REJECTED,
            field_set=frozenset(),
            reasons=(),
        )


def test_decode_type_check_and_pinned_constants() -> None:
    with pytest.raises(TypeError):
        decode_feature_snapshot_document("not-bytes")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        render_feature_snapshot_document("not-a-contract")  # type: ignore[arg-type]
    assert FEATURE_SNAPSHOT_SCHEMA_VERSION == "v3-09a6-feature-snapshot-v1"
    assert FEATURE_SNAPSHOT_FIELD_VOCABULARY == frozenset(
        {"schema_version", "market_id", "event_id", "captured_at", "feature_values"}
    )
    assert FEATURE_SNAPSHOT_REQUIRED_FIELDS <= FEATURE_SNAPSHOT_FIELD_VOCABULARY

    import ast
    from pathlib import Path as _Path

    module_source = _snapshot_module.__file__
    source = _Path(module_source).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    } | {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert imported
    assert not any(
        name.startswith("trader.") and ("v2" in name or "research_v2" in name)
        for name in imported
    )


def test_decode_rejects_nan_and_infinity_constants() -> None:
    for literal in ("NaN", "Infinity", "-Infinity"):
        payload = (
            '{"captured_at":"t","feature_values":{"a":'
            + literal
            + '},"market_id":"m","schema_version":"v3-09a6-feature-snapshot-v1"}'
        ).encode()
        validation = decode_feature_snapshot_document(payload)
        assert validation.status is SnapshotValidationStatus.REJECTED


def test_decode_rejects_non_conforming_value_shapes() -> None:
    base = (
        '{"captured_at":"t","feature_values":%s,'
        '"market_id":"m","schema_version":"v3-09a6-feature-snapshot-v1"}'
    )
    for values in (
        "[1]",
        '"{"x":1}"',
        '{"a":true}',
        '{"a":1.5}',
    ):
        validation = decode_feature_snapshot_document((base % values).encode())
        assert validation.status is SnapshotValidationStatus.REJECTED
    for doc in (
        '{"captured_at":"","feature_values":{},"market_id":"m","schema_version":"v3-09a6-feature-snapshot-v1"}',
        '{"captured_at":"t","feature_values":{},"market_id":"","schema_version":"v3-09a6-feature-snapshot-v1"}',
        '{"captured_at":123,"feature_values":{},"market_id":"m","schema_version":"v3-09a6-feature-snapshot-v1"}',
    ):
        validation = decode_feature_snapshot_document(doc.encode())
        assert validation.status is SnapshotValidationStatus.REJECTED
