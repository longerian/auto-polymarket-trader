"""Shared provider-ingestion infrastructure (issue #126 Phase B).

Deliberately small and dependency-light:

- :func:`http_fetch_text` — the ONLY network entry point of the
  football package (httpx, a pinned project dependency; no new deps).
  Any transport-level failure is wrapped in :class:`ProviderFetchError`
  so every adapter fails closed with one exception type.
- :func:`raw_payload_hash` — sha256 over the exact raw bytes we
  received; this is the hash recorded on every observation
  (Phase A provenance contract) and stamped into frozen raw files.
- :func:`persist_raw_artifact` — write-once raw payload archive under
  ``data/football/raw/<provider>/`` (issue #126 §二 layout). Artifacts
  are immutable evidence: same bytes = idempotent NOOP, different
  bytes under the same name = conflict (never silently overwritten).
- :class:`IngestOutcome` — per-source observable result so callers can
  answer "what happened" (fresh/stale/unavailable/fetch_failed counts)
  without exceptions crossing provider boundaries.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

#: Injectable transport: url -> raw payload (bytes from the real
#: network boundary, or str from hermetic test fakes).
Fetch = Callable[[str], "str | bytes"]

#: Default HTTP timeout for keyless free sources (seconds).
PROVIDER_HTTP_TIMEOUT = 20.0

#: Canonical User-Agent identifying this repo's ingestion client.
PROVIDER_USER_AGENT = "auto-polymarket-trader/football-ingestion (+issue #126 Phase B)"


class ProviderFetchError(RuntimeError):
    """A provider fetch failed (network / HTTP status / bad payload).

    Fail-closed: adapters raise this instead of returning partial or
    fabricated data. Callers that want partial progress record an
    explicit ``fetch_failed`` observation and move on — a provider
    outage never blocks the main workflow (#138 Stage 3 Done Gate).
    """


class ProviderDataError(ProviderFetchError):
    """A successfully fetched payload failed schema/normalization.

    PR #141 review 5493798191 P0-3: an adapter-scoped fail-closed
    error for payload content problems (malformed rows, unparsable
    values) raised AFTER a successful transport fetch. Subclassing
    :class:`ProviderFetchError` means every existing catch site (the
    orchestrator's provider isolation, tests) keeps working — a data
    defect in ONE provider can never escape its boundary and block
    the remaining providers.
    """


class RawArtifactConflictError(RuntimeError):
    """A raw artifact with the same name but different bytes exists."""


class RawArtifactIntegrityError(RuntimeError):
    """A raw artifact's on-disk bytes no longer match its name hash.

    Issue #205: evidence files are content-stamped
    ``<division>-<season>-<hash8>.csv`` where ``hash8`` is the first
    8 hex chars of the sha256 over the exact persisted bytes. A
    mismatch means the file was rewritten after the fact (observed
    in the wild: a text-mode rewrite normalized CRLF to LF across
    all 30 football-data CSVs) — an append-only evidence breach.
    """


# quarantine directory name (kept inside the provider dir, dot-prefixed
# so a naive provider glob never treats quarantined files as evidence)
RAW_QUARANTINE_DIRNAME = ".quarantine"


def raw_artifact_name_hash(path: str | Path) -> str | None:
    """Extract the trailing ``-<hash8>`` stamp from an artifact name.

    Returns ``None`` when the name carries no recognizable 8-hex
    content stamp (legacy or foreign naming).
    """
    stem = Path(path).stem
    candidate = stem.rsplit("-", 1)[-1]
    if len(candidate) == 8 and all(c in "0123456789abcdef" for c in candidate):
        return candidate
    return None


def scan_raw_integrity(
    raw_root: str | Path,
) -> list[tuple[Path, str | None, str, bool]]:
    """Verify raw artifacts (stamped or not) against their own bytes.

    Returns ``(path, name_hash8, actual_hash8, ok)`` tuples for every
    regular file directly under ``<raw_root>/<provider>/``. Stamped
    names are compared hash-to-bytes; unstamped names are reported
    with ``name_hash8=None`` and ``ok=False`` (cannot prove integrity
    → treat as violation). Symlinked provider directories and
    symlinked files are skipped: the audit surface stays inside
    raw_root (issue #205 review P3-2).
    """
    results: list[tuple[Path, str | None, str, bool]] = []
    root = Path(raw_root)
    if not root.is_dir():
        return results
    for provider_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        if (
            provider_dir.name == RAW_QUARANTINE_DIRNAME
            or provider_dir.is_symlink()
        ):
            continue
        for artifact in sorted(provider_dir.glob("*")):
            if (
                artifact.is_symlink()
                or not artifact.is_file()
                or artifact.name.startswith(".")
            ):
                continue
            actual = hashlib.sha256(artifact.read_bytes()).hexdigest()[:8]
            stamped = raw_artifact_name_hash(artifact)
            ok = stamped is not None and stamped == actual
            results.append((artifact, stamped, actual, ok))
    return results


_QUARANTINE_LABEL_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")


def quarantine_raw_artifacts(
    raw_root: str | Path,
    mismatches: list[Path],
    *,
    label: str,
) -> list[Path]:
    """Move violated evidence into a labeled quarantine folder.

    Quarantine NEVER deletes: files move to
    ``<raw_root>/<provider>/.quarantine/<label>/<name>`` so a later
    re-fetch can re-persist the canonical bytes under the original
    name while the tampered copy stays auditable (issue #205).

    Defense in depth (issue #205 review P2-1): every candidate is
    RE-VERIFIED here — it must live directly under
    ``<raw_root>/<provider>/`` AND its on-disk bytes must actually
    violate its name stamp. Quarantining a pristine artifact (which
    would free the original name for a different-bytes re-persist —
    a hand-rolled append-only bypass) raises instead of moving.

    Two-phase (review P3-3): ALL destinations are conflict-checked
    BEFORE the first move, so a collision aborts with zero files
    moved (no partial quarantine behind).
    """
    if label in (".", "..") or not _QUARANTINE_LABEL_PATTERN.fullmatch(label):
        raise RawArtifactIntegrityError(
            f"quarantine label contains forbidden characters: {label!r}"
        )
    root = Path(raw_root).resolve()
    candidates: list[tuple[Path, Path]] = []
    for path in mismatches:
        path = Path(path)
        provider_dir = path.parent
        if provider_dir.parent.resolve() != root:
            raise RawArtifactIntegrityError(
                f"refusing to quarantine artifact outside raw root: {path}"
            )
        actual = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
        stamped = raw_artifact_name_hash(path)
        if stamped is not None and stamped == actual:
            raise RawArtifactIntegrityError(
                f"refusing to quarantine pristine artifact {path} "
                f"(name_hash8={stamped} matches bytes; moving it would "
                "free the name for a different-bytes re-persist — an "
                "append-only bypass)"
            )
        destination = provider_dir / RAW_QUARANTINE_DIRNAME / label / path.name
        if destination.exists():
            raise RawArtifactIntegrityError(
                f"quarantine destination already exists: {destination}"
            )
        candidates.append((path, destination))
    moved: list[Path] = []
    for path, destination in candidates:
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.replace(destination)
        except OSError as exc:
            raise RawArtifactIntegrityError(
                f"failed to move {path} into quarantine: {exc}"
            ) from exc
        moved.append(destination)
    return moved


def _decode_response_body(body: bytes) -> str:
    """Decode raw response bytes for text parsing (PR #141 P1-1).

    Hashing/provenance always uses the exact raw BYTES; this decode
    exists only for CSV/JSON parsing. UTF-8 first, Latin-1 fallback
    (Football-Data season CSVs historically contain Latin-1 team
    name bytes), so a non-UTF-8 payload parses instead of exploding.
    """
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("latin-1")


def http_fetch_bytes(url: str, *, timeout: float = PROVIDER_HTTP_TIMEOUT) -> bytes:
    """GET a URL and return the response body as exact raw bytes.

    The real-network entry point of the football package (PR #141
    review P1-1: provenance hashes must cover the bytes we actually
    received, never a decoded-then-re-encoded approximation).
    Raises :class:`ProviderFetchError` on transport errors and on any
    non-2xx status.
    """
    import httpx

    try:
        response = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": PROVIDER_USER_AGENT},
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProviderFetchError(f"GET {url} failed: {exc}") from exc
    return response.content


def http_fetch_text(url: str, *, timeout: float = PROVIDER_HTTP_TIMEOUT) -> str:
    """GET a URL and return the response body as decoded text."""
    return _decode_response_body(http_fetch_bytes(url, timeout=timeout))


def _as_bytes(payload: str | bytes) -> bytes:
    """Normalize an injectable transport result to exact bytes.

    Hermetic fakes hand us ``str`` (UTF-8 by definition); the real
    network path hands us the response's exact bytes.
    """
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return bytes(payload)


def payload_text(payload: str | bytes) -> str:
    """Decode a str|bytes transport payload for parsing (P1-1)."""
    if isinstance(payload, str):
        return payload
    return _decode_response_body(payload)


def raw_payload_hash(payload: str | bytes) -> str:
    """Canonical ``sha256:<hex>`` over the exact raw payload.

    PR #141 review P1-1: when the network boundary returns bytes,
    those EXACT bytes are hashed (no decode/re-encode round trip);
    injected ``str`` payloads hash as UTF-8 (their canonical bytes).
    """
    return "sha256:" + hashlib.sha256(_as_bytes(payload)).hexdigest()


def persist_raw_artifact(
    raw_root: str | Path,
    provider: str,
    payload: str | bytes,
    *,
    name: str,
) -> Path:
    """Write-once raw payload archive (issue #126 §二 layout).

    Layout: ``<raw_root>/<provider>/<name>`` where ``name`` should be
    content-stamped by the caller (e.g. ``E0-2526-<hash8>.csv``) so
    re-fetches with changed payloads create NEW evidence files rather
    than rewriting history. Same path + same bytes = idempotent NOOP;
    same path + different bytes = :class:`RawArtifactConflictError`.
    """
    destination = Path(raw_root) / provider / name
    payload_bytes = _as_bytes(payload)
    if destination.exists():
        if destination.read_bytes() == payload_bytes:
            return destination
        raise RawArtifactConflictError(
            f"refusing to overwrite raw artifact {destination} with "
            "different bytes (raw provider payloads are append-only "
            "evidence, issue #126)"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.parent / f".{destination.name}.tmp"
    tmp.write_bytes(payload_bytes)
    tmp.replace(destination)
    return destination


@dataclass
class IngestOutcome:
    """Observable per-source ingest result (#138 Stage 3 Done Gate).

    ``status`` mirrors the Phase A ``source_status`` vocabulary so
    freshness / failure semantics are observable in ONE language.
    """

    provider: str
    source: str
    status: str  # 'fresh' | 'stale' | 'unavailable' | 'fetch_failed'
    fixtures_written: int = 0
    fixtures_validated: int = 0  # dry-run would-write count (0 otherwise)
    teams_written: int = 0
    observations_recorded: int = 0
    raw_artifact: str | None = None
    error: str | None = None
    notes: list[str] = field(default_factory=list)

    def fail(self, error: str) -> IngestOutcome:
        self.status = "fetch_failed"
        self.error = error
        return self


__all__ = [
    "Fetch",
    "IngestOutcome",
    "PROVIDER_HTTP_TIMEOUT",
    "PROVIDER_USER_AGENT",
    "ProviderDataError",
    "ProviderFetchError",
    "RawArtifactConflictError",
    "RawArtifactIntegrityError",
    "RAW_QUARANTINE_DIRNAME",
    "http_fetch_bytes",
    "http_fetch_text",
    "payload_text",
    "persist_raw_artifact",
    "quarantine_raw_artifacts",
    "raw_artifact_name_hash",
    "raw_payload_hash",
    "scan_raw_integrity",
]
