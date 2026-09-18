"""Issue #236 PR-A §二: ReplayBundleV1 contract.

Defines the immutable decision replay bundle layout, the manifest
model (mirrored as JSON Schema at
``schemas/replay-bundle-v1/manifest.schema.json``) and a bundle store
with the semantics required by issue #236 §2.4 and the PR #237
reviews:

- **write-once** — a finalized bundle file/manifest may never be
  overwritten; publication uses atomic no-replace primitives
  (``os.link`` / ``os.rename`` of an isolated staging directory),
  never ``os.replace``;
- **content-addressed** — evidence blobs are stored under
  ``blobs/<xx>/<sha256>`` and addressed by hash; bundle *semantic
  identity* is a canonical digest over the manifest's semantic
  content, so "same identity + same bytes" is decided on content,
  not on raw manifest bytes;
- **idempotent** — finalizing the same bundle identity with the same
  semantic content succeeds as a no-op;
- **conflict fail-closed** — same identity with different content
  raises :class:`BundleConflictError`; nothing is silently replaced
  and no unlisted file is ever left inside a published bundle.

Path security (PR #237 review P1-1 + third-round re-review P1-C):

- ``bundle_id`` is restricted to ``[A-Za-z0-9][A-Za-z0-9_-]{0,127}``
  and re-validated at *every* public entry point;
- file paths must be canonical POSIX relative paths inside the
  ``inputs/`` or ``outputs/`` namespaces only;
- **every** directory traversal and file open is performed through
  dirfds opened with ``O_NOFOLLOW`` (the store root itself
  included), so a symlinked ``replay-bundles/``, bundle dir or any
  path component is rejected *before* any directory is created or
  file is read/written — no out-of-store writes are possible even
  when an attacker pre-plants symlinks;
- file creation is exclusive (``O_CREAT | O_EXCL``) and publication
  uses ``os.link`` (atomic no-replace).

Fact-checked manifest (PR #237 third-round re-review P1-A/P1-B):

- the frozen forecast (``p_raw``/``p_calibrated``/quotes/spread/fees)
  and the exact-lineage H/D/A counterfactual set are **required
  strongly typed artifact refs** under ``outputs/``;
- every typed ref is bound to the ``files[]`` entry of the same path
  by sha256 (and byte count for entry-shaped refs); each required
  role must use a distinct file, and retrieval refs must live under
  ``inputs/context/`` and be non-empty;
- :meth:`BundleStore.verify_bundle` *parses* the forecast,
  counterfactual and market-snapshot payloads and checks same
  market/snapshot/decision-time binding, unique H/D/A directions and
  numeric completeness before readiness can report FULL — passing
  ``model_validate`` is never accepted as a substitute for these
  fact checks.

Crash-recovery semantics: a bundle is staged in an isolated
``.staging-*`` directory and published as a whole via ``os.rename``
(no-replace). A crash before publication leaves only the private
staging directory; an orphaned bundle directory (from older runs)
is adopted file-by-file with no-replace links and rolled back on a
lost manifest race, so a conflicting concurrent finalize can never
leave unlisted files inside a bundle. ``verify_bundle`` additionally
rejects *any* unlisted non-system, non-``.tmp-*`` file.

PR-A delivers the contract, validator and store only. Decision-time
capture wiring is PR-C and is intentionally absent.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import stat
import uuid
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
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

#: The three counterfactual directions (issue #236 §一).
OUTCOMES = ("home", "draw", "away")

#: Top-level entries of a bundle directory that the verifier treats
#: as layout/system entries rather than payload files.
_SYSTEM_TOP_LEVEL = frozenset(
    {"manifest.json", "inputs", "outputs", "labels", "blobs"}
)

#: Numeric comparison tolerances for frozen decision-time fields.
_SPREAD_TOL = Decimal("0.000001")
_PROB_SUM_TOL = Decimal("0.02")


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


# ---------------------------------------------------------------------------
# dirfd / O_NOFOLLOW primitives (PR #237 re-review P1-C)
# ---------------------------------------------------------------------------

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_dir_nofollow(dir_fd: int | None, name: str | Path) -> int:
    """Open a directory by name without following a final symlink."""
    if dir_fd is None:
        return os.open(name, _DIR_FLAGS)
    return os.open(name, _DIR_FLAGS, dir_fd=dir_fd)


def _ensure_dir(dir_fd: int, name: str, mode: int = 0o755) -> int:
    """mkdir (ignoring EEXIST) then re-open with O_NOFOLLOW.

    Re-opening with ``O_NOFOLLOW`` after ``mkdir`` closes the
    component-swap TOCTOU window: if the name was concurrently
    replaced by a symlink the open fails with ``ELOOP`` instead of
    escaping the store.
    """
    try:
        os.mkdir(name, mode, dir_fd=dir_fd)
    except FileExistsError:
        pass
    try:
        return _open_dir_nofollow(dir_fd, name)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise BundlePathError(
                f"symlinked directory component forbidden: {name!r}"
            ) from exc
        raise


@contextlib.contextmanager
def _open_rel_dir_chain(
    dir_fd: int, parts: list[str], *, create: bool
) -> Iterator[int]:
    """Open the parent directory chain of *parts*, no-follow at every
    step. Yields the dirfd of the deepest directory."""
    fd = dir_fd
    opened: list[int] = []
    try:
        for seg in parts:
            try:
                nfd = (
                    _ensure_dir(fd, seg) if create else _open_dir_nofollow(fd, seg)
                )
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise BundlePathError(
                        f"symlinked directory component forbidden: {seg!r}"
                    ) from exc
                raise
            opened.append(nfd)
            fd = nfd
        yield fd
    finally:
        for fd_ in opened:
            os.close(fd_)


def _read_bytes_rel(dir_fd: int, rel_path: str) -> bytes:
    """Read a file by bundle-relative path through no-follow opens."""
    parts = rel_path.split("/")
    with _open_rel_dir_chain(dir_fd, parts[:-1], create=False) as parent:
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, "rb") as fh:
            return fh.read()


def _write_new_file_rel(
    dir_fd: int, rel_path: str, data: bytes, *, create_parents: bool
) -> None:
    """Create a brand-new file (O_EXCL) at *rel_path* — used inside
    private staging directories only."""
    parts = rel_path.split("/")
    with _open_rel_dir_chain(dir_fd, parts[:-1], create=create_parents) as parent:
        fd = os.open(
            parts[-1],
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o644,
            dir_fd=parent,
        )
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)


def _publish_exclusive_rel(
    dir_fd: int, rel_path: str, data: bytes, *, create_parents: bool
) -> bool:
    """Atomically publish *data* as *rel_path* without replacing.

    Stages into a ``.tmp-<pid>-<rand>`` sibling (created O_EXCL,
    no-follow) and links it into place (``os.link`` = atomic
    no-replace). Returns ``True`` when this call created the target.
    """
    parts = rel_path.split("/")
    with _open_rel_dir_chain(dir_fd, parts[:-1], create=create_parents) as parent:
        tmp = f".tmp-{os.getpid()}-{uuid.uuid4().hex[:12]}"
        fd = os.open(
            tmp,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o644,
            dir_fd=parent,
        )
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        try:
            os.link(
                tmp,
                parts[-1],
                src_dir_fd=parent,
                dst_dir_fd=parent,
                follow_symlinks=False,
            )
            return True
        except FileExistsError:
            return False
        finally:
            try:
                os.unlink(tmp, dir_fd=parent)
            except FileNotFoundError:
                pass


def _unlink_rel(dir_fd: int, rel_path: str) -> None:
    """Unlink a file by relative path through no-follow opens."""
    parts = rel_path.split("/")
    with _open_rel_dir_chain(dir_fd, parts[:-1], create=False) as parent:
        os.unlink(parts[-1], dir_fd=parent)


def _rmtree_rel(dir_fd: int, name: str) -> None:
    """Remove *name* under *dir_fd* recursively, never re-resolving
    the path from the filesystem root (re-review P1-C).

    Every entry is stat'ed with ``follow_symlinks=False``; symlinks
    are unlinked as links (never followed), directories are recursed
    into through a fresh ``O_NOFOLLOW`` dirfd. Missing entries are a
    no-op so the caller's ``finally`` stays simple.
    """
    try:
        sub = _open_dir_nofollow(dir_fd, name)
    except (FileNotFoundError, NotADirectoryError):
        # not a directory (or gone): unlink as a plain entry, no-follow
        try:
            os.unlink(name, dir_fd=dir_fd)
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            pass
        return
    except OSError:
        return
    try:
        for entry in os.listdir(sub):
            st = os.stat(entry, dir_fd=sub, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                _rmtree_rel(sub, entry)
            else:
                try:
                    os.unlink(entry, dir_fd=sub)
                except FileNotFoundError:
                    pass
    finally:
        os.close(sub)
    try:
        os.rmdir(name, dir_fd=dir_fd)
    except FileNotFoundError:
        pass


def _walk_files(dir_fd: int, prefix: str = "") -> Iterator[str]:
    """Yield bundle-relative paths of every non-``.tmp-`` regular
    file; raises :class:`BundlePathError` on symlinks or special
    entries."""
    for name in os.listdir(dir_fd):
        if name.startswith(".tmp-") or name.startswith(".staging-"):
            continue
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        rel = f"{prefix}{name}"
        if stat.S_ISLNK(st.st_mode):
            raise BundlePathError(f"symlink entry forbidden: {rel}")
        if stat.S_ISDIR(st.st_mode):
            sub = _open_dir_nofollow(dir_fd, name)
            try:
                yield from _walk_files(sub, rel + "/")
            finally:
                os.close(sub)
        elif stat.S_ISREG(st.st_mode):
            yield rel
        else:
            raise BundlePathError(f"non-regular bundle entry: {rel}")


# ---------------------------------------------------------------------------
# Manifest models
# ---------------------------------------------------------------------------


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

    Fourth-round re-review P1-B: provenance is *bound* to the actual
    producer artifacts — ``prompt_sha256`` / ``envelope_sha256`` must
    equal the sha256 of the bundle's prompt-template and
    producer-envelope bytes (checked at manifest validation against
    the ``files[]`` entries and re-checked against the real bytes by
    :meth:`BundleStore.verify_bundle`).
    """

    requested_model: str = Field(..., min_length=1)
    effective_model: str = Field(..., min_length=1)
    fallback_used: bool
    fallback_reason: str | None = None
    attempt: int = Field(..., ge=1)
    dispatch_id: str | None = None
    session_id: str | None = None
    prompt_sha256: str = Field(
        ..., pattern=r"^[0-9a-f]{64}$",
        description="sha256 of the exact prompt-template bytes",
    )
    envelope_sha256: str = Field(
        ..., pattern=r"^[0-9a-f]{64}$",
        description="sha256 of the exact producer-envelope bytes",
    )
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


class ForecastRef(_StrictModel):
    """Frozen forecast row: p_raw/p_calibrated + decision-time quotes.

    PR #237 third-round re-review P1-A: the frozen forecast is a
    *required* artifact ref under ``outputs/``; its payload must
    parse (verified by :meth:`BundleStore.verify_bundle`) with the
    complete numeric field set of issue #236 — probabilities,
    q_mid/bid/ask, spread and fees.
    """

    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("payload_path")
    @classmethod
    def _outputs_only(cls, v: str) -> str:
        if not validate_bundle_rel_path(v).startswith("outputs/"):
            raise BundlePathError(
                f"forecast payload must live under outputs/: {v!r}"
            )
        return v


class CounterfactualRef(_StrictModel):
    """Exact-lineage H/D/A counterfactual artifact ref.

    PR #237 third-round re-review P1-A: required; the payload must
    contain exactly one row per H/D/A direction with the complete
    decision-time numeric fields (q/bid/ask/spread/fees/edge/size),
    bound to the same market/snapshot/decision time as the forecast.
    """

    payload_path: str
    sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")

    @field_validator("payload_path")
    @classmethod
    def _outputs_only(cls, v: str) -> str:
        if not validate_bundle_rel_path(v).startswith("outputs/"):
            raise BundlePathError(
                f"counterfactual payload must live under outputs/: {v!r}"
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


def _same_instant(a: object, b: object) -> bool:
    """Compare two ISO-8601 timestamps as instants (Z == +00:00)."""
    from datetime import UTC, datetime

    def parse(v: object):
        try:
            return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except ValueError:
            return None

    pa, pb = parse(a), parse(b)
    if pa is None or pb is None:
        return str(a) == str(b)
    if pa.tzinfo is None or pb.tzinfo is None:
        return pa.replace(tzinfo=UTC) == pb.replace(tzinfo=UTC)
    return pa == pb


def _dec(value: object) -> Decimal | None:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _check_hda_map(
    value: object, label: str, problems: list[str], *, lo: Decimal | None = None,
    hi: Decimal | None = None,
) -> dict[str, Decimal] | None:
    """Require a map with exactly the H/D/A keys holding finite
    numbers within [lo, hi]."""
    if not isinstance(value, dict) or set(value) != set(OUTCOMES):
        problems.append(f"{label}: expected a home/draw/away map")
        return None
    out: dict[str, Decimal] = {}
    for outcome in OUTCOMES:
        d = _dec(value[outcome])
        if d is None:
            problems.append(f"{label}.{outcome}: not a finite number")
            continue
        if (lo is not None and d < lo) or (hi is not None and d > hi):
            problems.append(
                f"{label}.{outcome}: out of range [{lo}, {hi}]: {d}"
            )
        out[outcome] = d
    return out or None


def validate_forecast_payload(
    data: bytes,
    *,
    market_id: str,
    snapshot_id: int | str,
    decision_at: str,
    lineage_key: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Fact-check the frozen forecast payload (P1-A / P1-E).

    Returns ``(parsed_payload, problems)``. The payload must bind to
    the same market/snapshot/decision time as the manifest and carry
    the complete #236 numeric field set: ``p_raw`` and
    ``p_calibrated`` probability maps, ``q_mid``/``best_bid``/
    ``best_ask``/``spread`` quote maps and ``fees``.
    """
    problems: list[str] = []
    try:
        payload = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, ["forecast: payload is not valid JSON"]
    if not isinstance(payload, dict):
        return None, ["forecast: payload is not a JSON object"]
    if str(payload.get("market_id")) != str(market_id):
        problems.append("forecast.market_id does not match the manifest")
    fl = payload.get("lineage_key")
    if not isinstance(fl, str) or not fl:
        problems.append(
            "forecast.lineage_key is required (exact-lineage binding)"
        )
    elif fl != lineage_key:
        problems.append("forecast.lineage_key does not match the manifest")
    if str(payload.get("snapshot_id")) != str(snapshot_id):
        problems.append("forecast.snapshot_id does not match the manifest")
    if not _same_instant(payload.get("decision_at", ""), decision_at):
        problems.append("forecast.decision_at does not match the manifest")
    p_raw = _check_hda_map(payload.get("p_raw"), "forecast.p_raw", problems,
                           lo=Decimal(0), hi=Decimal(1))
    p_cal = _check_hda_map(payload.get("p_calibrated"), "forecast.p_calibrated",
                           problems, lo=Decimal(0), hi=Decimal(1))
    q_mid = _check_hda_map(payload.get("q_mid"), "forecast.q_mid", problems,
                           lo=Decimal(0), hi=Decimal(1))
    bid = _check_hda_map(payload.get("best_bid"), "forecast.best_bid",
                         problems, lo=Decimal(0), hi=Decimal(1))
    ask = _check_hda_map(payload.get("best_ask"), "forecast.best_ask",
                         problems, lo=Decimal(0), hi=Decimal(1))
    spread = _check_hda_map(payload.get("spread"), "forecast.spread",
                            problems, lo=Decimal(0))
    fees = payload.get("fees")
    if isinstance(fees, dict):
        _check_hda_map(fees, "forecast.fees", problems, lo=Decimal(0))
    else:
        d = _dec(fees)
        if d is None or d < 0:
            problems.append("forecast.fees: not a finite non-negative number")
    if p_raw is not None:
        total = sum(p_raw.values())
        if abs(total - Decimal(1)) > _PROB_SUM_TOL:
            problems.append(f"forecast.p_raw: probabilities sum to {total}, not 1")
    if p_cal is not None:
        total = sum(p_cal.values())
        if abs(total - Decimal(1)) > _PROB_SUM_TOL:
            problems.append(
                f"forecast.p_calibrated: probabilities sum to {total}, not 1"
            )
    for outcome in OUTCOMES:
        if bid is not None and ask is not None and bid[outcome] > ask[outcome]:
            problems.append(f"forecast.{outcome}: best_bid > best_ask")
        if (
            spread is not None
            and bid is not None
            and ask is not None
            and abs(spread[outcome] - (ask[outcome] - bid[outcome])) > _SPREAD_TOL
        ):
            problems.append(
                f"forecast.{outcome}: spread != best_ask - best_bid"
            )
    del q_mid  # validated for shape/range above
    return payload, problems


_CF_ROW_FIELDS = (
    "q_mid",
    "best_bid",
    "best_ask",
    "entry_cost",
    "spread",
    "fees",
    "p_raw",
    "p_trade",
    "forecast_edge",
    "net_edge",
    "size",
    "stake",
)


def validate_counterfactual_payload(
    data: bytes,
    *,
    market_id: str,
    snapshot_id: int | str,
    decision_at: str,
    lineage_key: str,
    forecast: dict[str, Any] | None,
) -> list[str]:
    """Fact-check the exact-lineage H/D/A counterfactual payload.

    Requires exactly one row per direction, bound to the same
    market/snapshot/decision time as the forecast, with the complete
    decision-time numeric field set (q/bid/ask/entry_cost/spread/
    fees/p_raw/p_trade/edges/size/stake). Quote fields must agree
    with the frozen forecast quotes for the same outcome.
    """
    problems: list[str] = []
    try:
        payload = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return ["counterfactuals: payload is not valid JSON"]
    if not isinstance(payload, dict):
        return ["counterfactuals: payload is not a JSON object"]
    if str(payload.get("market_id")) != str(market_id):
        problems.append("counterfactuals.market_id does not match the manifest")
    cl = payload.get("lineage_key")
    if not isinstance(cl, str) or not cl:
        problems.append(
            "counterfactuals.lineage_key is required (exact-lineage binding)"
        )
    elif cl != lineage_key:
        problems.append(
            "counterfactuals.lineage_key does not match the manifest"
        )
    if str(payload.get("snapshot_id")) != str(snapshot_id):
        problems.append(
            "counterfactuals.snapshot_id does not match the manifest"
        )
    if not _same_instant(payload.get("decision_at", ""), decision_at):
        problems.append(
            "counterfactuals.decision_at does not match the manifest"
        )
    if forecast is not None:
        for key in ("market_id", "snapshot_id"):
            if str(payload.get(key)) != str(forecast.get(key)):
                problems.append(
                    f"counterfactuals.{key} disagrees with the forecast payload"
                )
        fl = forecast.get("lineage_key")
        if not isinstance(fl, str) or not fl:
            problems.append("forecast.lineage_key missing on cross-check")
        elif isinstance(cl, str) and cl and cl != fl:
            problems.append("counterfactuals.lineage_key disagrees with forecast")
    rows = payload.get("rows")
    if not isinstance(rows, list) or len(rows) != len(OUTCOMES):
        return problems + [
            "counterfactuals: expected exactly one row per H/D/A direction"
        ]
    seen: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            problems.append("counterfactuals: row is not an object")
            continue
        outcome = row.get("outcome")
        if outcome not in OUTCOMES:
            problems.append(f"counterfactuals: invalid outcome {outcome!r}")
            continue
        seen[outcome] = seen.get(outcome, 0) + 1
        row_lineage = row.get("lineage_key")
        if row_lineage is not None and row_lineage != lineage_key:
            problems.append(
                f"counterfactuals.{outcome}.lineage_key does not match "
                "the manifest lineage"
            )
        for field in _CF_ROW_FIELDS:
            d = _dec(row.get(field))
            if d is None:
                problems.append(
                    f"counterfactuals.{outcome}.{field}: not a finite number"
                )
        for field in ("size", "stake", "spread", "fees"):
            d = _dec(row.get(field))
            if d is not None and d < 0:
                problems.append(
                    f"counterfactuals.{outcome}.{field}: negative"
                )
        b, a = _dec(row.get("best_bid")), _dec(row.get("best_ask"))
        if b is not None and a is not None and b > a:
            problems.append(f"counterfactuals.{outcome}: best_bid > best_ask")
        if forecast is not None:
            for field in ("q_mid", "best_bid", "best_ask"):
                frozen = _dec(
                    (forecast.get(field) or {}).get(outcome)
                    if isinstance(forecast.get(field), dict)
                    else None
                )
                row_val = _dec(row.get(field))
                if frozen is not None and row_val is not None and frozen != row_val:
                    problems.append(
                        f"counterfactuals.{outcome}.{field} disagrees with "
                        "the frozen forecast quote"
                    )
    for outcome in OUTCOMES:
        if seen.get(outcome, 0) != 1:
            problems.append(
                f"counterfactuals: outcome {outcome!r} must appear exactly "
                f"once (found {seen.get(outcome, 0)})"
            )
    return problems


def validate_market_snapshot_binding(
    snapshot_data: bytes,
    *,
    market_id: str,
    snapshot_id: int | str,
    forecast: dict[str, Any] | None,
) -> list[str]:
    """Fact-check the frozen market snapshot against the manifest and
    the frozen forecast quotes (P1-A ``market_snapshot_valid``)."""
    problems: list[str] = []
    try:
        payload = json.loads(snapshot_data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return ["market_snapshot: payload is not valid JSON"]
    if not isinstance(payload, dict):
        return ["market_snapshot: payload is not a JSON object"]
    if str(payload.get("market_id")) != str(market_id):
        problems.append("market_snapshot.market_id does not match the manifest")
    snap_id = payload.get("snapshot_id")
    if snap_id is not None and str(snap_id) != str(snapshot_id):
        problems.append("market_snapshot.snapshot_id does not match the manifest")
    quotes = payload.get("quotes")
    if not isinstance(quotes, list):
        return problems + ["market_snapshot: no quotes list"]
    by_outcome: dict[str, dict] = {}
    for quote in quotes:
        if isinstance(quote, dict) and quote.get("outcome") in OUTCOMES:
            by_outcome[str(quote["outcome"])] = quote
    if set(by_outcome) != set(OUTCOMES):
        problems.append("market_snapshot: quotes do not cover H/D/A exactly")
    if forecast is None:
        return problems
    frozen_bid = forecast.get("best_bid")
    frozen_ask = forecast.get("best_ask")
    for outcome in OUTCOMES:
        quote = by_outcome.get(outcome)
        if quote is None:
            continue
        for field, frozen in (("best_bid", frozen_bid), ("best_ask", frozen_ask)):
            frozen_val = (
                _dec(frozen.get(outcome)) if isinstance(frozen, dict) else None
            )
            snap_val = _dec(quote.get(field))
            if frozen_val is None or snap_val is None or frozen_val != snap_val:
                problems.append(
                    f"market_snapshot.{outcome}.{field} does not reproduce "
                    "the frozen forecast quote"
                )
        # q_mid: compared when the snapshot itself records one; the
        # frozen q_mid stays decision-time evidence (its derivation
        # convention is not asserted — reported honestly in audits).
        snap_q = quote.get("q_mid")
        frozen_q = (
            _dec(forecast.get("q_mid", {}).get(outcome))
            if isinstance(forecast.get("q_mid"), dict)
            else None
        )
        if snap_q is not None and frozen_q is not None:
            sq = _dec(snap_q)
            if sq is not None and sq != frozen_q:
                problems.append(
                    f"market_snapshot.{outcome}.q_mid does not reproduce "
                    "the frozen forecast q_mid"
                )
    return problems


def _parse_json_object(data: bytes, label: str, problems: list[str]) -> dict | None:
    """Parse *data* as a non-empty JSON object (P1-B minimum check)."""
    try:
        obj = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError):
        problems.append(f"{label}: payload is not valid JSON")
        return None
    if not isinstance(obj, dict) or not obj:
        problems.append(f"{label}: payload is not a non-empty JSON object")
        return None
    return obj


def _feature_snapshot_problems(data: bytes) -> list[str]:
    """Parse + hash-recompute a FootballFeatureSnapshotV1 payload
    (fourth-round re-review P1-B: ``build_status == "ok"`` alone is
    never evidence — the snapshot must parse as the frozen contract
    and reproduce its recorded ``snapshot_hash``)."""
    try:
        from trader.football.snapshot import (
            FootballFeatureSnapshotV1,
            football_snapshot_hash,
        )
    except Exception as exc:  # pragma: no cover - in-repo import guard
        return [
            "feature_snapshot: FootballFeatureSnapshotV1 contract "
            f"unavailable: {exc}"
        ]
    obj = json.loads(data) if isinstance(data, bytes) else data
    try:
        snap = FootballFeatureSnapshotV1.model_validate(obj)
    except Exception as exc:
        # PR #259 final-review P1-3: the slot may carry the EXACT
        # decision-time PROVIDER payload (the features.py
        # representation persisted in the append-only warehouse row
        # and hash-bound to the envelope input_ref) instead of a
        # rebuilt FootballFeatureSnapshotV1. Reconstruction must
        # never impersonate decision-time bytes, so the exact bytes
        # are preferred — but they are only accepted when they
        # SELF-VERIFY (the payload reproduces its own recorded
        # canonical payload_hash); ``build_status == "ok"`` alone
        # remains insufficient evidence (P1-B).
        try:
            from trader.football.features import feature_snapshot_hash

            if (
                isinstance(obj, dict)
                and isinstance(obj.get("payload_hash"), str)
                and feature_snapshot_hash(obj) == obj["payload_hash"]
            ):
                return []  # exact self-verifying decision-time payload
        except Exception:  # noqa: BLE001 — fall through to the error
            pass
        return [
            "feature_snapshot: payload does not parse as "
            f"FootballFeatureSnapshotV1: {exc}"
        ]
    if not snap.snapshot_hash:
        return ["feature_snapshot: snapshot_hash is missing"]
    if football_snapshot_hash(snap) != snap.snapshot_hash:
        return [
            "feature_snapshot: snapshot_hash mismatch (payload hash "
            "not reproduced)"
        ]
    return []


def _artifact_problems(
    manifest: ReplayBundleManifestV1, contents: dict[str, bytes]
) -> list[str]:
    """Content-verify every required replay artifact (re-review P1-B).

    ``readiness()`` facts may only be ``True`` for artifacts whose
    *content* was checked here: non-empty bytes, valid JSON for the
    JSON roles, calibration-version binding, provenance hash binding
    to the actual prompt/envelope bytes and a parsed + hash-recomputed
    feature snapshot. An empty or garbage artifact is a verification
    error, never an implicit FULL fact.
    """
    problems: list[str] = []

    def role_bytes(path: str, label: str) -> bytes | None:
        data = contents.get(path)
        if data is None:
            problems.append(f"{label}: payload missing from bundle")
            return None
        if len(data) == 0:
            problems.append(f"{label}: empty file cannot count as {label}")
            return None
        return data

    envelope = role_bytes(manifest.producer_envelope.path, "producer_envelope")
    prompt = role_bytes(manifest.prompt_template.path, "prompt_template")
    schema_data = role_bytes(manifest.research_schema.path, "research_schema")
    config = role_bytes(manifest.decision_config.path, "decision_config")
    strategy = role_bytes(manifest.strategy_definition.path, "strategy_definition")
    calib = role_bytes(manifest.calibration.payload_path, "calibration")
    sizing = role_bytes(manifest.sizing.path, "sizing")
    risk = role_bytes(
        manifest.account_risk_snapshot.path, "account_risk_snapshot"
    )
    research = role_bytes(
        manifest.validated_research.path, "validated_research"
    )

    if envelope is not None and sha256_bytes(envelope) != (
        manifest.model_provenance.envelope_sha256
    ):
        problems.append(
            "producer_envelope: bytes do not hash to "
            "model_provenance.envelope_sha256"
        )
    if prompt is not None and sha256_bytes(prompt) != (
        manifest.model_provenance.prompt_sha256
    ):
        problems.append(
            "prompt_template: bytes do not hash to "
            "model_provenance.prompt_sha256 (prompt hash mismatch)"
        )
    if schema_data is not None:
        obj = _parse_json_object(schema_data, "research_schema", problems)
        if obj is not None and "type" not in obj:
            problems.append(
                "research_schema: not a JSON-Schema-shaped object "
                 "(missing 'type')"
            )
    for label, data in (
        ("decision_config", config),
        ("strategy_definition", strategy),
        ("sizing", sizing),
        ("account_risk_snapshot", risk),
        ("validated_research", research),
    ):
        if data is not None:
            _parse_json_object(data, label, problems)
    if calib is not None:
        obj = _parse_json_object(calib, "calibration", problems)
        if obj is not None and str(obj.get("version")) != str(
            manifest.calibration.version
        ):
            problems.append(
                "calibration: payload version does not match "
                "manifest.calibration.version"
            )
    if (
        manifest.feature_snapshot is not None
        and manifest.feature_snapshot.build_status == "ok"
    ):
        fs_data = contents.get(manifest.feature_snapshot.payload_path)
        if fs_data is None:
            problems.append("feature_snapshot: payload missing from bundle")
        else:
            try:
                problems.extend(_feature_snapshot_problems(fs_data))
            except (json.JSONDecodeError, UnicodeDecodeError):
                problems.append("feature_snapshot: payload is not valid JSON")
    return problems


class ReplayBundleManifestV1(_StrictModel):
    """ReplayBundleV1 manifest (issue #236 §2.1 field list).

    Every replay input the review demands as *proof* of
    FULL_STRATEGY_REPLAY — exact config, prompt template, research
    schema, strategy definition, calibration, sizing, risk/account
    snapshot, **the frozen forecast (p_raw/p_calibrated + quotes) and
    the exact-lineage H/D/A counterfactual artifact** — is a
    required, strongly typed file reference. Readiness is **not** a
    manifest field: it is computed by :meth:`BundleStore.readiness`
    from the *verified and fact-checked* manifest and files (PR #237
    review P1-2 + third-round re-review P1-A).
    """

    schema_version: Literal[1] = SCHEMA_VERSION
    bundle_id: str
    #: Fourth-round re-review P1-A: exact lineage identity. The
    #: forecast and counterfactual payloads must carry this exact key
    #: at top level (enforced in :meth:`validate_forecast_payload` /
    #: :meth:`validate_counterfactual_payload`).
    lineage_key: str = Field(..., min_length=1)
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
    forecast: ForecastRef
    counterfactuals: CounterfactualRef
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
    #: #249 R1 P0-2 / R2 P1-1: honesty flag for the strategy-identity
    #: roles (decision_config / strategy_definition / research_schema /
    #: sizing / account_risk_snapshot). ``exact`` = the bytes the
    #: gates actually consumed; ``assembled_partial`` = hand-assembled
    #: by the wiring layer (pre-gate, incomplete risk state) — such
    #: bundles can NEVER classify as FULL_STRATEGY_REPLAY even when
    #: every role verifies as non-empty JSON.
    #:
    #: #249 R2 P1-1: the field is REQUIRED (no model default) — a
    #: manifest missing it must FAIL validation instead of silently
    #: upgrading to the historical default ``exact``. ``exact`` may
    #: only be produced by the future post-gate builder (PR-C2,
    #: TODO #236); the hand-assembled wiring hook always writes
    #: ``assembled_partial``.
    capture_level: Literal["exact", "assembled_partial"]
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
    def _exact_requires_gate_state_file(self) -> Self:
        """#236 PR-C3: ``capture_level=exact`` demands the gate-consumed
        state evidence as a bound file — a manifest claiming exact
        without ``inputs/gate-state.json`` fails validation (the
        contract leg of the three-place exact judgment chain:
        capture refuses to build it, the contract refuses to parse
        it, readiness refuses to upgrade it)."""
        if self.capture_level == "exact" and not any(
            e.path == "inputs/gate-state.json" for e in self.files
        ):
            raise ValueError(
                "capture_level=exact requires inputs/gate-state.json in "
                "the manifest file list (post-gate exact builder, #236 "
                "PR-C3) — an exact claim without the gate-consumed "
                "state evidence is a fake FULL"
            )
        return self

    @model_validator(mode="after")
    def _file_list_covers_references(self) -> Self:
        """Bind every typed ref to its ``files[]`` entry (P1-B).

        A reference is only valid when the same path appears in the
        file list **with the identical sha256 (and byte count for
        entry-shaped refs)**; each required role must point at its
        own distinct file; retrieval refs must live under
        ``inputs/context/`` and be non-empty.
        """
        entries: dict[str, BundleFileEntry] = {e.path: e for e in self.files}
        if len(entries) != len(self.files):
            raise ValueError("duplicate paths in manifest file list")

        def bind_digest(label: str, path: str, digest: str) -> None:
            entry = entries.get(path)
            if entry is None:
                raise ValueError(
                    f"{label} references {path!r} which is not in the "
                    "manifest file list"
                )
            if entry.sha256 != digest:
                raise ValueError(
                    f"{label} sha256 disagrees with the files[] entry for "
                    f"{path!r} ({digest} != {entry.sha256})"
                )

        # typed digest refs
        bind_digest(
            "market_snapshot", self.market_snapshot.payload_path,
            self.market_snapshot.sha256,
        )
        bind_digest(
            "forecast", self.forecast.payload_path, self.forecast.sha256
        )
        bind_digest(
            "counterfactuals", self.counterfactuals.payload_path,
            self.counterfactuals.sha256,
        )
        bind_digest(
            "calibration", self.calibration.payload_path,
            self.calibration.sha256,
        )

        # P1-B: model provenance binds to the actual producer bytes
        # (prompt template + producer envelope).
        prompt_entry = entries.get(self.prompt_template.path)
        if prompt_entry is None or prompt_entry.sha256 != (
            self.model_provenance.prompt_sha256
        ):
            raise ValueError(
                "model_provenance.prompt_sha256 does not match the "
                "prompt_template file entry"
            )
        envelope_entry = entries.get(self.producer_envelope.path)
        if envelope_entry is None or envelope_entry.sha256 != (
            self.model_provenance.envelope_sha256
        ):
            raise ValueError(
                "model_provenance.envelope_sha256 does not match the "
                "producer_envelope file entry"
            )
        if self.feature_snapshot is not None:
            bind_digest(
                "feature_snapshot", self.feature_snapshot.payload_path,
                self.feature_snapshot.sha256,
            )

        # entry-shaped role refs: full hash + byte-count equality
        entry_refs = [
            ("producer_envelope", self.producer_envelope),
            ("prompt_template", self.prompt_template),
            ("research_schema", self.research_schema),
            ("decision_config", self.decision_config),
            ("strategy_definition", self.strategy_definition),
            ("sizing", self.sizing),
            ("account_risk_snapshot", self.account_risk_snapshot),
            ("validated_research", self.validated_research),
        ]
        for label, ref in entry_refs:
            entry = entries.get(ref.path)
            if entry is None:
                raise ValueError(
                    f"{label} references {ref.path!r} which is not in the "
                    "manifest file list"
                )
            if entry.sha256 != ref.sha256 or entry.bytes != ref.bytes:
                raise ValueError(
                    f"{label} sha256/bytes disagree with the files[] entry "
                    f"for {ref.path!r}"
                )
            expected_ns = (
                "outputs/" if label == "validated_research" else "inputs/"
            )
            if not ref.path.startswith(expected_ns):
                raise ValueError(
                    f"{label} must live under {expected_ns}: {ref.path!r}"
                )

        # every required role uses a distinct artifact (P1-B)
        role_paths = [
            self.market_snapshot.payload_path,
            self.forecast.payload_path,
            self.counterfactuals.payload_path,
            self.calibration.payload_path,
            *(ref.path for _, ref in entry_refs),
        ]
        if self.feature_snapshot is not None:
            role_paths.append(self.feature_snapshot.payload_path)
        seen_roles: set[str] = set()
        for path in role_paths:
            if path in seen_roles:
                raise ValueError(
                    f"multiple manifest roles reference the same file "
                    f"{path!r}; each role must bind its own artifact"
                )
            seen_roles.add(path)

        # retrieval refs: frozen context bytes only (P1-B)
        retrieval_paths: set[str] = set(seen_roles)
        for ref in self.retrieval_refs:
            if not ref.path.startswith("inputs/context/"):
                raise ValueError(
                    f"retrieval ref must live under inputs/context/: "
                    f"{ref.path!r} (outputs/ research artifacts are not "
                    "frozen retrieval evidence)"
                )
            entry = entries.get(ref.path)
            if entry is None:
                raise ValueError(
                    f"retrieval ref references {ref.path!r} which is not "
                    "in the manifest file list"
                )
            if entry.sha256 != ref.sha256 or entry.bytes != ref.bytes:
                raise ValueError(
                    f"retrieval ref sha256/bytes disagree with the files[] "
                    f"entry for {ref.path!r}"
                )
            if entry.bytes <= 0:
                raise ValueError(
                    f"retrieval ref {ref.path!r} is empty; an empty file "
                    "cannot count as frozen retrieval content"
                )
            if ref.path in retrieval_paths:
                raise ValueError(
                    f"duplicate retrieval path {ref.path!r}"
                )
            retrieval_paths.add(ref.path)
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


def validate_gate_state_payload(data: bytes | None) -> list[str]:
    """Content-check the post-gate exact-capture state (#236 PR-C3).

    ``capture_level=exact`` is only honest when the gate-consumed
    state is bound AND parseable with the fields the sizing/risk
    gates actually consume (orders_today, the three risk caps, the
    commitment-recovery flag and the gate outcome). Anything missing
    or malformed is a verification problem — the bundle can never
    rest a FULL classification on it.
    """
    if data is None:
        return [
            "gate_state: capture_level=exact requires "
            "inputs/gate-state.json in the bundle"
        ]
    try:
        state = json.loads(data)
    except ValueError:
        return ["gate_state: inputs/gate-state.json is not valid JSON"]
    if not isinstance(state, dict):
        return ["gate_state: inputs/gate-state.json is not a JSON object"]
    problems: list[str] = []
    if state.get("gate_consumed") is not True:
        problems.append(
            "gate_state: gate_consumed must be true for an exact capture"
        )
    if not isinstance(state.get("commitment_recovery"), bool):
        problems.append("gate_state: commitment_recovery must be a boolean")
    orders_today = state.get("orders_today")
    if not isinstance(orders_today, int) or isinstance(orders_today, bool):
        problems.append(
            "gate_state: orders_today must be an integer (gate input)"
        )
    caps = state.get("risk_caps")
    if not isinstance(caps, dict) or not {
        "per_market_cap_usd",
        "daily_originated_cap_usd",
        "unresolved_cap_usd",
    } <= set(caps):
        problems.append(
            "gate_state: risk_caps must carry all three v2 caps "
            "(per_market/daily_originated/unresolved)"
        )
    breaker_block = state.get("risk_not_run_due_to_breaker")
    if breaker_block is not None and not isinstance(breaker_block, bool):
        problems.append(
            "gate_state: risk_not_run_due_to_breaker must be a boolean"
        )
    if "risk_decision" not in state and breaker_block is not True:
        problems.append(
            "gate_state: risk_decision outcome missing (gate output)"
        )
    # #236 PR-C3 review P1-2: a breaker fail-closed IS a real,
    # deterministic gate outcome — the honest serialization records
    # stage=risk_not_run_due_to_breaker (with the failing breaker
    # triple) instead of a risk verdict that never ran. Accept that
    # shape explicitly; anything else must carry the full verdict.
    if breaker_block is True:
        if state.get("stage") != "breaker_blocked":
            problems.append(
                "gate_state: risk_not_run_due_to_breaker requires "
                "stage=breaker_blocked"
            )
        cb = state.get("circuit_breaker")
        if not isinstance(cb, dict) or cb.get("ok") is not False:
            problems.append(
                "gate_state: a breaker-blocked state must carry the "
                "failing circuit_breaker triple (ok=false)"
            )
        if "risk_decision" in state or "risk_exposure" in state:
            problems.append(
                "gate_state: breaker-blocked state must not fabricate a "
                "risk verdict that never ran"
            )
    else:
        # #236 PR-C3 review P1-2: FULL can never rest on a state that
        # lacks the exposures the risk gate actually consumed — the
        # three used values must be present, finite and non-negative.
        exposure = state.get("risk_exposure")
        exp_keys = {"market_used", "daily_used", "unresolved_used"}
        if not isinstance(exposure, dict) or not exp_keys <= set(exposure):
            problems.append(
                "gate_state: risk_exposure must carry all three used "
                "exposures (market_used/daily_used/unresolved_used) "
                "the risk gate consumed"
            )
        else:
            from decimal import InvalidOperation

            for key in sorted(exp_keys):
                try:
                    value = Decimal(str(exposure[key]))
                except (InvalidOperation, ValueError, TypeError):
                    value = None
                if value is None or not value.is_finite() or value < 0:
                    problems.append(
                        f"gate_state: risk_exposure.{key} must be a "
                        "finite non-negative decimal"
                    )
    return problems


class BundleStore:
    """Write-once, content-addressed bundle store.

    Layout under ``root``::

        root/
          replay-bundles/<bundle_id>/manifest.json + bundle files
          blobs/<xx>/<sha256>                       content-addressed evidence

    The store is intentionally a local-filesystem contract: no DB
    writes, no production paths, no network. All filesystem access
    goes through dirfds opened with ``O_NOFOLLOW`` (see P1-C above).
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # -- path safety --------------------------------------------------------

    def bundle_dir(self, bundle_id: str) -> Path:
        validate_bundle_id(bundle_id)
        return self.root / "replay-bundles" / bundle_id

    @contextlib.contextmanager
    def _root_fd(self) -> Iterator[int]:
        # O_NOFOLLOW on the store root itself: a symlinked root is
        # rejected before any read or write (P1-C).
        fd = _open_dir_nofollow(None, self.root)
        try:
            yield fd
        finally:
            os.close(fd)

    @contextlib.contextmanager
    def _bundles_dir_fd(self, *, create: bool) -> Iterator[int]:
        with self._root_fd() as root_fd:
            fd = (
                _ensure_dir(root_fd, "replay-bundles")
                if create
                else _open_dir_nofollow(root_fd, "replay-bundles")
            )
            try:
                yield fd
            finally:
                os.close(fd)

    @contextlib.contextmanager
    def _bundle_dir_fd(self, bundle_id: str, *, create: bool) -> Iterator[int]:
        validate_bundle_id(bundle_id)
        with self._bundles_dir_fd(create=create) as rb_fd:
            fd = (
                _ensure_dir(rb_fd, bundle_id)
                if create
                else _open_dir_nofollow(rb_fd, bundle_id)
            )
            try:
                yield fd
            finally:
                os.close(fd)

    # -- content-addressed blobs ------------------------------------

    def blob_path(self, sha256: str) -> Path:
        if not _SHA256_RE.match(sha256):
            raise ValueError(f"not a sha256 hex digest: {sha256!r}")
        return self.root / "blobs" / sha256[:2] / sha256

    def write_blob(self, data: bytes) -> str:
        """Idempotently store *data*; returns its sha256.

        The ``blobs/`` chain is created/opened with O_NOFOLLOW so a
        replaced ``blobs`` symlink cannot redirect writes outside the
        store (P1-C).
        """
        digest = sha256_bytes(data)
        rel = f"{digest[:2]}/{digest}"
        with self._root_fd() as root_fd:
            blobs_fd = _ensure_dir(root_fd, "blobs")
            try:
                parts = rel.split("/")
                with _open_rel_dir_chain(blobs_fd, parts[:-1], create=True) as d:
                    try:
                        existing = _read_bytes_rel(d, parts[-1])
                    except FileNotFoundError:
                        existing = None
                    if existing is not None:
                        if sha256_bytes(existing) != digest:
                            raise BundleConflictError(
                                f"blob corruption at {self.blob_path(digest)}"
                            )
                        return digest
                    if not _publish_exclusive_rel(
                        d, parts[-1], data, create_parents=False
                    ):
                        # Lost a publication race: re-read and verify the
                        # winner's bytes instead of trusting the address
                        # (fourth-round re-review P1-C fail-closed edge).
                        winner = _read_bytes_rel(d, parts[-1])
                        if sha256_bytes(winner) != digest:
                            raise BundleConflictError(
                                f"blob corruption at {self.blob_path(digest)}"
                            )
                    return digest
            finally:
                os.close(blobs_fd)

    # -- semantic fact checks (P1-A) ----------------------------------

    def _semantic_problems(
        self, manifest: ReplayBundleManifestV1, contents: dict[str, bytes]
    ) -> list[str]:
        """Parse + fact-check the forecast / counterfactual / market
        snapshot payloads. Any problem makes the bundle unverifiable
        (a FULL readiness can never rest on unverified facts)."""
        problems: list[str] = []
        # #236 PR-C3: exact claims rest on the gate-state evidence —
        # verified (not merely present) before anything else.
        if manifest.capture_level == "exact":
            problems.extend(
                validate_gate_state_payload(
                    contents.get("inputs/gate-state.json")
                )
            )
        forecast_data = contents.get(manifest.forecast.payload_path)
        if forecast_data is None:
            return ["forecast payload missing from bundle"]
        forecast, fproblems = validate_forecast_payload(
            forecast_data,
            market_id=manifest.market_id,
            snapshot_id=manifest.market_snapshot.snapshot_id,
            decision_at=manifest.decision_at,
            lineage_key=manifest.lineage_key,
        )
        problems.extend(fproblems)
        cf_data = contents.get(manifest.counterfactuals.payload_path)
        if cf_data is None:
            problems.append("counterfactual payload missing from bundle")
        else:
            problems.extend(
                validate_counterfactual_payload(
                    cf_data,
                    market_id=manifest.market_id,
                    snapshot_id=manifest.market_snapshot.snapshot_id,
                    decision_at=manifest.decision_at,
                    lineage_key=manifest.lineage_key,
                    forecast=forecast,
                )
            )
        snap_data = contents.get(manifest.market_snapshot.payload_path)
        if snap_data is None:
            problems.append("market snapshot payload missing from bundle")
        else:
            problems.extend(
                validate_market_snapshot_binding(
                    snap_data,
                    market_id=manifest.market_id,
                    snapshot_id=manifest.market_snapshot.snapshot_id,
                    forecast=forecast,
                )
            )
        problems.extend(_artifact_problems(manifest, contents))
        return problems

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
        publishes nothing into the published bundle (all payload is
        staged in an isolated ``.staging-*`` directory and published
        whole via atomic no-replace rename — P1-D).
        """
        bdir = self.bundle_dir(manifest.bundle_id)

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

        # P1-A: fact-check the frozen forecast / counterfactual /
        # snapshot payloads *before* anything is published.
        semantic = self._semantic_problems(manifest, files)
        if semantic:
            raise BundleVerificationError(
                f"bundle {manifest.bundle_id}: frozen decision-time "
                "payloads failed fact checks: " + "; ".join(semantic)
            )

        staging = f".staging-{os.getpid()}-{uuid.uuid4().hex[:12]}"
        with self._bundles_dir_fd(create=True) as rb_fd:
            try:
                # reject a non-directory / symlinked bundle dir up
                # front: nothing may be written outside the store.
                try:
                    st = os.stat(
                        manifest.bundle_id, dir_fd=rb_fd, follow_symlinks=False
                    )
                except FileNotFoundError:
                    st = None
                if st is not None and not stat.S_ISDIR(st.st_mode):
                    raise BundlePathError(
                        f"bundle dir path {manifest.bundle_id!r} exists but "
                        "is not a real directory (symlink/special file)"
                    )

                stage_fd = _ensure_dir(rb_fd, staging)
                try:
                    # canonical layout skeleton exists in every bundle
                    for rel in ("inputs", "outputs", "labels"):
                        fd = _ensure_dir(stage_fd, rel)
                        os.close(fd)
                    for rel_path, data in sorted(files.items()):
                        _write_new_file_rel(
                            stage_fd, rel_path, data, create_parents=True
                        )
                    _write_new_file_rel(
                        stage_fd,
                        BUNDLE_LAYOUT["manifest"],
                        manifest.canonical_bytes(),
                        create_parents=False,
                    )
                    # Atomic whole-bundle publication (P1-D): a
                    # no-replace directory rename. Losing a race
                    # leaves the staging tree untouched — no extra
                    # file can leak into the winner's bundle.
                    try:
                        os.rename(
                            staging,
                            manifest.bundle_id,
                            src_dir_fd=rb_fd,
                            dst_dir_fd=rb_fd,
                        )
                        return bdir
                    except OSError as exc:
                        if exc.errno not in (
                            errno.ENOTEMPTY, errno.EEXIST, errno.ENOTDIR,
                            errno.EISDIR,
                        ):
                            raise
                finally:
                    os.close(stage_fd)

                # The bundle dir already exists: either published
                # (idempotency / conflict) or a crash orphan.
                b_fd = _open_dir_nofollow(rb_fd, manifest.bundle_id)
                try:
                    try:
                        mbytes = _read_bytes_rel(b_fd, BUNDLE_LAYOUT["manifest"])
                    except FileNotFoundError:
                        mbytes = None
                    if mbytes is not None:
                        try:
                            existing = ReplayBundleManifestV1.model_validate(
                                json.loads(mbytes)
                            )
                        except BundlePathError:
                            raise
                        except Exception as exc:
                            raise BundleVerificationError(
                                f"bundle {manifest.bundle_id}: published "
                                f"manifest is invalid: {exc}"
                            ) from exc
                        if existing.bundle_id != manifest.bundle_id:
                            # copied manifest: directory id must bind
                            # (fourth-round re-review P1-A)
                            raise BundleConflictError(
                                f"bundle directory {manifest.bundle_id!r} "
                                f"holds the manifest of bundle "
                                f"{existing.bundle_id!r}"
                            )
                        if existing.semantic_digest() != manifest.semantic_digest():
                            raise BundleConflictError(
                                f"bundle {manifest.bundle_id} already "
                                "finalized with different semantic content; "
                                "overwrite is forbidden (issue #236 §2.4)"
                            )
                        if not self._bundle_matches_at(b_fd):
                            raise BundleVerificationError(
                                f"bundle {manifest.bundle_id}: published "
                                "manifest does not match its own files "
                                "(tamper/corruption)"
                            )
                        return bdir
                    # Crash orphan: adopt file-by-file, no-replace.
                    # Any pre-existing file outside the manifest's
                    # file list must fail closed *before* publication
                    # (fourth-round re-review P1-C edge) — never
                    # publish first and let a later verify discover
                    # the orphan extras.
                    listed = {e.path for e in manifest.files}
                    try:
                        for rel in _walk_files(b_fd):
                            if rel != BUNDLE_LAYOUT["manifest"] and (
                                rel not in listed
                            ):
                                raise BundleConflictError(
                                    "crash orphan holds files outside the "
                                    f"manifest file list: {rel}"
                                )
                    except BundlePathError as exc:
                        raise BundleConflictError(
                            f"crash orphan holds a non-regular entry: {exc}"
                        ) from exc
                    linked: list[str] = []
                    for rel_path in sorted(files):
                        published = _publish_exclusive_rel(
                            b_fd, rel_path, files[rel_path], create_parents=True
                        )
                        if published:
                            linked.append(rel_path)
                            continue
                        try:
                            existing = _read_bytes_rel(b_fd, rel_path)
                        except OSError as exc:
                            raise BundleConflictError(
                                f"{rel_path} exists but is unreadable "
                                f"(symlink?): {exc}"
                            ) from exc
                        if sha256_bytes(existing) != sha256_bytes(files[rel_path]):
                            raise BundleConflictError(
                                f"{rel_path} exists with different bytes"
                            )
                    manifest_bytes = manifest.canonical_bytes()
                    if not _publish_exclusive_rel(
                        b_fd, BUNDLE_LAYOUT["manifest"], manifest_bytes,
                        create_parents=False,
                    ):
                        # Lost the manifest race to a different
                        # bundle: roll back everything only we added
                        # so the published bundle keeps exactly the
                        # winner's file set (P1-D pollution fix).
                        try:
                            winner = ReplayBundleManifestV1.model_validate(
                                json.loads(
                                    _read_bytes_rel(
                                        b_fd, BUNDLE_LAYOUT["manifest"]
                                    )
                                )
                            )
                        except Exception as exc:
                            raise BundleVerificationError(
                                f"bundle {manifest.bundle_id}: winner "
                                f"manifest is invalid: {exc}"
                            ) from exc
                        if winner.semantic_digest() != manifest.semantic_digest():
                            winner_files = {e.path for e in winner.files}
                            for rel_path in linked:
                                if rel_path not in winner_files:
                                    try:
                                        _unlink_rel(b_fd, rel_path)
                                    except OSError:
                                        pass
                            raise BundleConflictError(
                                f"bundle {manifest.bundle_id} concurrently "
                                "finalized with different semantic content "
                                "(issue #236 §2.4)"
                            )
                    return bdir
                finally:
                    os.close(b_fd)
            finally:
                # staging was renamed away on success; on failure it
                # is private garbage — sweep it **through the still-open
                # rb_fd** (dirfd-safe recursive unlink, no path
                # re-resolution; fourth-round re-review P1-C: a
                # swapped ``replay-bundles`` symlink must never make
                # cleanup touch an outside directory).
                _rmtree_rel(rb_fd, staging)

    def _bundle_matches_at(self, dir_fd: int) -> bool:
        """Full verification at a bundle dirfd against its *on-disk*
        manifest: every listed file matches, no unlisted file exists,
        the manifest parses and is canonically encoded."""
        try:
            mbytes = _read_bytes_rel(dir_fd, BUNDLE_LAYOUT["manifest"])
            manifest = ReplayBundleManifestV1.model_validate(
                json.loads(mbytes)
            )
            if mbytes != manifest.canonical_bytes():
                return False
        except OSError:
            return False
        listed = {e.path for e in manifest.files}
        try:
            for rel in _walk_files(dir_fd):
                if rel == BUNDLE_LAYOUT["manifest"]:
                    continue
                if rel not in listed:
                    return False
        except BundlePathError:
            return False
        for entry in manifest.files:
            try:
                data = _read_bytes_rel(dir_fd, entry.path)
            except OSError:
                return False
            if len(data) != entry.bytes or sha256_bytes(data) != entry.sha256:
                return False
        return True

    def load_manifest(self, bundle_id: str) -> ReplayBundleManifestV1:
        validate_bundle_id(bundle_id)
        with self._bundle_dir_fd(bundle_id, create=False) as b_fd:
            try:
                mbytes = _read_bytes_rel(b_fd, BUNDLE_LAYOUT["manifest"])
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise BundlePathError(
                        f"symlinked manifest forbidden: {bundle_id}"
                    ) from exc
                raise FileNotFoundError(self.bundle_dir(bundle_id)) from exc
            try:
                manifest = ReplayBundleManifestV1.model_validate(
                    json.loads(mbytes)
                )
            except BundlePathError:
                raise
            except Exception as exc:
                raise BundleVerificationError(
                    f"bundle {bundle_id}: manifest is invalid: {exc}"
                ) from exc
            # P1-A (fourth round): the on-disk manifest must belong to
            # P1-A (fourth round): the on-disk manifest must belong to
            # this directory — a copied manifest must never verify.
            if manifest.bundle_id != bundle_id:
                raise BundleVerificationError(
                    f"bundle directory {bundle_id!r} holds the manifest "
                    f"of bundle {manifest.bundle_id!r}"
                )
            return manifest

    def verify_bundle(self, bundle_id: str) -> ReplayBundleManifestV1:
        """Verify a finalized bundle against its manifest.

        Raises :class:`BundleVerificationError` on any mismatch:
        missing file, byte-count or sha256 divergence, tampered
        manifest, unexpected schema, **any unlisted non-system /
        non-``.tmp-*`` file** (P1-D), or frozen decision-time
        payloads that fail the P1-A fact checks. Returns the
        validated manifest.
        """
        with self._bundle_dir_fd(bundle_id, create=False) as b_fd:
            try:
                mbytes = _read_bytes_rel(b_fd, BUNDLE_LAYOUT["manifest"])
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise BundlePathError(
                        f"symlinked manifest forbidden: {bundle_id}"
                    ) from exc
                raise FileNotFoundError(self.bundle_dir(bundle_id)) from exc
            try:
                manifest = ReplayBundleManifestV1.model_validate(
                    json.loads(mbytes)
                )
            except BundlePathError:
                raise
            except Exception as exc:
                raise BundleVerificationError(
                    f"bundle {bundle_id}: manifest is invalid: {exc}"
                ) from exc
            if manifest.bundle_id != bundle_id:
                raise BundleVerificationError(
                    f"bundle directory {bundle_id!r} holds the manifest "
                    f"of bundle {manifest.bundle_id!r}"
                )
            errors: list[str] = []
            contents: dict[str, bytes] = {}
            for entry in manifest.files:
                try:
                    data = _read_bytes_rel(b_fd, entry.path)
                except OSError as exc:
                    errors.append(f"missing/unreadable file: {entry.path} ({exc})")
                    continue
                contents[entry.path] = data
                if len(data) != entry.bytes:
                    errors.append(
                        f"byte count mismatch: {entry.path} "
                        f"({len(data)} != {entry.bytes})"
                    )
                if sha256_bytes(data) != entry.sha256:
                    errors.append(f"sha256 mismatch: {entry.path}")
            for rel in ("inputs", "outputs", "labels"):
                try:
                    fd = _open_dir_nofollow(b_fd, rel)
                    os.close(fd)
                except OSError:
                    errors.append(f"missing layout directory: {rel}/")
            listed = {e.path for e in manifest.files}
            try:
                for rel in _walk_files(b_fd):
                    if rel == BUNDLE_LAYOUT["manifest"] or rel in listed:
                        continue
                    if rel.split("/")[0] in _SYSTEM_TOP_LEVEL and "/" not in rel:
                        continue
                    errors.append(
                        f"unlisted file present in bundle: {rel}"
                    )
            except BundlePathError as exc:
                errors.append(str(exc))
            errors.extend(self._semantic_problems(manifest, contents))
            if errors:
                raise BundleVerificationError(
                    f"bundle {bundle_id} failed verification: "
                    + "; ".join(errors)
                )
            return manifest

    def readiness(self, bundle_id: str) -> ReadinessClassification:
        """Verifier-computed replay readiness (PR #237 review P1-2).

        The manifest carries **no** readiness field; readiness is
        recomputed from the verified manifest and files and can never
        be declared by the writer. Every ``True`` below corresponds
        to a check :meth:`verify_bundle` actually performed on the
        bundle bytes (hash equality + the P1-A fact checks + the
        fourth-round P1-B *content* checks on every required role:
        non-empty bytes, JSON parsing, calibration-version binding,
        provenance prompt/envelope hash binding and a parsed +
        hash-recomputed feature snapshot) — see
        :meth:`_semantic_problems` / :meth:`_artifact_problems`.
        """
        manifest = self.verify_bundle(bundle_id)
        facts = LineageFacts(
            # forecast payload parsed: p_raw/p_calibrated complete
            # H/D/A maps, finite, in range, sums ≈ 1 (P1-A)
            has_forecast_row=True,
            # counterfactual payload parsed: exactly one row per
            # H/D/A, full numeric field set, same market/snapshot/
            # decision time, quotes agree with the frozen forecast
            has_counterfactual_rows=True,
            # market snapshot payload parsed and bound (same market,
            # same snapshot id, reproduces the frozen bid/ask quotes)
            has_market_snapshot=True,
            market_snapshot_valid=True,
            # strategy_definition/decision_config parsed as non-empty
            # JSON objects and calibration payload/version binding
            # verified (P1-B content checks), not just hash-present
            has_strategy_identity=True,
            # sizing + account_risk_snapshot parsed as non-empty JSON
            has_sizing_risk_identity=True,
            # #249 R1 P0-2: assembled (hand-built, pre-gate) strategy
            # roles never count towards FULL — explicit downgrade.
            strategy_identity_assembled=(
                manifest.capture_level != "exact"
            ),
            sizing_risk_identity_assembled=(
                manifest.capture_level != "exact"
            ),
            # provenance prompt_sha256/envelope_sha256 match the
            # actual prompt/envelope bytes (P1-B hash binding)
            has_model_provenance=True,
            # prompt bytes hash to provenance.prompt_sha256 — a real
            # recomputation against the frozen bytes, not a claim
            prompt_hash_verified=True,
            has_prompt_bytes=True,
            has_envelope=True,
            # feature snapshot is genuinely conditional
            has_feature_snapshot=(
                manifest.feature_snapshot is not None
                and manifest.feature_snapshot.build_status == "ok"
            ),
            feature_snapshot_build_failed=(
                manifest.feature_snapshot is not None
                and manifest.feature_snapshot.build_status != "ok"
            ),
            # retrieval refs are verified non-empty bytes under
            # inputs/context/ (P1-B), never outputs/ artifacts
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
    "CounterfactualRef",
    "FeatureSnapshotRef",
    "ForecastRef",
    "FORBIDDEN_INPUT_ENTRIES",
    "ModelProvenance",
    "OUTCOMES",
    "ReplayBundleManifestV1",
    "SnapshotRef",
    "canonical_json",
    "json_schema",
    "sha256_bytes",
    "sha256_file",
    "validate_bundle_id",
    "validate_bundle_rel_path",
    "validate_counterfactual_payload",
    "validate_forecast_payload",
    "validate_gate_state_payload",
    "validate_market_snapshot_binding",
    # re-exported for the reason-code universe assertions
    "REASON_CODES",
]
