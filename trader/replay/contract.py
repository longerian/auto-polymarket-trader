"""Issue #236 PR-A §二: ReplayBundleV1 contract.

Defines the immutable decision replay bundle layout, the manifest
JSON Schema (mirrored at ``schemas/replay-bundle-v1/manifest.schema.json``)
and a bundle store with the semantics required by issue #236 §2.4:

- **write-once** — a finalized bundle file/manifest may never be
  overwritten;
- **content-addressed** — evidence blobs are stored under
  ``blobs/<xx>/<sha256>`` and addressed by hash;
- **idempotent** — finalizing the same bundle identity with the same
  bytes succeeds as a no-op;
- **conflict fail-closed** — same identity with different bytes raises
  :class:`BundleConflictError`; nothing is silently replaced.

PR-A delivers the contract, validator and store only. Decision-time
capture wiring (who calls :class:`BundleStore` in the T24/T2 path) is
PR-C and is intentionally absent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from trader.replay.readiness import REASON_CODES, ReadinessLevel

BUNDLE_SCHEMA_ID = "replay-bundle-v1"
SCHEMA_VERSION = 1

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA1_RE = re.compile(r"^[0-9a-f]{40}$")

#: Canonical bundle directory layout (issue #236 §二).
BUNDLE_LAYOUT: dict[str, str] = {
    "manifest": "manifest.json",
    "inputs": "inputs/",
    "outputs": "outputs/",
    "labels": "labels/",
    "context": "inputs/context/",
    "blobs": "blobs/",
}

#: Files that must never appear under ``inputs/`` (physical label
#: isolation, issue #236 §2.2).
FORBIDDEN_INPUT_ENTRIES = ("labels", "settlement.json")


class BundleConflictError(RuntimeError):
    """Same bundle identity with different bytes — fail closed."""


class BundleVerificationError(RuntimeError):
    """Bundle content does not match its manifest (tamper/corruption)."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(data: Any) -> str:
    """Deterministic JSON used for manifest identity comparison."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class BundleFileEntry(BaseModel):
    """One input/output file bound into the bundle manifest."""

    path: str = Field(..., description="bundle-relative POSIX path")
    bytes: int = Field(..., ge=0)
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def _no_abs_or_escape(cls, v: str) -> str:
        if v.startswith("/") or ".." in v.split("/") or v in ("", "."):
            raise ValueError(f"invalid bundle-relative path: {v!r}")
        if v.startswith("labels/") or v == "labels":
            # labels are tracked in the separate label manifest, not
            # the decision-time file list (issue #236 §2.2).
            raise ValueError("label files must not be listed as inputs/outputs")
        return v


class ModelProvenance(BaseModel):
    """Issue #236 §2.1: requested/effective model, fallback, attempt,
    dispatch/session identity and the *known* sampling parameters.

    Provider-default sampling must be the explicit string
    ``"provider_default"``, never ``null`` (issue #236 §2.1).
    """

    requested_model: str
    effective_model: str
    fallback_used: bool
    fallback_reason: str | None = None
    attempt: int = Field(..., ge=1)
    dispatch_id: str | None = None
    session_id: str | None = None
    sampling: dict[str, Any] = Field(
        default_factory=dict,
        description="known sampling params; unknown keys must carry "
        "the explicit value 'provider_default'",
    )

    @model_validator(mode="after")
    def _explicit_provider_defaults(self) -> Self:
        for key, value in self.sampling.items():
            if value is None:
                raise ValueError(
                    f"sampling.{key} must be 'provider_default', not null"
                )
        return self


class SnapshotRef(BaseModel):
    """Identity binding for a market/feature snapshot."""

    snapshot_id: int | str
    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")


class FeatureSnapshotRef(BaseModel):
    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    build_status: Literal["ok", "build_failed", "partial"]


class ReplayBundleManifestV1(BaseModel):
    """ReplayBundleV1 manifest (issue #236 §2.1 field list)."""

    schema_version: Literal[1] = SCHEMA_VERSION
    bundle_id: str = Field(..., min_length=1, pattern=r"^[A-Za-z0-9._:-]+$")
    market_id: str = Field(..., min_length=1)
    fixture_id: str | None = None
    workflow_id: str | None = None
    run_id: str | None = None
    candidate_key: str | None = None
    phase: Literal["T24", "T2"]
    decision_at: str
    decision_cutoff: str | None = None
    research_regime: str | None = None
    repo_sha: str = Field(..., pattern=r"^[0-9a-f]{40}$")
    config_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    prompt_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    research_schema_sha256: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    strategy_version: str | None = None
    strategy_implementation_generation: str | None = None
    model_provenance: ModelProvenance
    market_snapshot: SnapshotRef | None = None
    feature_snapshot: FeatureSnapshotRef | None = None
    files: list[BundleFileEntry] = Field(..., min_length=1)
    created_at: str
    finalized_at: str | None = None
    readiness_status: ReadinessLevel
    readiness_reasons: list[str] = Field(default_factory=list)

    @field_validator("readiness_reasons")
    @classmethod
    def _known_reason_codes(cls, v: list[str]) -> list[str]:
        unknown = set(v) - set(REASON_CODES)
        if unknown:
            raise ValueError(f"unknown readiness reason codes: {sorted(unknown)}")
        return sorted(set(v))

    @model_validator(mode="after")
    def _file_list_covers_references(self) -> Self:
        listed = {entry.path for entry in self.files}
        refs: list[str] = []
        if self.market_snapshot is not None:
            refs.append(self.market_snapshot.payload_path)
        if self.feature_snapshot is not None:
            refs.append(self.feature_snapshot.payload_path)
        missing = [r for r in refs if r not in listed]
        if missing:
            raise ValueError(
                f"snapshot payload paths not present in file list: {missing}"
            )
        if len(listed) != len(self.files):
            raise ValueError("duplicate paths in manifest file list")
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.model_dump(mode="json")).encode("utf-8")


class BundleStore:
    """Write-once, content-addressed bundle store.

    Layout under ``root``::

        root/
          replay-bundles/<bundle_id>/manifest.json + bundle files
          blobs/<xx>/<sha256>                       content-addressed evidence

    The store is intentionally a local-filesystem contract: no DB
    writes, no production paths, no network.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # -- content-addressed blobs ------------------------------------

    def blob_path(self, sha256: str) -> Path:
        if not _SHA256_RE.match(sha256):
            raise ValueError(f"not a sha256 hex digest: {sha256!r}")
        return self.root / "blobs" / sha256[:2] / sha256

    def write_blob(self, data: bytes) -> str:
        """Idempotently store *data*; returns its sha256."""
        digest = sha256_bytes(data)
        path = self.blob_path(digest)
        if path.exists():
            if sha256_file(path) != digest:
                raise BundleConflictError(f"blob corruption at {path}")
            return digest
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".tmp-{os.getpid()}-{digest[:12]}")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return digest

    # -- bundle finalize / verify ------------------------------------

    def bundle_dir(self, bundle_id: str) -> Path:
        return self.root / "replay-bundles" / bundle_id

    def finalize(
        self,
        manifest: ReplayBundleManifestV1,
        files: dict[str, bytes],
    ) -> Path:
        """Write a bundle write-once.

        Idempotent: finalizing an identical bundle (same manifest
        canonical bytes and same file bytes) succeeds. Any divergence
        raises :class:`BundleConflictError` and writes nothing new.
        """
        for rel_path in files:
            if rel_path.startswith("labels/") or rel_path == "labels":
                raise ValueError(
                    "decision-time finalize must not include labels "
                    "(issue #236 §2.2 physical isolation)"
                )
        listed = {e.path for e in manifest.files}
        if listed != set(files):
            raise ValueError(
                "manifest file list does not match provided files: "
                f"manifest_only={sorted(listed - set(files))} "
                f"provided_only={sorted(set(files) - listed)}"
            )
        for entry in manifest.files:
            actual = sha256_bytes(files[entry.path])
            if actual != entry.sha256 or len(files[entry.path]) != entry.bytes:
                raise BundleVerificationError(
                    f"file {entry.path} does not match its manifest entry"
                )

        bdir = self.bundle_dir(manifest.bundle_id)
        manifest_path = bdir / BUNDLE_LAYOUT["manifest"]
        manifest_bytes = manifest.canonical_bytes()

        # Materialize the canonical layout skeleton (issue #236 §二)
        # even when a section currently has no files.
        for rel in ("inputs", "outputs", "labels"):
            (bdir / rel).mkdir(parents=True, exist_ok=True)

        if manifest_path.exists():
            # Idempotent replay or hard conflict — decide fail-closed.
            existing = manifest_path.read_bytes()
            if existing == manifest_bytes and self._bundle_matches(
                manifest
            ):
                return bdir
            raise BundleConflictError(
                f"bundle {manifest.bundle_id} already finalized with "
                "different content; overwrite is forbidden (issue #236 §2.4)"
            )

        # Write-once per file: any pre-existing divergent file aborts.
        for rel_path, data in sorted(files.items()):
            target = bdir / rel_path
            if target.exists():
                if sha256_file(target) != sha256_bytes(data):
                    raise BundleConflictError(
                        f"{target} exists with different bytes"
                    )
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".tmp-{os.getpid()}")
            tmp.write_bytes(data)
            os.replace(tmp, target)

        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = manifest_path.with_name(f".tmp-{os.getpid()}")
        tmp.write_bytes(manifest_bytes)
        os.replace(tmp, manifest_path)
        return bdir

    def _bundle_matches(self, manifest: ReplayBundleManifestV1) -> bool:
        bdir = self.bundle_dir(manifest.bundle_id)
        for entry in manifest.files:
            path = bdir / entry.path
            if not path.is_file():
                return False
            if sha256_file(path) != entry.sha256:
                return False
        return True

    def load_manifest(
        self, bundle_id: str
    ) -> ReplayBundleManifestV1:
        path = self.bundle_dir(bundle_id) / BUNDLE_LAYOUT["manifest"]
        if not path.is_file():
            raise FileNotFoundError(path)
        return ReplayBundleManifestV1.model_validate(
            json.loads(path.read_text(encoding="utf-8"))
        )

    def verify_bundle(self, bundle_id: str) -> ReplayBundleManifestV1:
        """Verify a finalized bundle against its manifest.

        Raises :class:`BundleVerificationError` on any mismatch
        (missing file, byte-count or sha256 divergence, tampered
        manifest, unexpected schema). Returns the validated manifest.
        """
        manifest = self.load_manifest(bundle_id)
        bdir = self.bundle_dir(bundle_id)
        errors: list[str] = []
        for entry in manifest.files:
            path = bdir / entry.path
            if not path.is_file():
                errors.append(f"missing file: {entry.path}")
                continue
            if path.stat().st_size != entry.bytes:
                errors.append(
                    f"byte count mismatch: {entry.path} "
                    f"({path.stat().st_size} != {entry.bytes})"
                )
            if sha256_file(path) != entry.sha256:
                errors.append(f"sha256 mismatch: {entry.path}")
        for rel in ("inputs", "outputs"):
            base = bdir / rel
            if not base.is_dir():
                errors.append(f"missing layout directory: {rel}/")
        if errors:
            raise BundleVerificationError(
                f"bundle {bundle_id} failed verification: " + "; ".join(errors)
            )
        return manifest


def json_schema() -> dict[str, Any]:
    """JSON Schema for ReplayBundleManifestV1 (matches the committed
    ``schemas/replay-bundle-v1/manifest.schema.json``)."""
    schema = ReplayBundleManifestV1.model_json_schema()
    schema["$id"] = (
        "https://auto-polymarket-trader.local/schemas/"
        "replay-bundle-v1/manifest.schema.json"
    )
    schema["$schema"] = "http://json-schema.org/draft-07/schema#"
    schema["title"] = "ReplayBundleManifestV1"
    return schema
