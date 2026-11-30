"""Issue #580 ②: pointer-based feature-snapshot delivery for v1s envelopes.

Root cause (issue #576/#580 ②): the v1s-shadow delegation envelope
embedded the FULL saturated PIT snapshot inline
(``feature_snapshot``), pushing the envelope past the sessions_spawn
``task`` length cap — the specialist received a truncated candidate
block and no contract at all.

Fix: the snapshot payload is persisted to a file NEXT TO the staging
artifact (same ``.staging`` directory, same run tree) and the envelope
carries a POINTER block instead of the payload:

- ``path``: absolute resolved file path (UTF-8 canonical JSON bytes);
- ``sha256``: hex digest over the exact file bytes;
- ``size_bytes``: byte count of the file.

The specialist-side contract is FAIL-CLOSED: read the file, verify
sha256 + size_bytes over the raw bytes, and refuse the task when the
file is missing, unreadable, size-mismatched, or hash-mismatched —
never proceed on partial or unverified data.

The pointer resolution is also used by repo-side consumers
(:mod:`trader.lessons.v1s_snapshot_pairs`) with the same fail-closed
semantics (an unverifiable pointer yields no case, never a fabricated
one).
"""

from __future__ import annotations

import hashlib
import json
import os
from logging import getLogger
from pathlib import Path
from typing import Any

_LOGGER = getLogger(__name__)

#: Envelope key carrying the pointer block (replaces the inline
#: ``feature_snapshot`` payload when pointer mode is on).
SNAPSHOT_POINTER_KEY = "feature_snapshot_pointer"

#: Contract prose shipped in the envelope next to the pointer.
SNAPSHOT_POINTER_CONTRACT = (
    "The full feature snapshot is NOT inline in this envelope. Read the "
    "file at feature_snapshot_pointer.path (absolute path, UTF-8 JSON). "
    "FAIL-CLOSED verification before use: (1) file must exist and be "
    "readable; (2) raw byte count must equal size_bytes; (3) sha256 of "
    "the raw bytes must equal sha256. Any mismatch or missing file means "
    "the contract is broken — REFUSE the task (report the mismatch, "
    "never proceed on partial or unverified data, never fabricate the "
    "missing fields)."
)

#: Marker persisted inside the snapshot file for self-description
#: (audit; the pointer block remains the authority).
_SNAPSHOT_FILE_SCHEMA = "feature_snapshot_file/1"


class SnapshotPointerError(Exception):
    """Fail-closed pointer verification failure (missing/corrupt/mismatch)."""


def canonical_snapshot_file_bytes(payload: dict[str, Any]) -> bytes:
    """Deterministic canonical serialization for snapshot files.

    Same canonicalization as
    :func:`trader.football.pit_saturated.canonical_snapshot_json`
    (``sort_keys=True, ensure_ascii=False``) so the v1s provider's
    input_ref ``payload_hash`` and the pointer ``sha256`` agree for
    saturated PIT payloads.
    """
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False
    ).encode("utf-8")


def write_snapshot_file(
    payload: dict[str, Any],
    snapshot_path: Path,
) -> dict[str, Any]:
    """Persist the snapshot payload atomically; return the pointer block.

    The write is idempotent: the same payload rewrites the same bytes
    (the pointer block is deterministic), so attempt-1/attempt-2
    envelopes of one delegation reference one stable file.

    Market-blind deep defense (PR #582 review P1-1): the payload is
    scanned with ``assert_market_blind`` BEFORE anything is written,
    so pointer mode cannot silently bypass the envelope-level guard —
    a snapshot carrying a forbidden market key (price/mid/q/…) is
    refused here, fail-closed, even though the envelope only carries
    the pointer block afterwards.
    """
    from trader.market_blind import assert_market_blind

    assert_market_blind(payload)
    blob = canonical_snapshot_file_bytes(payload)
    snapshot_path = Path(snapshot_path)
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = snapshot_path.with_suffix(snapshot_path.suffix + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(blob)
            fh.flush()
            os.fsync(fh.fileno())  # PR #582 review P3-2: file durability
        os.replace(tmp, snapshot_path)
        # PR #582 review P3-2: directory-entry durability
        dir_fd = os.open(snapshot_path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except BaseException:
        # minimal cleanup: never leave a .tmp residue behind on failure
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return {
        "path": str(snapshot_path.resolve()),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "size_bytes": len(blob),
    }


def read_snapshot_file(
    pointer: dict[str, Any] | None,
    *,
    allowed_root: Path | str | None = None,
) -> dict[str, Any]:
    """Fail-closed pointer resolution: read + verify + parse.

    Raises :class:`SnapshotPointerError` when the pointer block is
    malformed, the file is missing/unreadable, the byte count
    disagrees with ``size_bytes``, the sha256 of the raw bytes
    disagrees with ``sha256``, the resolved path escapes
    ``allowed_root`` (PR #582 review P2-3), or the final path
    component is a symbolic link. Never returns partial or
    unverified data.
    """
    if not isinstance(pointer, dict):
        raise SnapshotPointerError("snapshot pointer block missing")
    for field in ("path", "sha256", "size_bytes"):
        if field not in pointer:
            raise SnapshotPointerError(
                f"snapshot pointer missing field {field!r}"
            )
    path = Path(str(pointer["path"]))
    resolved = path.resolve()
    if allowed_root is not None:
        root = Path(allowed_root).resolve()
        if not resolved.is_relative_to(root):
            raise SnapshotPointerError(
                f"snapshot pointer path escapes allowed root {root}: {path}"
            )
    # final component must not be a symlink (PR #582 review P2-3):
    # a swapped symlink could pass sha/size verification while
    # pointing the consumer somewhere else entirely.
    if path.is_symlink():
        raise SnapshotPointerError(
            f"snapshot pointer path is a symlink: {path}"
        )
    try:
        blob = resolved.read_bytes()
    except OSError as exc:
        raise SnapshotPointerError(
            f"snapshot file unreadable: {path}"
        ) from exc
    expected_size = int(pointer["size_bytes"])
    if len(blob) != expected_size:
        raise SnapshotPointerError(
            f"snapshot file size mismatch: {path} "
            f"({len(blob)} bytes != pointer {expected_size})"
        )
    digest = hashlib.sha256(blob).hexdigest()
    if digest != str(pointer["sha256"]):
        raise SnapshotPointerError(
            f"snapshot file sha256 mismatch: {path} "
            f"({digest} != pointer {pointer['sha256']})"
        )
    try:
        payload = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SnapshotPointerError(
            f"snapshot file is not valid UTF-8 JSON: {path}"
        ) from exc
    if not isinstance(payload, dict):
        raise SnapshotPointerError(
            f"snapshot file root is not a JSON object: {path}"
        )
    return payload


__all__ = [
    "SNAPSHOT_POINTER_CONTRACT",
    "SNAPSHOT_POINTER_KEY",
    "SnapshotPointerError",
    "canonical_snapshot_file_bytes",
    "read_snapshot_file",
    "write_snapshot_file",
]
