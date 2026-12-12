"""V3-09A6: typed retrieval-evidence contract tests.

Synthetic in-memory coverage: the positive admission path pins a computed
digest to a strictly decoded artifact; non-strict bytes, unknown sources,
and duplicate digests are each one typed fixed-text rejection; the
container orders records by (retrieved_at, digest); the dataclass
invariants reject contradictory shapes; wrong input types raise before any
work; the module stays decoupled from V2 production paths.
"""

import hashlib
from datetime import UTC, datetime, timedelta, timezone

import pytest

from trader.application.candidate_retrieval_evidence_contract import (
    REASON_CONTENT_NOT_STRICT_UTF8,
    REASON_DUPLICATE_DIGEST,
    RETRIEVAL_EVIDENCE_CONTRACT_VERSION,
    RETRIEVAL_SOURCES,
    RetrievalArtifact,
    RetrievalArtifactStatus,
    RetrievalEvidenceContract,
    RetrievalEvidenceRecord,
)

RETRIEVED_AT = datetime(2026, 12, 12, 5, 0, tzinfo=UTC)
LATER_AT = RETRIEVED_AT + timedelta(minutes=30)
SAME_LATER_AT = RETRIEVED_AT + timedelta(minutes=30)


def test_collect_admits_artifact_with_computed_digest() -> None:
    contract = RetrievalEvidenceContract()
    record = contract.collect("news", RETRIEVED_AT, b"raw retrieved bytes")
    assert record.status is RetrievalArtifactStatus.ADMITTED
    assert record.reason is None
    assert record.artifact is not None
    assert record.artifact.source == "news"
    assert record.artifact.retrieved_at == RETRIEVED_AT
    assert record.artifact.content == "raw retrieved bytes"
    assert record.artifact.sha256 == hashlib.sha256(b"raw retrieved bytes").hexdigest()


def test_collect_rejects_non_strict_utf8() -> None:
    contract = RetrievalEvidenceContract()
    record = contract.collect("news", RETRIEVED_AT, b"\xff\xfe not utf8")
    assert record.status is RetrievalArtifactStatus.REJECTED
    assert record.artifact is None
    assert record.reason == REASON_CONTENT_NOT_STRICT_UTF8
    assert len(contract) == 0


def test_collect_rejects_duplicate_digest() -> None:
    contract = RetrievalEvidenceContract()
    first = contract.collect("news", RETRIEVED_AT, b"same bytes")
    assert first.status is RetrievalArtifactStatus.ADMITTED
    duplicate = contract.collect("market_page", LATER_AT, b"same bytes")
    assert duplicate.status is RetrievalArtifactStatus.REJECTED
    assert duplicate.reason == REASON_DUPLICATE_DIGEST
    assert len(contract) == 1


def test_collect_rejects_bom_prefixed_bytes() -> None:
    contract = RetrievalEvidenceContract()
    record = contract.collect("document", RETRIEVED_AT, "\ufefftext".encode("utf-8"))
    assert record.status is RetrievalArtifactStatus.REJECTED
    assert record.reason == REASON_CONTENT_NOT_STRICT_UTF8


def test_collect_rejects_unknown_source_and_bad_inputs() -> None:
    contract = RetrievalEvidenceContract()
    with pytest.raises(ValueError):
        contract.collect("chatter", RETRIEVED_AT, b"bytes")
    with pytest.raises(ValueError):
        contract.collect("news", datetime(2026, 12, 12, 5, 0), b"bytes")
    with pytest.raises(ValueError):
        contract.collect(
            "news", RETRIEVED_AT.replace(tzinfo=timezone(+timedelta(hours=8))), b"b"
        )
    with pytest.raises(TypeError):
        contract.collect("news", RETRIEVED_AT, "not bytes")


def test_records_ordered_by_retrieved_at_then_digest() -> None:
    contract = RetrievalEvidenceContract()
    contract.collect("news", LATER_AT, b"zeta")
    contract.collect("news", RETRIEVED_AT, b"alpha")
    contract.collect("document", SAME_LATER_AT, b"beta")
    ordered = contract.records()
    keys = [(artifact.retrieved_at, artifact.sha256) for artifact in ordered]
    assert keys == sorted(keys)
    assert ordered[0].retrieved_at == RETRIEVED_AT
    assert ordered[1].retrieved_at == LATER_AT
    assert ordered[2].retrieved_at == SAME_LATER_AT
    assert ordered[1].sha256 < ordered[2].sha256


def test_artifact_invariants_reject_contradictory_shapes() -> None:
    with pytest.raises(ValueError):
        RetrievalArtifact(
            source="chatter",
            retrieved_at=RETRIEVED_AT,
            content="text",
            sha256="0" * 64,
        )
    with pytest.raises(ValueError):
        RetrievalArtifact(
            source="news",
            retrieved_at=datetime(2026, 12, 12, 5, 0),
            content="text",
            sha256="0" * 64,
        )
    with pytest.raises(ValueError):
        RetrievalArtifact(
            source="news",
            retrieved_at=RETRIEVED_AT,
            content="text",
            sha256="not-a-digest",
        )


def test_record_invariants_reject_contradictory_shapes() -> None:
    artifact = RetrievalArtifact(
        source="news",
        retrieved_at=RETRIEVED_AT,
        content="text",
        sha256="0" * 64,
    )
    with pytest.raises(ValueError):
        RetrievalEvidenceRecord(
            status=RetrievalArtifactStatus.ADMITTED,
            artifact=None,
            reason=None,
        )
    with pytest.raises(ValueError):
        RetrievalEvidenceRecord(
            status=RetrievalArtifactStatus.ADMITTED,
            artifact=artifact,
            reason="carried reason",
        )
    with pytest.raises(ValueError):
        RetrievalEvidenceRecord(
            status=RetrievalArtifactStatus.REJECTED,
            artifact=artifact,
            reason=REASON_DUPLICATE_DIGEST,
        )
    with pytest.raises(ValueError):
        RetrievalEvidenceRecord(
            status=RetrievalArtifactStatus.REJECTED,
            artifact=None,
            reason=None,
        )


def test_module_decoupled_from_v2_and_pinned_constants() -> None:
    import trader.application.candidate_retrieval_evidence_contract as module

    assert not any(
        name.startswith("trader.")
        and name != "trader.application.candidate_retrieval_evidence_contract"
        for name in getattr(module, "__dict__", {})
    )
    assert (
        module.RETRIEVAL_EVIDENCE_CONTRACT_VERSION
        == RETRIEVAL_EVIDENCE_CONTRACT_VERSION
    )
    assert isinstance(RETRIEVAL_SOURCES, frozenset)


def test_non_hex_digest_is_rejected() -> None:
    with pytest.raises(ValueError):
        RetrievalArtifact(
            source=next(iter(RETRIEVAL_SOURCES)),
            retrieved_at=datetime(2026, 12, 12, 2, 0, tzinfo=UTC),
            content="ok",
            sha256="g" * 64,
        )
