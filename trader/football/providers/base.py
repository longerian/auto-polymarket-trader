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
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

#: Injectable transport: url -> raw text. Hermetic tests fake this.
Fetch = Callable[[str], str]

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


class RawArtifactConflictError(RuntimeError):
    """A raw artifact with the same name but different bytes exists."""


def http_fetch_text(url: str, *, timeout: float = PROVIDER_HTTP_TIMEOUT) -> str:
    """GET a URL and return the response body as text.

    The single real-network entry point of the football package.
    Raises :class:`ProviderFetchError` on connection/transport errors
    and on any non-2xx status.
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
    return response.text


def raw_payload_hash(text: str) -> str:
    """Canonical ``sha256:<hex>`` over the exact raw payload text."""
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def persist_raw_artifact(
    raw_root: str | Path,
    provider: str,
    text: str,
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
    payload = text.encode("utf-8")
    if destination.exists():
        if destination.read_bytes() == payload:
            return destination
        raise RawArtifactConflictError(
            f"refusing to overwrite raw artifact {destination} with "
            "different bytes (raw provider payloads are append-only "
            "evidence, issue #126)"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.parent / f".{destination.name}.tmp"
    tmp.write_bytes(payload)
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
    "ProviderFetchError",
    "RawArtifactConflictError",
    "http_fetch_text",
    "persist_raw_artifact",
    "raw_payload_hash",
]
