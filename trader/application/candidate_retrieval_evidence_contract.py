"""V3-09A6 typed retrieval-evidence contract for candidate research.

A narrow additive, purely synthetic contract: one retrieval artifact is a
typed (source, retrieved_at canonical UTC, content bytes strictly decoded,
sha256 hex digest computed and pinned to the artifact), collected into a
list-of-records container that rejects duplicate digests and orders records
by (retrieved_at, digest). Disposition FOUNDATION: it defines the shape of
one retrieval observation and nothing else.

This module does NOT capture real retrievals, verify producer identity or
provenance, persist or read anything (no store, no files, no network), and
does not join artifacts into decisions, research results, or replay.
Failures are typed fixed-text outcomes that never echo bytes or inputs.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

#: Pinned contract version for the retrieval-evidence record family.
RETRIEVAL_EVIDENCE_CONTRACT_VERSION = "v1"

#: Pinned vocabulary of retrieval sources this contract admits.
RETRIEVAL_SOURCES: frozenset[str] = frozenset(
    {
        "document",
        "news",
        "market_page",
    }
)

#: Fixed-text reason when content bytes are not strictly UTF-8 decodable.
REASON_CONTENT_NOT_STRICT_UTF8 = "retrieved content is not strict utf-8"

#: Fixed-text reason when a digest duplicates one already collected.
REASON_DUPLICATE_DIGEST = "retrieval artifact digest already collected"


class RetrievalArtifactStatus(StrEnum):
    """One typed admission verdict for a candidate retrieval artifact."""

    ADMITTED = "admitted"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class RetrievalArtifact:
    """One admitted retrieval artifact with a pinned digest.

    `retrieved_at` is canonical UTC (naive datetimes and non-UTC offsets
    are rejected). `content` is strictly decoded text; `sha256` is the
    hex digest of the raw bytes, computed by this contract and pinned to
    the record, never accepted from the caller.
    """

    source: str
    retrieved_at: datetime
    content: str
    sha256: str

    def __post_init__(self) -> None:
        if type(self.source) is not str or self.source not in RETRIEVAL_SOURCES:
            raise ValueError(
                "source must be a member of the pinned retrieval vocabulary"
            )
        if (
            type(self.retrieved_at) is not datetime
            or self.retrieved_at.tzinfo is not UTC
        ):
            raise ValueError("retrieved_at must be an aware datetime in UTC")
        if type(self.content) is not str:
            raise ValueError("content must be strictly decoded text")
        if (
            type(self.sha256) is not str
            or len(self.sha256) != 64
            or not self.sha256.isascii()
            or any(c not in "0123456789abcdef" for c in self.sha256)
        ):
            raise ValueError("sha256 must be a hex digest computed by this contract")


@dataclass(frozen=True, slots=True)
class RetrievalEvidenceRecord:
    """One typed outcome of offering an artifact to the container.

    Fail-closed: a rejected record carries no artifact and exactly one
    fixed-text reason; an admitted record carries the artifact and no
    reason. Reasons never echo bytes or inputs.
    """

    status: RetrievalArtifactStatus
    artifact: RetrievalArtifact | None
    reason: str | None

    def __post_init__(self) -> None:
        if type(self.status) is not RetrievalArtifactStatus:
            raise ValueError("status must be a RetrievalArtifactStatus member")
        if self.status is RetrievalArtifactStatus.ADMITTED:
            if type(self.artifact) is not RetrievalArtifact or self.reason is not None:
                raise ValueError(
                    "an admitted record carries the artifact and no reason"
                )
        elif self.status is RetrievalArtifactStatus.REJECTED:
            if (
                self.artifact is not None
                or type(self.reason) is not str
                or not self.reason
            ):
                raise ValueError("a rejected record carries no artifact and one reason")


class RetrievalEvidenceContract:
    """A list-of-records container of admitted retrieval artifacts.

    In-memory only: no store writes, no file reads, no network, no V2
    production imports. Duplicate digests are rejected with one typed
    fixed-text outcome; collected records are ordered by
    (retrieved_at, digest). Digests are always computed by this contract.
    """

    __slots__ = ("_records",)

    def __init__(self) -> None:
        self._records: list[RetrievalArtifact] = []

    def __len__(self) -> int:
        return len(self._records)

    def records(self) -> tuple[RetrievalArtifact, ...]:
        """Return collected artifacts ordered by (retrieved_at, digest)."""

        return tuple(
            sorted(self._records, key=lambda item: (item.retrieved_at, item.sha256))
        )

    def collect(
        self,
        source: object,
        retrieved_at: object,
        content_bytes: object,
    ) -> RetrievalEvidenceRecord:
        """Strictly decode, digest, and admit one artifact, or reject it.

        The bytes are decoded strictly at this trust boundary: non-UTF-8,
        BOM-prefixed, and surrogate-carrying inputs are rejected with one
        typed fixed-text reason that never echoes the bytes. Wrong input
        types raise `TypeError`/`ValueError` before any work.
        """

        if type(source) is not str or source not in RETRIEVAL_SOURCES:
            raise ValueError(
                "source must be a member of the pinned retrieval vocabulary"
            )
        if type(retrieved_at) is not datetime or retrieved_at.tzinfo is not UTC:
            raise ValueError("retrieved_at must be an aware datetime in UTC")
        if type(content_bytes) is not bytes:
            raise TypeError("content_bytes must be bytes")
        try:
            content = content_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            return RetrievalEvidenceRecord(
                status=RetrievalArtifactStatus.REJECTED,
                artifact=None,
                reason=REASON_CONTENT_NOT_STRICT_UTF8,
            )
        if content.startswith("\ufeff") or any(
            0xD800 <= ord(character) <= 0xDFFF for character in content
        ):
            # A strict decode cannot produce surrogates; this arm guards the
            # BOM form of unmarked encodings, which is not strict UTF-8 text.
            return RetrievalEvidenceRecord(
                status=RetrievalArtifactStatus.REJECTED,
                artifact=None,
                reason=REASON_CONTENT_NOT_STRICT_UTF8,
            )
        digest = hashlib.sha256(content_bytes).hexdigest()
        if any(item.sha256 == digest for item in self._records):
            return RetrievalEvidenceRecord(
                status=RetrievalArtifactStatus.REJECTED,
                artifact=None,
                reason=REASON_DUPLICATE_DIGEST,
            )
        artifact = RetrievalArtifact(
            source=source,
            retrieved_at=retrieved_at,
            content=content,
            sha256=digest,
        )
        self._records.append(artifact)
        return RetrievalEvidenceRecord(
            status=RetrievalArtifactStatus.ADMITTED,
            artifact=artifact,
            reason=None,
        )
