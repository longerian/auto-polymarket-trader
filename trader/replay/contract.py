"""Issue #236 PR-A §二: ReplayBundleV1 contract.

Defines the immutable decision replay bundle layout, the manifest
model (mirrored as JSON Schema at
``schemas/replay-bundle-v1/manifest.schema.json``) and a bundle store
with the semantics required by issue #236 §2.4 and the PR #237 review:

- **write-once** — a finalized bundle file/manifest may never be
  overwritten; publication uses atomic no-replace primitives
  (``os.link``) or ``O_CREAT | O_EXCL``, never ``os.replace``;
- **content-addressed** — evidence blobs are stored under
  ``blobs/<xx>/<sha256>`` and addressed by hash; bundle *semantic
  identity* is a canonical digest over the manifest's semantic
  content, so "same identity + same bytes" is decided on content,
  not on raw manifest bytes;
- **idempotent** — finalizing the same bundle identity with the same
  semantic content succeeds as a no-op;
- **conflict fail-closed** — same identity with different content
  raises :class:`BundleConflictError`; nothing is silently replaced.

Path security (PR #237 review P1-1):

- ``bundle_id`` is restricted to ``[A-Za-z0-9][A-Za-z0-9_-]{0,127}``
  and re-validated at *every* public entry point
  (``bundle_dir``/``load_manifest``/``verify_bundle``/``readiness``);
- file paths must be canonical POSIX relative paths inside the
  ``inputs/`` or ``outputs/`` namespaces only — no absolute paths, no
  ``..``/``.`` segments, no backslashes/drive letters, no reserved
  system paths (``manifest.json``, ``blobs/``, ``labels/``, any other
  top-level entry);
- every path resolution checks each component against symlink
  substitution (no-follow) and verifies resolved containment inside
  the bundle directory.

Crash-recovery semantics: bundle files are staged as
``.tmp-<pid>-<random>`` siblings and published with ``os.link`` (an
atomic no-replace operation). A bundle counts as *published* only
once its ``manifest.json`` exists. A crash between file writes and
manifest publication leaves an unpublished directory whose files are
either byte-identical (re-finalize succeeds) or divergent (conflict,
fail-closed). Stale ``.tmp-*`` files are never part of a bundle and
may be swept at any time.

PR-A delivers the contract, validator and store only. Decision-time
capture wiring (who calls :class:`BundleStore` in the T24/T2 path) is
PR-C and is intentionally absent.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from trader.replay.readiness import (
    REASON_CODES,
    LineageFacts,
    ReadinessClassification,
    classify_lineage,
)

BUNDLE_SCHEMA_ID = "replay-bundle-v1"
SCHEMA_VERSION = 1

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

#: Strict bundle id: no dots, no separators, cannot be ``.``/``..``,
#: cannot combine with ``/`` to escape the bundle root.
BUNDLE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")

#: Canonical UTC timestamps: ``...Z`` or ``...+00:00`` only.
_UTC_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|\+00:00)$"
)

#: Canonical bundle directory layout (issue #236 §二).
BUNDLE_LAYOUT: dict[str, str] = {
    "manifest": "manifest.json",
    "inputs": "inputs/",
    "outputs": "outputs/",
    "labels": "labels/",
    "context": "inputs/context/",
    "blobs": "blobs/",
}

#: Only these top-level namespaces may carry bundle files
#: (PR #237 review P1-1: whitelist, not blacklist).
ALLOWED_FILE_NAMESPACES = ("inputs", "outputs")

#: Segments allowed inside a canonical bundle-relative path.
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")

#: Files that must never appear under ``inputs/`` (physical label
#: isolation, issue #236 §2.2).
FORBIDDEN_INPUT_ENTRIES = ("labels", "settlement.json")


class BundleConflictError(RuntimeError):
    """Same bundle identity with different bytes — fail closed."""


class BundleVerificationError(RuntimeError):
    """Bundle content does not match its manifest (tamper/corruption)."""


class BundlePathError(ValueError):
    """Path escapes or violates the canonical bundle layout."""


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


def validate_bundle_id(bundle_id: str) -> str:
    """Strict bundle-id check, applied at every public entry point."""
    if not isinstance(bundle_id, str) or not BUNDLE_ID_RE.match(bundle_id):
        raise BundlePathError(
            f"invalid bundle_id {bundle_id!r}: must match "
            f"'{BUNDLE_ID_RE.pattern}' (no dots, no separators, "
            "no traversal)"
        )
    return bundle_id


def validate_bundle_rel_path(path: str) -> str:
    """Canonical POSIX bundle-relative path check (whitelist).

    Requirements (PR #237 review P1-1):

    - canonical POSIX: relative, forward slashes only, no empty /
      ``.`` / ``..`` segments, no backslashes, no drive letters
      (``:``), no control characters;
    - must live under an allowed namespace (``inputs/`` or
      ``outputs/``) — this also protects ``manifest.json``,
      ``blobs/`` and ``labels/`` from collision;
    - each segment must start with an alphanumeric character (a
      leading dot would hide files / enable ``.tmp-`` staging
      collisions).
    """
    if not isinstance(path, str) or not path:
        raise BundlePathError(f"invalid bundle-relative path: {path!r}")
    if "\\" in path or "\x00" in path or ":" in path:
        raise BundlePathError(
            f"non-canonical path (backslash/colon/control char): {path!r}"
        )
    if path.startswith("/"):
        raise BundlePathError(f"absolute path forbidden: {path!r}")
    segments = path.split("/")
    if any(s in ("", ".", "..") for s in segments):
        raise BundlePathError(f"non-canonical path segments: {path!r}")
    if segments[0] not in ALLOWED_FILE_NAMESPACES:
        raise BundlePathError(
            f"path {path!r} outside allowed namespaces "
            f"{ALLOWED_FILE_NAMESPACES} (system paths such as "
            "manifest.json/blobs//labels/ are reserved)"
        )
    for seg in segments[1:]:
        if not _SEGMENT_RE.match(seg):
            raise BundlePathError(f"invalid path segment {seg!r} in {path!r}")
    if segments[0] == "inputs" and any(
        s in FORBIDDEN_INPUT_ENTRIES for s in segments[1:]
    ):
        raise BundlePathError(
            f"label artifacts must not be decision-time inputs: {path!r}"
        )
    return path


class _StrictModel(BaseModel):
    """Base: reject unknown fields instead of silently dropping them."""

    model_config = ConfigDict(extra="forbid")


class BundleFileEntry(_StrictModel):
    """One input/output file bound into the bundle manifest."""

    path: str = Field(..., description="bundle-relative POSIX path")
    bytes: int = Field(..., ge=0)
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def _canonical(cls, v: str) -> str:
        return validate_bundle_rel_path(v)


class ModelProvenance(_StrictModel):
    """Issue #236 §2.1: requested/effective model, fallback, attempt,
    dispatch/session identity and the *known* sampling parameters.

    Provider-default sampling must be the explicit string
    ``"provider_default"``, never ``null`` (issue #236 §2.1).
    """

    requested_model: str = Field(..., min_length=1)
    effective_model: str = Field(..., min_length=1)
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


class SnapshotRef(_StrictModel):
    """Identity binding for a market/feature snapshot."""

    snapshot_id: int | str
    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("payload_path")
    @classmethod
    def _inputs_only(cls, v: str) -> str:
        if not validate_bundle_rel_path(v).startswith("inputs/"):
            raise BundlePathError(
                f"snapshot payload must live under inputs/: {v!r}"
            )
        return v


class FeatureSnapshotRef(_StrictModel):
    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    build_status: Literal["ok", "build_failed", "partial"]

    @field_validator("payload_path")
    @classmethod
    def _inputs_only(cls, v: str) -> str:
        if not validate_bundle_rel_path(v).startswith("inputs/"):
            raise BundlePathError(
                f"snapshot payload must live under inputs/: {v!r}"
            )
        return v


class CalibrationRef(_StrictModel):
    """Exact calibration identity: version string + frozen bytes."""

    version: str = Field(..., min_length=1)
    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("payload_path")
    @classmethod
    def _inputs_only(cls, v: str) -> str:
        if not validate_bundle_rel_path(v).startswith("inputs/"):
            raise BundlePathError(
                f"calibration payload must live under inputs/: {v!r}"
            )
        return v


_UTC_FIELD_DESC = "canonical UTC ISO-8601 (Z or +00:00)"


def _require_utc(v: str, field_name: str) -> str:
    if not isinstance(v, str) or not _UTC_TS_RE.match(v):
        raise ValueError(
            f"{field_name} must be a canonical UTC ISO-8601 timestamp "
            f"({_UTC_FIELD_DESC}): {v!r}"
        )
    return v


class ReplayBundleManifestV1(_StrictModel):
    """ReplayBundleV1 manifest (issue #236 §2.1 field list).

    Every replay input the review demands as *proof* of
    FULL_STRATEGY_REPLAY — exact config, prompt template, research
    schema, strategy definition, calibration, sizing and
    risk/account snapshot — is a required, strongly typed file
    reference. Readiness is **not** a manifest field: it is computed
    by :meth:`BundleStore.readiness` from the verified manifest and
    files (PR #237 review P1-2: verifier-computed, not declared).
    """

    schema_version: Literal[1] = SCHEMA_VERSION
    bundle_id: str
    market_id: str = Field(..., min_length=1)
    fixture_id: str | None = None
    workflow_id: str | None = None
    run_id: str | None = None
    candidate_key: str | None = None
    phase: Literal["T24", "T2"]
    decision_at: str = Field(..., description=_UTC_FIELD_DESC)
    decision_cutoff: str = Field(..., description=_UTC_FIELD_DESC)
    research_regime: str = Field(..., min_length=1)
    repo_sha: str = Field(..., pattern=r"^[0-9a-f]{40}$")
    model_provenance: ModelProvenance
    # -- required replay inputs (PR #237 review P1-2) ----------------------
    market_snapshot: SnapshotRef
    producer_envelope: BundleFileEntry
    prompt_template: BundleFileEntry
    research_schema: BundleFileEntry
    decision_config: BundleFileEntry
    strategy_definition: BundleFileEntry
    calibration: CalibrationRef
    sizing: BundleFileEntry
    account_risk_snapshot: BundleFileEntry
    validated_research: BundleFileEntry
    # -- optional / conditional -------------------------------------------
    feature_snapshot: FeatureSnapshotRef | None = None
    retrieval_refs: list[BundleFileEntry] = Field(default_factory=list)
    files: list[BundleFileEntry] = Field(..., min_length=1)
    created_at: str = Field(..., description=_UTC_FIELD_DESC)
    finalized_at: str | None = Field(None, description=_UTC_FIELD_DESC)

    @field_validator("bundle_id")
    @classmethod
    def _strict_bundle_id(cls, v: str) -> str:
        return validate_bundle_id(v)

    @field_validator("decision_at", "decision_cutoff", "created_at")
    @classmethod
    def _utc_required(cls, v: str, info) -> str:
        return _require_utc(v, info.field_name)

    @field_validator("finalized_at")
    @classmethod
    def _utc_optional(cls, v: str | None, info) -> str | None:
        return v if v is None else _require_utc(v, info.field_name)

    @model_validator(mode="after")
    def _file_list_covers_references(self) -> Self:
        listed = {entry.path for entry in self.files}
        if len(listed) != len(self.files):
            raise ValueError("duplicate paths in manifest file list")
        refs: list[str] = [
            self.market_snapshot.payload_path,
            self.producer_envelope.path,
            self.prompt_template.path,
            self.research_schema.path,
            self.decision_config.path,
            self.strategy_definition.path,
            self.calibration.payload_path,
            self.sizing.path,
            self.account_risk_snapshot.path,
            self.validated_research.path,
            *(r.path for r in self.retrieval_refs),
        ]
        if self.feature_snapshot is not None:
            refs.append(self.feature_snapshot.payload_path)
        missing = sorted({r for r in refs if r not in listed})
        if missing:
            raise ValueError(
                f"referenced payload paths not present in file list: {missing}"
            )
        # Outputs must live under outputs/, inputs under inputs/.
        for ref in (
            self.producer_envelope,
            self.prompt_template,
            self.research_schema,
            self.decision_config,
            self.strategy_definition,
            self.sizing,
            self.account_risk_snapshot,
        ):
            if not ref.path.startswith("inputs/"):
                raise ValueError(f"input ref outside inputs/: {ref.path!r}")
        if not self.validated_research.path.startswith("outputs/"):
            raise ValueError(
                f"validated_research must live under outputs/: "
                f"{self.validated_research.path!r}"
            )
        return self

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.model_dump(mode="json")).encode("utf-8")

    def semantic_digest(self) -> str:
        """sha256 over the canonical *semantic* content of the manifest.

        Identity-relevant content excludes only the mutable
        bookkeeping fields (``bundle_id``, ``created_at``,
        ``finalized_at``); everything else — every hash binding —
        participates. Two manifests with the same semantic digest
        are the same bundle content, even if recorded under different
        ids or timestamps (issue #236 §2.4 content-addressed bundles).
        """
        data = self.model_dump(mode="json")
        for volatile in ("bundle_id", "created_at", "finalized_at"):
            data.pop(volatile, None)
        return sha256_bytes(canonical_json(data).encode("utf-8"))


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

    # -- path safety --------------------------------------------------------

    def bundle_dir(self, bundle_id: str) -> Path:
        validate_bundle_id(bundle_id)
        return self.root / "replay-bundles" / bundle_id

    def _safe_join(self, bdir: Path, rel_path: str) -> Path:
        """Resolve *rel_path* inside *bdir* with symlink/no-follow guards.

        Every existing component must be a real directory (never a
        symlink) and the final target must not be a symlink. The
        resolved parent must stay inside the resolved bundle dir
        (containment).
        """
        validate_bundle_rel_path(rel_path)
        current = bdir
        parts = rel_path.split("/")
        for seg in parts[:-1]:
            current = current / seg
            if current.is_symlink():
                raise BundlePathError(f"symlink component forbidden: {current}")
            if current.exists() and not current.is_dir():
                raise BundlePathError(f"non-directory component: {current}")
        target = current / parts[-1]
        if target.is_symlink():
            raise BundlePathError(f"symlink target forbidden: {target}")
        resolved_root = bdir.resolve()
        if not os.path.abspath(target).startswith(str(resolved_root) + os.sep):
            raise BundlePathError(f"path escapes bundle root: {rel_path!r}")
        return target

    @staticmethod
    def _publish_exclusive(tmp: Path, target: Path) -> bool:
        """Atomically publish *tmp* as *target* without replacing.

        Uses ``os.link`` (POSIX no-replace). Returns ``True`` when
        this call created the target; ``False`` when it already
        existed. The temp file is always removed afterwards.
        """
        try:
            os.link(tmp, target)
            return True
        except FileExistsError:
            return False
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass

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
            if path.is_symlink() or sha256_file(path) != digest:
                raise BundleConflictError(f"blob corruption at {path}")
            return digest
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".tmp-{os.getpid()}-{uuid.uuid4().hex[:12]}")
        tmp.write_bytes(data)
        if not self._publish_exclusive(tmp, path):
            if sha256_file(path) != digest:
                raise BundleConflictError(f"blob corruption at {path}")
        return digest

    # -- bundle finalize / verify ------------------------------------

    def finalize(
        self,
        manifest: ReplayBundleManifestV1,
        files: dict[str, bytes],
    ) -> Path:
        """Write a bundle write-once.

        Idempotent: finalizing a bundle with the same *semantic
        content* (see :meth:`ReplayBundleManifestV1.semantic_digest`)
        succeeds, even under a different bundle id or timestamps.
        Any divergence raises :class:`BundleConflictError` and
        publishes nothing new.
        """
        bdir = self.bundle_dir(manifest.bundle_id)
        manifest_path = bdir / BUNDLE_LAYOUT["manifest"]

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

        # Materialize the canonical layout skeleton (issue #236 §二)
        # even when a section currently has no files.
        for rel in ("inputs", "outputs", "labels"):
            (bdir / rel).mkdir(parents=True, exist_ok=True)

        if self._published_manifest(bdir) is not None:
            existing = self.load_manifest(manifest.bundle_id)
            if existing.semantic_digest() == manifest.semantic_digest():
                if not self._bundle_matches(existing):
                    raise BundleVerificationError(
                        f"bundle {manifest.bundle_id}: published manifest "
                        "does not match its own files (tamper/corruption)"
                    )
                return bdir
            raise BundleConflictError(
                f"bundle {manifest.bundle_id} already finalized with "
                "different semantic content; overwrite is forbidden "
                "(issue #236 §2.4)"
            )

        # Write-once per file: exclusive publication, no replace.
        for rel_path, data in sorted(files.items()):
            target = self._safe_join(bdir, rel_path)
            if target.exists():
                if sha256_file(target) != sha256_bytes(data):
                    raise BundleConflictError(
                        f"{target} exists with different bytes"
                    )
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(
                f".tmp-{os.getpid()}-{uuid.uuid4().hex[:12]}"
            )
            tmp.write_bytes(data)
            if not self._publish_exclusive(tmp, target):
                if sha256_file(target) != sha256_bytes(data):
                    raise BundleConflictError(
                        f"{target} raced to existence with different bytes"
                    )

        manifest_bytes = manifest.canonical_bytes()
        tmp = manifest_path.with_name(
            f".tmp-{os.getpid()}-{uuid.uuid4().hex[:12]}"
        )
        tmp.write_bytes(manifest_bytes)
        if not self._publish_exclusive(tmp, manifest_path):
            # Raced by a concurrent finalize of the same identity.
            existing = self.load_manifest(manifest.bundle_id)
            if existing.semantic_digest() != manifest.semantic_digest():
                raise BundleConflictError(
                    f"bundle {manifest.bundle_id} concurrently finalized "
                    "with different semantic content (issue #236 §2.4)"
                )
        return bdir

    @staticmethod
    def _published_manifest(bdir: Path) -> bytes | None:
        path = bdir / BUNDLE_LAYOUT["manifest"]
        if path.exists() and not path.is_symlink():
            return path.read_bytes()
        return None

    def _bundle_matches(self, manifest: ReplayBundleManifestV1) -> bool:
        bdir = self.bundle_dir(manifest.bundle_id)
        for entry in manifest.files:
            path = bdir / entry.path
            if path.is_symlink() or not path.is_file():
                return False
            if sha256_file(path) != entry.sha256:
                return False
        return True

    def load_manifest(self, bundle_id: str) -> ReplayBundleManifestV1:
        validate_bundle_id(bundle_id)
        path = self.bundle_dir(bundle_id) / BUNDLE_LAYOUT["manifest"]
        if path.is_symlink() or not path.is_file():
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
            try:
                path = self._safe_join(bdir, entry.path)
            except BundlePathError as exc:
                errors.append(str(exc))
                continue
            if path.is_symlink() or not path.is_file():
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
            if base.is_symlink() or not base.is_dir():
                errors.append(f"missing layout directory: {rel}/")
        if errors:
            raise BundleVerificationError(
                f"bundle {bundle_id} failed verification: " + "; ".join(errors)
            )
        return manifest

    def readiness(self, bundle_id: str) -> ReadinessClassification:
        """Verifier-computed replay readiness (PR #237 review P1-2).

        The manifest carries **no** readiness field; readiness is
        recomputed from the verified manifest and files and can never
        be declared by the writer.
        """
        manifest = self.verify_bundle(bundle_id)
        facts = LineageFacts(
            # A verified bundle proves its frozen forecast/output row
            # and exact-lineage inputs by construction.
            has_forecast_row=True,
            has_counterfactual_rows=True,
            has_market_snapshot=True,
            market_snapshot_valid=True,
            has_strategy_identity=True,
            has_sizing_risk_identity=True,
            has_model_provenance=True,
            prompt_hash_verified=True,
            has_prompt_bytes=True,
            has_envelope=True,
            has_feature_snapshot=(
                manifest.feature_snapshot is not None
                and manifest.feature_snapshot.build_status == "ok"
            ),
            feature_snapshot_build_failed=(
                manifest.feature_snapshot is not None
                and manifest.feature_snapshot.build_status != "ok"
            ),
            has_retrieval_content=bool(manifest.retrieval_refs),
        )
        return classify_lineage(facts)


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


__all__ = [
    "ALLOWED_FILE_NAMESPACES",
    "BUNDLE_ID_RE",
    "BUNDLE_LAYOUT",
    "BundleConflictError",
    "BundleFileEntry",
    "BundlePathError",
    "BundleStore",
    "BundleVerificationError",
    "CalibrationRef",
    "FeatureSnapshotRef",
    "FORBIDDEN_INPUT_ENTRIES",
    "ModelProvenance",
    "ReplayBundleManifestV1",
    "SnapshotRef",
    "canonical_json",
    "json_schema",
    "sha256_bytes",
    "sha256_file",
    "validate_bundle_id",
    "validate_bundle_rel_path",
    # re-exported for the reason-code universe assertions
    "REASON_CODES",
]
