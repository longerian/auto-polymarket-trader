"""Issue #236 PR-C: pipeline wiring for decision-time capture.

Three fail-open hooks (capture NEVER blocks the trading path):

1. :func:`persist_dispatch_capture` — k3_dispatch side, called right
   after the T24 envelope message is rendered; durably copies the
   exact envelope + prompt-message bytes and the model-identity
   fields under ``<runs_dir>/capture/<run_id>/<task_id>/``.
2. :func:`capture_v2_decision_bundle` — pipeline_v2 side, called at
   the end of ``run_v2_decision`` (forecast + counterfactuals frozen);
   assembles a :class:`DecisionTimeCapture` from the in-scope join
   artifacts plus the dispatch-capture sidecar and publishes the
   bundle via ``safe_finalize`` (never raises).
3. :func:`capture_settlement_label` — settlement side; appends the
   post-game label to the bundle's isolated label chain.

The bundle store root defaults to ``<repo>/data`` so bundles land in
``data/replay-bundles/`` — the tree already covered by the PR-B
backup contract.

#236 PR-C mount-point status (#249 R1 P1-3 honest scope statement):

- WIRED (PR-C1, #249): dispatch sidecar (``persist_dispatch_capture``),
  decision bundle (``capture_v2_decision_bundle``), settlement
  label (``capture_settlement_label``).
- WIRED (PR-C2, #236): raw producer response
  (``persist_raw_producer_response`` — spawn stdout, write-once,
  size-capped/excerpt-degraded, secret-refused), delegation receipt
  (ledger lookup bound into the bundle), feature snapshot into
  ``run_v2_decision`` bundles (durable evidence chain: receipt
  status + envelope input_ref + hash-verified warehouse row, bound
  as the EXACT inline decision-time bytes — #259 P1-3),
  retrieval references (envelope context manifest frozen as its own
  references-only evidence artifact, NOT counted as retrieval
  content — #259 P1-4), strategy-plan sidecars
  (``persist_strategy_plan_capture`` at the T-24/T-2 plan write
  points) and the T-2 dispatcher claim sidecar
  (``persist_t2_dispatch_capture`` — occurrence + claim-count
  scoped, same fence semantics as T24; the T-2 escalation research
  branch reuses the T24 dispatch sidecar).
- TODO(#236) PR-C3: post-gate ``capture_level=exact`` builder (the
  full gate-consumed state: orders_today, three exposure classes,
  risk caps, generation/recovery state, real schema/calibrator
  bytes); producer-SESSION retrieval bytes (the parent only sees
  the references manifest today); per-market T2-phase bundle
  assembly with v1 forecast outputs.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from trader.dbpaths import repo_root
from trader.replay.capture import (
    _BUNDLE_ID_SANITIZE,
    DecisionTimeCapture,
    append_settlement_label,
    derive_bundle_id,
)
from trader.replay.contract import BundleStore, sha256_bytes
from trader.replay.readiness import (
    ALL_REASON_CODES,
    CAPTURE_HOOK_EXCEPTION,
    DELEGATION_RECEIPT_NOT_FOUND,
    DISPATCH_CAPTURE_CONFLICT,
    DISPATCH_CAPTURE_DIR_NOT_FOUND,
    FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
    GATE_STATE_MISSING_FOR_EXACT,
    RAW_PRODUCER_RESPONSE_DEGRADED,
    RETRIEVAL_CAPTURE_DEGRADED,
    RETRIEVAL_CAPTURE_FAILED,
    T2_DISPATCH_CAPTURE_DIR_NOT_FOUND,
)

logger = logging.getLogger(__name__)

# PR #259 final-review P1-1: this module lives at
# ``<repo>/trader/replay/pipeline_hooks.py`` — ``parent.parent``
# resolved to ``<repo>/trader`` and the default store/runs roots
# pointed at ``<repo>/trader/data`` / ``<repo>/trader/runs`` (outside
# the PR-B backup contract, never created by production). Resolve the
# repo root via the SSOT helper instead of path arithmetic.
_REPO_ROOT = repo_root()


def _default_runs_dir() -> Path:
    """Default runs tree (SSOT with the hook signatures' default)."""
    return _REPO_ROOT / "runs"


def default_runs_dir() -> Path:
    """Public alias of :func:`_default_runs_dir` (#281 review P3-3).

    Cross-module callers (e.g. ``trader.daily``) must not reach into
    the ``_``-private name; the private name stays for backwards
    compatibility with intra-module call sites.
    """
    return _default_runs_dir()
CAPTURE_DIRNAME = "capture"

#: Poison marker written into a dispatch sidecar when the SAME
#: (dispatch_id, attempt) is persisted with DIFFERENT bytes (#249
#: R2 P0). Its presence makes the sidecar unusable as bundle
#: evidence: the resolver refuses to publish a bundle from it.
CONFLICT_MARKER_NAME = "conflict.json"

#: ``attempt-<n>`` claim-sidecar directory name (``n`` numeric).
#: Numeric ordinals, never lexicographic comparisons (#284 P2-2).
_T2_ATTEMPT_DIR_RE = re.compile(r"^attempt-(\d+)$")

#: Per-attempt sidecar lock file (#249 R3 P0). The resolver's
#: "confirm-no-conflict → read → finalize" and every conflict
#: writer's "detect → poison" section hold an exclusive flock on
#: ``<attempt-dir>/.lock`` — the check-then-act TOCTOU window between
#: the marker check and bundle publication is closed by mutual
#: exclusion, not by a second check.
SIDECAR_LOCK_NAME = ".lock"


@contextmanager
def sidecar_exclusive_lock(d: Path) -> Iterator[None]:
    """Exclusive (LOCK_EX) flock on ``<attempt-dir>/.lock``.

    #249 R3 P0 TOCTOU closer. The lock file is a RUNTIME ARTIFACT:
    it is created with plain ``O_CREAT`` (no ``O_EXCL`` — concurrent
    creators share one file), carries no content and never
    participates in the bundle payload or the write-once fence
    (only ``envelope.json`` / ``prompt-message.bin`` / ``identity*.json``
    and ``conflict.json`` are fence-relevant).

    Holders:

    - the resolver (:func:`capture_v2_decision_bundle`) holds it for
      the WHOLE "confirm-no-conflict → read sidecar → re-check →
      finalize-publish" section;
    - every conflict writer (:func:`persist_dispatch_capture`,
      :func:`record_dispatch_capture_fallback`) holds it for the
      whole "detect → write conflict.json → journal" section.

    Mutual exclusion — not a second ``is_file()`` check — closes the
    check-then-act window: a lock-respecting writer can never drop
    ``conflict.json`` between the resolver's check and publication.
    The resolver still re-checks the marker under the lock right
    before finalize so even a lock-bypassing (rogue) writer cannot
    get a poisoned sidecar published.
    """
    fd = os.open(d / SIDECAR_LOCK_NAME, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # releases the flock


def _conflict_marker_present(d: Path) -> bool:
    """Poison-marker check (single choke-point; also a deterministic
    test pause-point for the R3 P0 race regression)."""
    return (d / CONFLICT_MARKER_NAME).is_file()


class DispatchCaptureConflictError(RuntimeError):
    """Same (dispatch_id, attempt) persisted with conflicting bytes.

    #249 R2 P0: the write-once fence does not merely "keep the old
    value and continue" — the sidecar scope is POISONED with a
    durable conflict marker (both sha256 evidence) and the failure
    is journaled. Production callers treat this as capture failure
    (fail-open for the trading path: spawn continues), but the
    evidence chain is fail-closed: no bundle may ever be published
    from a poisoned sidecar.
    """


class CaptureJournalError(RuntimeError):
    """Capture-failure journal is unreadable/corrupt (fail-closed)."""


def _fail_open(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:  # noqa: BLE001 — capture must never block trades
        logger.exception("replay capture hook failed (fail-open)")
        return None


def _write_all(fd: int, data: bytes) -> None:
    """Full write (partial-write safe)."""
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def _fsync_dir(path: Path) -> None:
    """Best-effort directory fsync (crash-durable rename/append)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:  # pragma: no cover - platform without dir open
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _durable_create(path: Path, data: bytes) -> None:
    """O_EXCL create + write-all + fsync (never silently partial)."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        _write_all(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def _poison_sidecar_conflict(
    d: Path,
    incoming: dict[str, bytes],
    conflict_files: list[str],
    *,
    dispatch_id: str,
    attempt: int,
) -> Path:
    """Durably poison a conflicting sidecar scope (#249 R2 P0).

    Appends (O_APPEND, fsync'd) a conflict record carrying BOTH
    sha256 evidence (existing vs incoming) per conflicting file, so
    a Gate-0 audit can enumerate exactly what collided. After this,
    :func:`capture_v2_decision_bundle` refuses to publish any bundle
    bound to this sidecar.
    """
    evidence = {
        "reason": "dispatch_capture_conflict",
        "dispatch_id": dispatch_id,
        "attempt": attempt,
        "detected_at": _fallback_now_iso(),
        "conflicting_files": [],
    }
    for name in conflict_files:
        existing = d / name
        evidence["conflicting_files"].append(
            {
                "file": name,
                "existing_sha256": (
                    sha256_bytes(existing.read_bytes())
                    if existing.is_file()
                    else None
                ),
                "incoming_sha256": sha256_bytes(incoming[name]),
            }
        )
    marker = d / CONFLICT_MARKER_NAME
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        _write_all(fd, json.dumps(evidence, sort_keys=True).encode() + b"\n")
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_dir(d)
    return marker


# ----------------------------------------------------------------------
# 1. dispatch-side capture (k3_dispatch)
# ----------------------------------------------------------------------


def _attempt_dir(
    runs_dir: str | Path, run_id: str, task_id: str, dispatch_id: str, attempt: int
) -> Path:
    """#249 R1 P0-1: sidecar dirs are scoped by ``dispatch_id`` AND
    ``attempt`` — one physical delegation occurrence owns exactly
    one directory; cross-dispatch / cross-attempt provenance can
    never overwrite or alias each other.

    Layout (write side — ALWAYS this structure):

        <runs>/capture/<run_id>/<task_id>/<dispatch_id>/attempt-<n>/

    Legacy pre-#249 flat dirs (``capture/<run>/<task>/``) remain
    READ-compatible via :func:`_resolve_dispatch_sidecar` only.
    """
    return (
        Path(runs_dir)
        / CAPTURE_DIRNAME
        / run_id
        / task_id
        / dispatch_id
        / f"attempt-{max(1, int(attempt))}"
    )


def persist_dispatch_capture(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    envelope_path: str | Path,
    message_path: str | Path,
    requested_model: str,
    effective_model: str,
    fallback_used: bool,
    attempt: int,
    dispatch_id: str | None,
    fallback_reason: str | None = None,
    sampling: dict[str, Any] | None = None,
) -> Path | None:
    """Durable copy of the exact envelope + prompt-message bytes.

    Written BEFORE the specialist spawn so a crash mid-research still
    leaves the exact producer inputs on disk for bundle assembly.

    #249 R1 P0-1: the sidecar is scoped by ``dispatch_id + attempt``
    and every publication is a whole-DIRECTORY atomic rename — the
    three files of one attempt are always from ONE writer (a
    concurrent mixed envelope=A / prompt=B directory can never be
    observed). ``dispatch_id`` is REQUIRED (no legacy write shape).

    #249 R2 P0 (fail-closed evidence on conflict): publishing the
    SAME (dispatch_id, attempt) with DIFFERENT bytes raises
    :class:`DispatchCaptureConflictError` after (a) durably
    poisoning the sidecar scope with ``conflict.json`` (both sha256
    evidence) and (b) appending a ``dispatch_capture_conflict"
    record to the capture-failure journal. The write-once fence is
    never relaxed; identical bytes remain an idempotent no-op.
    """
    if not dispatch_id:
        raise ValueError(
            "persist_dispatch_capture requires dispatch_id "
            "(dispatch-scoped sidecar, #249 R1 P0-1)"
        )
    d = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt)
    d.parent.mkdir(parents=True, exist_ok=True)
    # v1 wiring: the rendered delegation message IS the envelope
    # record (exact bytes, hash-bound into the bundle manifest)
    files: dict[str, bytes] = {
        "envelope.json": Path(envelope_path).read_bytes(),
        "prompt-message.bin": Path(message_path).read_bytes(),
        "identity.json": json.dumps(
            {
                "requested_model": requested_model,
                "effective_model": effective_model,
                "fallback_used": fallback_used,
                "attempt": attempt,
                "dispatch_id": dispatch_id,
                "fallback_reason": fallback_reason,
                "sampling": sampling or {},
            },
            sort_keys=True,
        ).encode(),
    }
    # Private staging + atomic directory rename: the attempt dir is
    # either absent (first publish wins) or fully published by ONE
    # writer — a half-written or mixed triple is unobservable.
    staging = d.parent / f".staging-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        for name, data in files.items():
            _durable_create(staging / name, data)
        _fsync_dir(staging)
        try:
            os.rename(staging, d)
        except OSError:
            if not d.is_dir():
                raise
            shutil.rmtree(staging, ignore_errors=True)
            # #249 R3 P0: "detect → poison → journal" holds the
            # sidecar exclusive lock for its WHOLE duration — the
            # resolver's check/read/finalize section can never
            # observe the sidecar mid-poisoning, and vice versa.
            with sidecar_exclusive_lock(d):
                conflict_files = [
                    name
                    for name, data in files.items()
                    if not (d / name).is_file()
                    or (d / name).read_bytes() != data
                ]
                if not conflict_files:
                    return d  # idempotent re-publish of identical bytes
                _poison_sidecar_conflict(
                    d,
                    files,
                    conflict_files,
                    dispatch_id=dispatch_id,
                    attempt=attempt,
                )
                _fail_open(
                    record_capture_failure,
                    runs_dir=Path(runs_dir),
                    run_id=run_id,
                    bundle_id="unknown",
                    lineage_key=f"{run_id}:{task_id}",
                    market_id=task_id,
                    reason_code=DISPATCH_CAPTURE_CONFLICT,
                    detail=(
                        f"conflicting bytes for dispatch {dispatch_id!r} "
                        f"attempt {attempt}: {conflict_files}"
                    ),
                )
            raise DispatchCaptureConflictError(
                f"dispatch capture sidecar {d} already holds DIFFERENT "
                f"bytes for files {conflict_files}; scope poisoned with "
                f"{CONFLICT_MARKER_NAME} (write-once fence, #249 R2 P0)"
            )
        _fsync_dir(d.parent)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return d


def record_dispatch_capture_fallback(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    effective_model: str,
    fallback_used: bool,
    fallback_reason: str | None = None,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> Path | None:
    """#236 review P1-1: post-fallback identity update (write-once).

    The pre-spawn ``identity.json`` records the REQUESTED identity
    (kimi/k3, fallback_used=False). When a proven native fallback
    actually executed GLM, the sidecar must reflect the TRUTHFUL
    identity or the replay bundle forever misattributes the producer.

    #249 R1 P0-1: the fallback record is scoped to the SAME
    ``dispatch_id + attempt`` directory as the pre-spawn identity —
    a LATER dispatch's pure-K3 sidecar can never be overwritten by a
    STALE fallback record from an earlier dispatch of the same task.

    #249 R2 P0: a conflicting re-record (same file, different bytes)
    poisons the sidecar scope instead of "keeping the old value
    quietly" — same conflict marker + journal as the main sidecar
    files. Identical bytes stay an idempotent no-op.
    """
    if not dispatch_id:
        raise ValueError(
            "record_dispatch_capture_fallback requires dispatch_id "
            "(dispatch-scoped sidecar, #249 R1 P0-1)"
        )
    d = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt)
    if not d.is_dir():
        return None
    p = d / "identity-fallback.json"
    body = json.dumps(
        {
            "effective_model": effective_model,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "attempt": attempt,
            "dispatch_id": dispatch_id,
            "recorded_at": _fallback_now_iso(),
        },
        sort_keys=True,
    ).encode()
    incoming = json.loads(body)
    # #249 R4 P0: the FIRST create, the idempotent comparison AND
    # the conflict poisoning ALL run inside the SAME sidecar
    # exclusive lock as the resolver — a first-time fallback writer
    # that starts while the resolver holds the lock for its
    # "confirm-no-conflict → read → finalize" section BLOCKS until
    # publication completes, so the resolver can never observe a
    # half-written identity-fallback.json (and misread it as an
    # empty fallback) or miss a real GLM fallback that happened
    # before it read the sidecar. Production ordering note: the
    # k3_dispatch wiring records the truthful fallback identity
    # BEFORE the dispatch outcome returns to the pipeline_v2 join,
    # so the resolver is always invoked after this writer's lock
    # has been released — the lock makes that ordering robust even
    # under re-entrant/replayed captures.
    with sidecar_exclusive_lock(d):
        try:
            _durable_create(p, body)
        except FileExistsError:
            try:
                prev = json.loads(p.read_bytes())
            except (OSError, ValueError):
                prev = None
            # ``recorded_at`` differs across legitimate retries —
            # conflict is decided on the SEMANTIC fields only.
            if prev is not None and {
                k: v for k, v in prev.items() if k != "recorded_at"
            } == {
                k: v for k, v in incoming.items() if k != "recorded_at"
            }:
                return p  # idempotent re-record (same semantics)
            _poison_sidecar_conflict(
                d,
                {"identity-fallback.json": body},
                ["identity-fallback.json"],
                dispatch_id=dispatch_id,
                attempt=attempt,
            )
            _fail_open(
                record_capture_failure,
                runs_dir=Path(runs_dir),
                run_id=run_id,
                bundle_id="unknown",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                reason_code=DISPATCH_CAPTURE_CONFLICT,
                detail=(
                    f"conflicting identity-fallback.json for dispatch "
                    f"{dispatch_id!r} attempt {attempt}"
                ),
            )
            logger.exception(
                "identity-fallback conflict for dispatch %s attempt %s "
                "(sidecar poisoned, #249 R2 P0)",
                dispatch_id,
                attempt,
            )
            return None
        _fsync_dir(d)
        return p


def _fallback_now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


# ----------------------------------------------------------------------
# 1b. raw producer response capture (#236 PR-C2 Gate-0 mount point)
# ----------------------------------------------------------------------

#: Full-capture ceiling for one raw producer response. At or below
#: this the exact spawn stdout bytes are persisted; above it the
#: capture degrades to a head EXCERPT (:data:`RAW_EXCERPT_BYTES`)
#: with the degradation recorded in the sidecar meta and the capture
#: failure journal (never silently truncated).
RAW_RESPONSE_MAX_BYTES = 256 * 1024
#: Excerpt size when the raw response exceeds the full-capture cap.
RAW_EXCERPT_BYTES = 64 * 1024
_RAW_RESPONSE_NAME = "raw-producer-response.bin"
_RAW_RESPONSE_META_NAME = "raw-producer-response.meta.json"


def _secret_in_raw(raw: bytes) -> bool:
    """Reuse the capture-layer secret patterns (SSOT) on raw bytes."""
    from trader.replay.capture import _SECRET_KEY_PATTERNS

    text = raw.decode("utf-8", "replace")
    return any(p.search(text) for p in _SECRET_KEY_PATTERNS)


def persist_raw_producer_response(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    dispatch_id: str,
    attempt: int,
    raw: bytes | None,
) -> Path | None:
    """Write-once capture of the exact spawn stdout bytes (#236 PR-C2).

    Persisted into the SAME ``dispatch_id + attempt`` sidecar scope
    as the envelope/prompt/identity triple, right after the spawn
    returns. Bounded and honest about degradation:

    - ``raw`` empty/None → nothing written (meta records ``empty``);
    - secret-pattern hit → the BYTES ARE REFUSED (never persisted;
      meta records ``refused_secret``) — same conservatism as
      retrieval-blob secret rejection;
    - over :data:`RAW_RESPONSE_MAX_BYTES` → head excerpt persisted,
      meta records ``excerpt`` + the FULL-payload sha256/bytes so an
      audit can prove what was dropped;
    - same bytes re-persisted → idempotent no-op; DIFFERENT bytes
      for the same (dispatch_id, attempt) → the sidecar scope is
      POISONED exactly like an envelope conflict (#249 R2 P0 fence
      semantics, zero relaxation).
    """
    if not dispatch_id:
        raise ValueError("persist_raw_producer_response requires dispatch_id")
    d = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt)
    if not d.is_dir():
        return None  # sidecar not published (pre-spawn capture failed)
    total = len(raw or b"")
    if total == 0:
        level, captured = "empty", b""
    elif _secret_in_raw(raw or b""):  # type: ignore[arg-type]
        level, captured = "refused_secret", b""
    elif total > RAW_RESPONSE_MAX_BYTES:
        level, captured = "excerpt", (raw or b"")[:RAW_EXCERPT_BYTES]  # type: ignore[index]
    else:
        level, captured = "full", raw or b""
    meta = {
        "capture_level": level,
        "bytes_total": total,
        "captured_bytes": len(captured),
        "sha256_total": sha256_bytes(raw or b""),
        "sha256_captured": sha256_bytes(captured),
        "dispatch_id": dispatch_id,
        "attempt": attempt,
        "recorded_at": _fallback_now_iso(),
    }
    # #249 R3/R4: same per-attempt exclusive lock + write-once fence
    # discipline as identity-fallback.json — the resolver can never
    # observe a half-written raw-response pair.
    with sidecar_exclusive_lock(d):
        meta_p = d / _RAW_RESPONSE_META_NAME
        raw_p = d / _RAW_RESPONSE_NAME
        if raw_p.is_file() or meta_p.is_file():
            prev_meta = None
            try:
                prev_meta = json.loads(meta_p.read_bytes())
            except (OSError, ValueError):
                prev_meta = None
            same = (
                prev_meta is not None
                and prev_meta.get("sha256_total") == meta["sha256_total"]
                and (
                    raw_p.read_bytes() == captured
                    if raw_p.is_file()
                    else len(captured) == 0
                )
            )
            if same:
                return raw_p if raw_p.is_file() else None  # idempotent
            files = {
                _RAW_RESPONSE_NAME: captured,
                _RAW_RESPONSE_META_NAME: _j(meta),
            }
            conflict_files = [
                name
                for name, data in files.items()
                if not (d / name).is_file()
                or (d / name).read_bytes() != data
            ]
            _poison_sidecar_conflict(
                d,
                files,
                conflict_files,
                dispatch_id=dispatch_id,
                attempt=attempt,
            )
            _fail_open(
                record_capture_failure,
                runs_dir=Path(runs_dir),
                run_id=run_id,
                bundle_id="unknown",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                reason_code=DISPATCH_CAPTURE_CONFLICT,
                detail=(
                    f"conflicting raw producer response for dispatch "
                    f"{dispatch_id!r} attempt {attempt}"
                ),
            )
            raise DispatchCaptureConflictError(
                f"raw producer response conflict for dispatch "
                f"{dispatch_id!r} attempt {attempt}; sidecar poisoned"
            )
        if captured:
            _durable_create(raw_p, captured)
        _durable_create(meta_p, _j(meta))
        _fsync_dir(d)
    if level in ("excerpt", "refused_secret"):
        _fail_open(
            record_capture_failure,
            runs_dir=Path(runs_dir),
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=f"{run_id}:{task_id}",
            market_id=task_id,
            reason_code=RAW_PRODUCER_RESPONSE_DEGRADED,
            detail=(
                f"raw producer response capture_level={level} "
                f"(bytes_total={total}) for dispatch {dispatch_id!r} "
                f"attempt {attempt}"
            ),
        )
    return raw_p if raw_p.is_file() else None


# ----------------------------------------------------------------------
# 1c. producer-session retrieval capture (#236 PR-C3 Gate-0 mount
#     point — the capture_retrieval producer side)
# ----------------------------------------------------------------------

#: Session tools whose results constitute producer retrieval content
#: (issue #236 §2.3). Everything else (exec/read/...) is NOT retrieval
#: evidence and is never captured through this mount point.
RETRIEVAL_TOOLS = frozenset(
    {"web_search", "web_fetch", "tavily_search", "tavily_extract"}
)
#: Per-blob ceiling for one frozen retrieval payload — mirroring the
#: raw-producer-response cap, an oversize blob is SKIPPED with a
#: journaled degradation (never silently truncated).
RETRIEVAL_MAX_BYTES = 512 * 1024


def extract_retrieval_events(session_file: Path) -> list[dict[str, Any]]:
    """Extract the retrieval tool results from a specialist session.

    The producer (polymarket-specialist OpenClaw agent) performs its
    web research inside the dispatch-scoped session; the session
    event stream records every ``toolCall`` (query/url arguments)
    and the matching ``toolResult`` (the payload that actually
    entered the producer context). This parser pairs them by
    ``toolCallId`` and returns one record per retrieval result:
    ``{tool, query, url, fetched_at, content}`` — the EXACT bytes
    the producer consumed, never a re-fetch.
    """
    calls: dict[str, tuple[str, dict[str, Any]]] = {}
    events: list[dict[str, Any]] = []
    for line in Path(session_file).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "message":
            continue
        message = event.get("message")
        if not isinstance(message, dict):
            continue
        ts = event.get("timestamp")
        if message.get("role") == "assistant":
            for part in message.get("content") or []:
                if (
                    isinstance(part, dict)
                    and part.get("type") == "toolCall"
                    and part.get("name") in RETRIEVAL_TOOLS
                ):
                    args = (
                        part.get("arguments")
                        if isinstance(part.get("arguments"), dict)
                        else {}
                    )
                    calls[str(part.get("id"))] = (str(part.get("name")), args)
        elif message.get("role") == "toolResult":
            name = message.get("toolName")
            if name not in RETRIEVAL_TOOLS:
                continue
            texts = [
                str(part.get("text"))
                for part in (message.get("content") or [])
                if isinstance(part, dict)
                and part.get("type") == "text"
                and part.get("text")
            ]
            if not texts:
                continue
            tool, args = calls.get(
                str(message.get("toolCallId")), (str(name), {})
            )
            events.append(
                {
                    "tool": tool,
                    "query": args.get("query"),
                    "url": args.get("url"),
                    "fetched_at": ts,
                    "content": "\n".join(texts).encode("utf-8"),
                }
            )
    return events


def persist_retrieval_capture(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    dispatch_id: str,
    attempt: int,
    session_key: str,
    sessions_root: str | Path | None = None,
) -> list[Path] | None:
    """Write-once freeze of the producer-session retrieval bytes.

    #236 PR-C3 Gate-0 mount point (capture_retrieval producer side):
    right after the specialist spawn returns, the dispatch-scoped
    session event stream is resolved (same session-key → sessionId
    index discipline as ``k3_route_proof``) and every retrieval tool
    result is persisted content-addressed under the SAME
    ``dispatch_id + attempt`` sidecar scope as the envelope/prompt
    triple (``retrieval/<sha256>.bin`` + ``<sha256>.json`` meta with
    query/url/tool/fetched_at).

    Fail-open like every capture hook (a failure journals
    ``retrieval_capture_failed`` and NEVER blocks the dispatch); the
    decision-side bundle assembler later binds the blobs via
    ``DecisionTimeCapture.capture_retrieval`` so readiness's
    ``has_retrieval_content`` reflects real producer-context bytes.

    Semantic boundary (declared in the PR body): retrieval bytes are
    PRODUCER RESEARCH INPUTS — they may legitimately quote price-ish
    web content the specialist fetched; the market-blind contract
    guards the PARENT research/decision composition against
    market-price exposure pre-decision and is untouched here.
    """
    from trader.k3_route_proof import resolve_session_file

    resolved = resolve_session_file(session_key, sessions_root)
    if resolved is None:
        _fail_open(
            record_capture_failure,
            runs_dir=Path(runs_dir),
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=f"{run_id}:{task_id}",
            market_id=task_id,
            reason_code=RETRIEVAL_CAPTURE_FAILED,
            detail=(
                f"session {session_key!r} unresolvable in the OpenClaw "
                "session index — retrieval bytes not captured"
            ),
        )
        return None
    session_file, _session_id, _matched = resolved
    try:
        events = extract_retrieval_events(session_file)
    except OSError as exc:
        _fail_open(
            record_capture_failure,
            runs_dir=Path(runs_dir),
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=f"{run_id}:{task_id}",
            market_id=task_id,
            reason_code=RETRIEVAL_CAPTURE_FAILED,
            detail=f"session event stream unreadable: {exc}",
        )
        return None
    sidecar = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt)
    if not sidecar.is_dir():
        # #236 PR-C3 review P3-2: missing pre-spawn sidecar is an
        # observable capture gap — journal it like an unresolvable
        # session instead of silently dropping the retrieval bytes.
        _fail_open(
            record_capture_failure,
            runs_dir=Path(runs_dir),
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=f"{run_id}:{task_id}",
            market_id=task_id,
            reason_code=RETRIEVAL_CAPTURE_FAILED,
            detail=(
                f"attempt sidecar {sidecar} does not exist — no pre-spawn "
                "scope to attach retrieval bytes to"
            ),
        )
        return None
    blobs: list[Path] = []
    for ev in events:
        content = ev["content"]
        if len(content) > RETRIEVAL_MAX_BYTES:
            _fail_open(
                record_capture_failure,
                runs_dir=Path(runs_dir),
                run_id=run_id,
                bundle_id="unknown",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                reason_code=RETRIEVAL_CAPTURE_DEGRADED,
                detail=(
                    f"retrieval blob skipped: {len(content)} bytes exceed "
                    f"the {RETRIEVAL_MAX_BYTES}-byte cap (tool="
                    f"{ev['tool']!r})"
                ),
            )
            continue
        if _secret_in_raw(content):
            _fail_open(
                record_capture_failure,
                runs_dir=Path(runs_dir),
                run_id=run_id,
                bundle_id="unknown",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                reason_code=RETRIEVAL_CAPTURE_DEGRADED,
                detail=(
                    "retrieval blob refused: secret-pattern hit "
                    f"(tool={ev['tool']!r})"
                ),
            )
            continue
        digest = sha256_bytes(content)
        meta = {
            "tool": ev["tool"],
            "query": ev["query"],
            "url": ev["url"],
            "fetched_at": ev["fetched_at"],
            "dispatch_id": dispatch_id,
            "attempt": attempt,
            "session_file_sha256": sha256_bytes(session_file.read_bytes()),
            "sha256": digest,
            "bytes": len(content),
        }
        d = sidecar / "retrieval" / digest
        # #236 PR-C3 review P1-1: EVERY digest owns an EXCLUSIVE
        # subdirectory — the #259 strategy-plan P1-2 lesson. Publishing
        # all blobs into one shared directory reuses the whole-dir
        # first-publish rename, so the SECOND distinct blob would
        # fail the (already non-empty) target rename, lose its
        # evidence and leave readiness masked by the first blob.
        try:
            _write_once_conflict_poisoned(
                d=d,
                files={f"{digest}.bin": content, f"{digest}.json": _j(meta)},
                scope_id=f"{dispatch_id}:retrieval:{digest}",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                runs_dir=Path(runs_dir),
                run_id=run_id,
            )
        except DispatchCaptureConflictError:
            continue  # already poisoned + journaled by the fence
        except Exception as exc:  # noqa: BLE001
            # #236 PR-C3 review P1-1: a publish failure of ONE blob
            # must be durable (journal), never a bare log line at the
            # k3 outer handler — and must not lose the other blobs.
            _fail_open(
                record_capture_failure,
                runs_dir=Path(runs_dir),
                run_id=run_id,
                bundle_id="unknown",
                lineage_key=f"{run_id}:{task_id}",
                market_id=task_id,
                reason_code=RETRIEVAL_CAPTURE_FAILED,
                detail=(
                    f"retrieval blob publish failed for {digest[:12]} "
                    f"(tool={ev['tool']!r}): {exc}"
                ),
            )
            continue
        blobs.append(d / f"{digest}.bin")
    return blobs


# ----------------------------------------------------------------------
# 2. decision-side bundle assembly (pipeline_v2)
# ----------------------------------------------------------------------


def _load_winning_receipt(
    runs_dir: Path,
    run_id: str,
    task_id: str,
    dispatch_id: str | None,
    attempt: int | None,
) -> dict[str, Any] | None:
    """Load the terminal delegation receipt for the WINNING occurrence.

    #236 PR-C2 Gate-0 mount point (delegation receipt 入包): the
    exact ledger record (task_id + dispatch_id + attempt,
    COMPLETED_VALID) that promoted the consumed research artifact.
    Read-only ledger parse; any miss/mismatch returns ``None``
    (NEVER a guess — the wiring layer journals the gap).
    """
    from trader.delegation import default_ledger_path, parse_ledger

    ledger = default_ledger_path(runs_dir, run_id)
    if not ledger.is_file():
        return None
    try:
        for record in reversed(list(parse_ledger(ledger))):
            if (
                record.task_id == task_id
                and record.dispatch_id == dispatch_id
                and (record.attempt or 1) == (attempt or 1)
                and record.status.value == "completed_valid"
            ):
                return record.model_dump(mode="json")
    except Exception:  # noqa: BLE001 — passive observer
        logger.exception("delegation receipt lookup failed (fail-open)")
    return None


def _parse_envelope_json(envelope_bytes: bytes) -> dict[str, Any] | None:
    """Parse the sidecar envelope message (header line + JSON body)."""
    try:
        text = envelope_bytes.decode("utf-8", "replace")
        _, _, body = text.partition("\n")
        payload = json.loads(body or text)
        return payload if isinstance(payload, dict) else None
    except ValueError:
        return None


def _football_snapshot_evidence_ro(
    fixture_id: str, decision_at: str
) -> tuple[str, str] | None:
    """READ-ONLY warehouse lookup of a persisted feature snapshot.

    Passive observer discipline: opens the football DB with sqlite
    ``mode=ro`` URI (no migrate, no write, no lock upgrade) after the
    standard live-DB guard. Any failure returns ``None`` (fail-open).
    """
    import sqlite3

    from trader.football.warehouse import (
        guard_live_football_db,
        resolve_football_db_path,
    )

    path = guard_live_football_db(resolve_football_db_path(None))
    if not path.is_file():
        return None
    try:
        from trader.football.timeutil import canonical_utc

        decision_at_key = canonical_utc(decision_at)
    except (ValueError, TypeError):
        decision_at_key = decision_at
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT payload_hash, payload_json FROM "
            "football_feature_snapshots WHERE fixture_id = ? "
            "AND decision_at = ?",
            (fixture_id, decision_at_key),
        ).fetchone()
    finally:
        conn.close()
    return None if row is None else (str(row[0]), str(row[1]))


def _resolve_feature_snapshot(
    *,
    runs_dir: Path,
    run_id: str,
    lineage_key: str,
    market_id: str,
    receipt: dict[str, Any] | None,
    envelope: dict[str, Any] | None,
) -> tuple[bytes, str] | None:
    """Resolve the decision-time feature snapshot from DURABLE evidence.

    #236 PR-C2 Gate-0 mount point (feature snapshot 接入
    run_v2_decision): the snapshot was built by the REAL provider at
    T-24 dispatch time (#126 Phase D); the decision-side bundle
    re-derives the exact payload + build status from the durable
    chain — receipt ``feature_snapshot_status`` + envelope
    ``input_refs`` entry + the append-only warehouse row — with the
    envelope's ``payload_hash`` VERIFIED against the warehouse row
    (a mismatch is journaled, never silently accepted).

    Returns ``(payload_bytes, build_status)`` or ``None`` (regime A /
    flag OFF / unresolvable — ``None`` never blocks the bundle).
    """
    if receipt is None or envelope is None:
        return None
    status = receipt.get("feature_snapshot_status")
    if not status:
        return None  # regime A / flag OFF — no snapshot by design
    if str(status).startswith("build_failed"):
        # honest fail-closed marker: no snapshot was built; the
        # manifest ref carries build_status=build_failed so Gate-0
        # accounting refuses to count it as consumption (§2.1)
        return (
            _j(
                {
                    "feature_snapshot_status": status,
                    "note": "no snapshot built (build_failed)",
                }
            ),
            "build_failed",
        )
    refs = envelope.get("input_refs")
    ref = None
    if isinstance(refs, list):
        for candidate in refs:
            if (
                isinstance(candidate, dict)
                and candidate.get("type") == "football_feature_snapshot_v1"
            ):
                ref = candidate
                break
    if ref is None:
        _fail_open(
            record_capture_failure,
            runs_dir=runs_dir,
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
            detail=(
                "receipt feature_snapshot_status=ok but the envelope "
                "carries no football_feature_snapshot_v1 input_ref"
            ),
        )
        return None
    try:
        evidence = _football_snapshot_evidence_ro(
            str(ref["fixture_id"]), str(ref["decision_at"])
        )
    except Exception:  # noqa: BLE001 — passive observer
        logger.exception("feature snapshot evidence lookup failed")
        evidence = None
    if evidence is None:
        _fail_open(
            record_capture_failure,
            runs_dir=runs_dir,
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
            detail=(
                f"warehouse row missing for fixture {ref.get('fixture_id')!r}"
                f" @ {ref.get('decision_at')!r}"
            ),
        )
        return None
    payload_hash, payload_json = evidence
    if payload_hash != ref.get("payload_hash"):
        _fail_open(
            record_capture_failure,
            runs_dir=runs_dir,
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
            detail=(
                f"warehouse payload_hash {payload_hash!r} disagrees with "
                f"envelope input_ref {ref.get('payload_hash')!r}"
            ),
        )
        return None
    # PR #259 final-review P1-3: bind the EXACT decision-time bytes —
    # the inline warehouse-row ``payload_json`` that the hash column
    # above already verifies against the envelope input_ref. The
    # previous implementation DISCARDED those bytes and re-derived a
    # FootballFeatureSnapshotV1 from the CURRENT warehouse; any
    # post-decision backfill (rows with observed_at ≤ cutoff appended
    # later) would silently drift the "bound" snapshot away from the
    # bytes the producer actually consumed — reconstruction must
    # never impersonate decision-time capture. The inline payload is
    # additionally self-verified (its own canonical hash must equal
    # the row's hash column — a tampered/corrupt row is journaled and
    # refused, never bound).
    try:
        from trader.football.features import feature_snapshot_hash

        payload_bytes = payload_json.encode("utf-8")
        if feature_snapshot_hash(json.loads(payload_json)) != payload_hash:
            raise ValueError(
                "row payload does not hash to its own payload_hash column"
            )
    except (ValueError, TypeError) as exc:
        _fail_open(
            record_capture_failure,
            runs_dir=runs_dir,
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
            detail=(
                f"warehouse feature snapshot row self-hash check failed "
                f"for fixture {ref.get('fixture_id')!r} @ "
                f"{ref.get('decision_at')!r}: {exc}"
            ),
        )
        return None
    return payload_bytes, "ok"


def _bind_sidecar_evidence(cap: DecisionTimeCapture, rd: Path) -> dict[str, Any] | None:
    """Bind the dispatch sidecar's envelope/prompt/identity into ``cap``.

    Returns the parsed envelope dict (for downstream input_refs /
    context-manifest consumers) or ``None``. Shared by the T24 and
    T2 bundle assemblers (#236 PR-C2 refactor, no behavior change).
    """
    if _conflict_marker_present(rd):
        cap.record_problem(
            DISPATCH_CAPTURE_CONFLICT,
            (
                f"dispatch capture sidecar {rd} is POISONED by a "
                f"write-once conflict ({CONFLICT_MARKER_NAME}); "
                "refusing to bind its envelope/prompt/identity "
                "bytes (#249 R2 P0)"
            ),
        )
        return None
    env = rd / "envelope.json"
    msg = rd / "prompt-message.bin"
    ident_p = rd / "identity.json"
    # #236 P1-1: a proven native fallback appends the TRUTHFUL
    # post-fallback identity (write-once sidecar record).
    fb_p = rd / "identity-fallback.json"
    fb: dict[str, Any] = {}
    if fb_p.is_file():
        try:
            fb = json.loads(fb_p.read_bytes())
        except (OSError, ValueError):
            logger.exception(
                "unreadable identity-fallback.json in %s (ignored)", rd
            )
            fb = {}
    if env.is_file() and msg.is_file():
        cap.capture_envelope(env.read_bytes())
        cap.capture_prompt_template(msg.read_bytes())
    if ident_p.is_file():
        ident = json.loads(ident_p.read_bytes())
        cap.capture_model_provenance(
            requested_model=ident.get("requested_model") or "unknown",
            effective_model=(
                fb.get("effective_model")
                or ident.get("effective_model")
                or "unknown"
            ),
            fallback_used=bool(
                fb.get("fallback_used", ident.get("fallback_used"))
            ),
            attempt=int(ident.get("attempt") or 1),
            dispatch_id=ident.get("dispatch_id"),
            fallback_reason=(
                fb.get("fallback_reason")
                if "fallback_reason" in fb
                else ident.get("fallback_reason")
            ),
            sampling=ident.get("sampling"),
        )
    envelope: dict[str, Any] | None = None
    if env.is_file():
        envelope = _parse_envelope_json(env.read_bytes())
    return envelope


def _dispatch_capture_dir(
    runs_dir: Path,
    run_id: str,
    candidate_key: str | None = None,
    *,
    dispatch_id: str | None = None,
    attempt: int | None = None,
) -> Path | None:
    """Resolve the dispatch-capture sidecar dir for one candidate.

    #249 R1 P0-1: selection is scoped by the WINNING physical
    occurrence — ``dispatch_id`` + ``attempt`` from the final
    delegation receipt lineage — never by "latest dir":

    - ``dispatch_id`` given → the EXACT
      ``capture/<run>/<task>/<dispatch_id>/attempt-<n>`` directory;
      a miss returns ``None`` (caller records a readiness problem;
      it must NEVER guess another occurrence's sidecar).
    - ``dispatch_id`` is None (legacy lineage) → read-side fail-open:
      the legacy flat ``capture/<run>/<task>`` dir is accepted with
      a warning; the WRITE side always uses the new structure.
    - ``candidate_key=None`` keeps the legacy unfiltered behavior
      (latest task dir) with a warning, for pre-wiring callers only.
    """
    base = runs_dir / CAPTURE_DIRNAME / run_id
    if not base.is_dir():
        return None
    if candidate_key is not None:
        task_id = f"{run_id}-t24-{candidate_key}"
        if dispatch_id:
            p = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt or 1)
            return p if p.is_dir() else None
        legacy = base / task_id  # legacy read-side fail-open only
        if (legacy / "envelope.json").is_file():
            logger.warning(
                "dispatch capture sidecar resolved via LEGACY flat "
                "layout for run %s task %s (no dispatch lineage "
                "available); cross-dispatch provenance is NOT "
                "guaranteed for this bundle",
                run_id,
                task_id,
            )
            return legacy
        return None
    tasks = sorted(p for p in base.iterdir() if p.is_dir())
    if not tasks:
        return None
    logger.warning(
        "dispatch capture dir resolved WITHOUT candidate filter for "
        "run %s — taking latest task dir %s (multi-candidate runs "
        "MUST pass candidate_key)",
        run_id,
        tasks[-1].name,
    )
    return tasks[-1]


def _j(*a: Any) -> bytes:
    return json.dumps(a[0] if len(a) == 1 else a, sort_keys=True).encode()


def begin_v2_decision_capture(
    *,
    store_root: str | Path | None = None,
    runs_dir: str | Path | None = None,
    research_run_id: str,
    market_id: str,
    lineage_key: str,
    decision_at: str,
    decision_cutoff: str,
    research_regime: str,
    repo_sha: str,
    workflow_id: str | None = None,
    candidate_key: str | None = None,
    dispatch_id: str | None = None,
    attempt: int | None = None,
    research_json: bytes,
    forecast_payload: bytes,
    counterfactual_rows: list[dict[str, Any]],
    market_snapshot: dict[str, Any],
    snapshot_id: int | str,
    config_bytes: bytes,
    strategy_bytes: bytes,
    sizing_bytes: bytes,
    risk_snapshot_bytes: bytes,
    calibration_version: str,
    research_schema_bytes: bytes,
    feature_snapshot_payload: bytes | None = None,
    feature_snapshot_status: str | None = None,
    hold_lock: bool = False,
) -> DecisionTimeCapture | None:
    """Assemble (but do NOT finalize) the decision capture (#236 PR-C3).

    Split out of :func:`capture_v2_decision_bundle` so the pipeline
    can begin the capture at decision-freeze time (where the
    forecast/counterfactual/sidecar roles are bound) and finalize
    LATER — at the decision-path exit — with the post-gate exact
    upgrade when the sizing/risk gates were actually consumed
    (P0-2 post-gate exact builder). Roles assembled here are the
    exact decision-time bytes; the strategy-identity roles stay
    ``assembled_partial`` unless :meth:`mark_postgate_exact`
    binds the gate-consumed state evidence.

    Fail-open: any unexpected assembly failure journals
    ``capture_hook_exception`` and returns ``None`` (the trading
    path is never blocked).

    #249 R1 P0-1: ``dispatch_id``/``attempt`` select the WINNING
    physical occurrence's sidecar (from the final delegation receipt
    lineage). #249 R1 P0-2: the strategy-identity roles are
    hand-assembled at decision-freeze time and the capture stays
    ``assembled_partial`` until the post-gate exact upgrade — such a
    bundle can never classify FULL_STRATEGY_REPLAY without the
    gate-state evidence (#236 PR-C3).
    """
    try:
        return _begin_v2_decision_capture_body(
            store_root=store_root,
            runs_dir=runs_dir,
            research_run_id=research_run_id,
            market_id=market_id,
            lineage_key=lineage_key,
            decision_at=decision_at,
            decision_cutoff=decision_cutoff,
            research_regime=research_regime,
            repo_sha=repo_sha,
            workflow_id=workflow_id,
            candidate_key=candidate_key,
            dispatch_id=dispatch_id,
            attempt=attempt,
            research_json=research_json,
            forecast_payload=forecast_payload,
            counterfactual_rows=counterfactual_rows,
            market_snapshot=market_snapshot,
            snapshot_id=snapshot_id,
            config_bytes=config_bytes,
            strategy_bytes=strategy_bytes,
            sizing_bytes=sizing_bytes,
            risk_snapshot_bytes=risk_snapshot_bytes,
            calibration_version=calibration_version,
            research_schema_bytes=research_schema_bytes,
            feature_snapshot_payload=feature_snapshot_payload,
            feature_snapshot_status=feature_snapshot_status,
            hold_lock=hold_lock,
        )
    except Exception:  # noqa: BLE001 — capture never blocks trades
        logger.exception("decision capture assembly failed (fail-open)")
        _fail_open(
            record_capture_failure,
            runs_dir=(
                Path(runs_dir) if runs_dir else _default_runs_dir()
            ),
            run_id=research_run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=CAPTURE_HOOK_EXCEPTION,
            detail="begin_v2_decision_capture raised unexpectedly",
        )
        return None


def _begin_v2_decision_capture_body(
    **kwargs: Any,
) -> DecisionTimeCapture:
    research_run_id = kwargs["research_run_id"]
    market_id = kwargs["market_id"]
    lineage_key = kwargs["lineage_key"]
    candidate_key = kwargs["candidate_key"]
    dispatch_id = kwargs["dispatch_id"]
    attempt = kwargs["attempt"]
    runs_dir = kwargs["runs_dir"]
    store_root = kwargs["store_root"]
    decision_at = kwargs["decision_at"]
    decision_cutoff = kwargs["decision_cutoff"]
    research_regime = kwargs["research_regime"]
    repo_sha = kwargs["repo_sha"]
    workflow_id = kwargs["workflow_id"]
    research_schema_bytes = kwargs["research_schema_bytes"]
    hold_lock = bool(kwargs.get("hold_lock"))
    config_bytes = kwargs["config_bytes"]
    strategy_bytes = kwargs["strategy_bytes"]
    sizing_bytes = kwargs["sizing_bytes"]
    risk_snapshot_bytes = kwargs["risk_snapshot_bytes"]
    calibration_version = kwargs["calibration_version"]
    research_json = kwargs["research_json"]
    forecast_payload = kwargs["forecast_payload"]
    counterfactual_rows = kwargs["counterfactual_rows"]
    market_snapshot = kwargs["market_snapshot"]
    snapshot_id = kwargs["snapshot_id"]
    feature_snapshot_payload = kwargs["feature_snapshot_payload"]
    feature_snapshot_status = kwargs["feature_snapshot_status"]
    root = Path(store_root) if store_root else _REPO_ROOT / "data"
    store = BundleStore(root)
    if runs_dir is None:
        runs_dir = _default_runs_dir()
    cap = DecisionTimeCapture(
        store=store,
        market_id=market_id,
        phase="T24",
        lineage_key=lineage_key,
        decision_at=decision_at,
        decision_cutoff=decision_cutoff,
        research_regime=research_regime,
        repo_sha=repo_sha,
        workflow_id=workflow_id,
        run_id=research_run_id,
        candidate_key=candidate_key,
        attempt=attempt or 1,
        capture_level="assembled_partial",
    )
    rd = _dispatch_capture_dir(
        Path(runs_dir),
        research_run_id,
        candidate_key,
        dispatch_id=dispatch_id,
        attempt=attempt,
    )
    # #249 R3 P0: the resolver holds the per-attempt sidecar
    # exclusive lock for the WHOLE "confirm-no-conflict → read →
    # re-check → finalize-publish" section. A conflict writer
    # (persist_dispatch_capture / record_dispatch_capture_fallback)
    # that starts mid-section BLOCKS on the same flock until this
    # section completes — the check-then-act window between the
    # marker check and bundle publication is closed by MUTUAL
    # EXCLUSION. The pre-finalize re-check below additionally
    # catches a lock-bypassing (rogue) writer that drops the marker
    # directly on disk: such a bundle is still never published.
    # #236 PR-C3: when ``hold_lock`` (the one-shot pre-gate entry),
    # the per-attempt exclusive lock is NOT released at the end of the
    # assembly section — it rides on the capture and is released by
    # ``finalize_v2_decision_capture`` after publication, keeping the
    # #249 R3 P0 check-then-act window closed across the begin/finalize
    # split. The deferred production path (hold_lock=False) releases
    # here and finalize RE-LOCKS + RE-CHECKS (a poison landing in the
    # gap is caught and honestly refuses publication).
    _lock_stack = ExitStack()
    if rd is not None:
        _lock_stack.enter_context(sidecar_exclusive_lock(rd))
    if hold_lock and rd is not None:
        cap._pipeline_sidecar_lock_stack = _lock_stack  # noqa: SLF001
    try:
            if rd is None:
                if candidate_key is not None:
                    # #236 review P0-1 / #249 R1 P0-1: NEVER guess a
                    # sidecar — record the mismatch as a first-class
                    # readiness problem (the bundle degrades to
                    # PARTIAL/no-envelope instead of binding the WRONG
                    # occurrence's envelope/prompt bytes).
                    cap.record_problem(
                        "dispatch_capture_dir_not_found",
                        (
                            f"no dispatch capture sidecar for candidate "
                            f"{candidate_key!r} under run {research_run_id!r} "
                            f"at dispatch {dispatch_id!r} attempt {attempt!r} "
                            f"(expected "
                            f"{research_run_id}-t24-{candidate_key}/"
                            f"{dispatch_id}/attempt-{attempt or 1})"
                        ),
                    )
            else:
                envelope = _bind_sidecar_evidence(cap, rd)
                # ---- #236 PR-C2 Gate-0 remaining mount points ------------
                # (a) raw producer response: the write-once sidecar pair
                # persisted right after the spawn; the bundle binds the
                # captured bytes (full or excerpt — degradation is already
                # journaled at persist time).
                raw_p = rd / _RAW_RESPONSE_NAME
                if raw_p.is_file():
                    cap.capture_raw_producer_response(raw_p.read_bytes())
                # (a2) producer-session retrieval bytes (#236 PR-C3,
                # capture_retrieval mount point): the content-addressed
                # blobs frozen from the specialist session event stream
                # at dispatch time (persist_retrieval_capture) are bound
                # as REAL retrieval content under ``inputs/context/``
                # and registered into ``retrieval_refs`` — readiness's
                # ``has_retrieval_content`` flips only on these bytes,
                # never on the references-only context manifest (d).
                ret_dir = rd / "retrieval"
                if ret_dir.is_dir():
                    # #236 PR-C3 review P1-1: blobs live in per-digest
                    # EXCLUSIVE subdirectories (retrieval/<sha>/<sha>.bin)
                    # — bind EVERY published blob, not just the first.
                    for meta_p in sorted(ret_dir.glob("*/*.json")):
                        try:
                            rmeta = json.loads(meta_p.read_bytes())
                        except (OSError, ValueError):
                            rmeta = {}
                        blob_p = meta_p.with_suffix(".bin")
                        if not blob_p.is_file():
                            continue
                        cap.capture_retrieval(
                            content=blob_p.read_bytes(),
                            query=rmeta.get("query"),
                            url=rmeta.get("url"),
                            tool=rmeta.get("tool"),
                            fetched_at=rmeta.get("fetched_at"),
                        )
                # (b) delegation receipt: the terminal ledger record of the
                # WINNING (dispatch_id, attempt) — validation/promote
                # outcome bound into the manifest as an outputs artifact.
                _task_id = (
                    f"{research_run_id}-t24-{candidate_key}"
                    if candidate_key is not None
                    else None
                )
                receipt = (
                    _load_winning_receipt(
                        Path(runs_dir),
                        research_run_id,
                        _task_id,
                        dispatch_id,
                        attempt,
                    )
                    if _task_id is not None
                    else None
                )
                if receipt is not None:
                    cap.capture_delegation_receipt(_j(receipt))
                elif _task_id is not None:
                    _fail_open(
                        record_capture_failure,
                        runs_dir=Path(runs_dir),
                        run_id=research_run_id,
                        bundle_id=cap.bundle_id,
                        lineage_key=lineage_key,
                        market_id=market_id,
                        reason_code=DELEGATION_RECEIPT_NOT_FOUND,
                        detail=(
                            "no COMPLETED_VALID delegation receipt for task "
                            f"{_task_id} at "
                            f"dispatch {dispatch_id!r} attempt {attempt!r}"
                        ),
                    )
                # (c) feature snapshot from the REAL decision-time provider
                # evidence chain (receipt status + envelope input_ref +
                # hash-verified warehouse row).
                if feature_snapshot_payload is None:
                    resolved = _resolve_feature_snapshot(
                        runs_dir=Path(runs_dir),
                        run_id=research_run_id,
                        lineage_key=lineage_key,
                        market_id=market_id,
                        receipt=receipt,
                        envelope=envelope,
                    )
                    if resolved is not None:
                        feature_snapshot_payload = resolved[0]
                        if feature_snapshot_status is None:
                            feature_snapshot_status = resolved[1]
                # (d) retrieval producer evidence (#259 final-review P1-4):
                # the envelope's context_manifest is a REFERENCES-ONLY
                # parent-side record (queries/ids/tools) — NOT retrieval
                # content. It is frozen as its own manifest-evidence
                # artifact (``inputs/context-manifest/…``) but deliberately
                # NOT registered via ``capture_retrieval``: readiness's
                # ``has_retrieval_content`` must reflect REAL retrieval
                # bytes that entered the producer context, and an empty
                # reference manifest must never flip
                # ``missing_retrieval_content`` to satisfied. Producer-
                # session retrieval bytes stay TODO(#236) PR-C3.
                if envelope is not None and "context_manifest" in envelope:
                    cap.capture_context_manifest(
                        _j(envelope["context_manifest"])
                    )
            cap.capture_research_schema(research_schema_bytes)
            cap.capture_decision_config(config_bytes)
            cap.capture_strategy_definition(strategy_bytes)
            cap.capture_sizing(sizing_bytes)
            cap.capture_account_risk_snapshot(risk_snapshot_bytes)
            cap.capture_calibration(
                version=calibration_version,
                payload=_j({"version": calibration_version}),
            )
            cap.capture_market_snapshot(
                snapshot_id=snapshot_id,
                payload=_j(market_snapshot),
            )
            if feature_snapshot_payload is not None:
                cap.capture_feature_snapshot(
                    payload=feature_snapshot_payload,
                    build_status=feature_snapshot_status or "ok",
                )
            cap.capture_validated_research(research_json)
            cap.capture_forecast(forecast_payload)
            cap.capture_counterfactuals(
                _j(
                    {
                        "market_id": market_id,
                        "snapshot_id": snapshot_id,
                        "decision_at": decision_at,
                        "lineage_key": lineage_key,
                        "rows": counterfactual_rows,
                    }
                )
            )
            # #249 R3 P0: final marker re-check STILL UNDER THE LOCK,
            # immediately before the assembly section ends — mutual
            # exclusion already keeps lock-respecting writers out; this
            # catches any writer that dropped the marker without the
            # lock. A poisoned sidecar NEVER reaches publication (the
            # problem recorded here is fatal at finalize time).
            if rd is not None and _conflict_marker_present(rd):
                cap.record_problem(
                    DISPATCH_CAPTURE_CONFLICT,
                    (
                        f"dispatch capture sidecar {rd} was POISONED "
                        f"(write-once conflict, {CONFLICT_MARKER_NAME}) "
                        "before finalize; refusing to publish (#249 R3 P0)"
                    ),
                )
    finally:
        if not (hold_lock and rd is not None):
            _lock_stack.close()
    # #236 PR-C3: finalize is DEFERRED to the decision-path exit
    # (see finalize_v2_decision_capture) so the post-gate exact
    # upgrade can bind the gate-consumed state first. The sidecar
    # dir rides along for the finalize-time re-lock + re-check.
    cap._pipeline_sidecar_dir = rd  # noqa: SLF001 — same package
    return cap


def finalize_v2_decision_capture(
    cap: DecisionTimeCapture | None,
    *,
    runs_dir: str | Path | None = None,
    research_run_id: str,
    lineage_key: str,
    market_id: str,
    gate_state: dict[str, Any] | None = None,
) -> bool:
    """Finalize a begun decision capture at the decision-path exit.

    #236 PR-C3 (P0-2 post-gate exact builder): when ``gate_state``
    carries the exact gate-consumed state (orders_today, risk caps,
    gate outcomes, commitment-recovery flag — the values serialized
    at the consumption point inside the same synchronous decision
    call), the capture is upgraded one-way to
    ``capture_level=exact`` and may classify FULL; without it (or on
    any upgrade failure) the bundle honestly stays
    ``assembled_partial`` (``gate_state_missing_for_exact`` is
    journaled, never a fake FULL).

    Never raises: every failure path journals a readiness reason and
    returns ``False`` (fail-open for the trading path).
    """
    if cap is None:
        return False
    if runs_dir is None:
        runs_dir = _default_runs_dir()
    rd = getattr(cap, "_pipeline_sidecar_dir", None)
    held_lock = getattr(cap, "_pipeline_sidecar_lock_stack", None)
    try:
        with ExitStack() as _stack:
            if held_lock is not None:
                # #236 PR-C3 one-shot path: the lock held since the
                # begin section is released HERE after publication —
                # the #249 R3 P0 check-then-act window stays closed
                # across the begin/finalize split (no re-entry: a
                # second flock on the same file would self-deadlock).
                _stack.callback(held_lock.close)
            elif rd is not None:
                # #249 R3 P0 discipline at finalize time too: the
                # poison-marker re-check and the publication run
                # under the SAME per-attempt exclusive lock.
                _stack.enter_context(sidecar_exclusive_lock(rd))
                if _conflict_marker_present(rd):
                    cap.record_problem(
                        DISPATCH_CAPTURE_CONFLICT,
                        (
                            f"dispatch capture sidecar {rd} was POISONED "
                            f"(write-once conflict, {CONFLICT_MARKER_NAME}) "
                            "before finalize; refusing to publish"
                        ),
                    )
            if gate_state is not None and not cap.mark_postgate_exact(
                gate_state
            ):
                _fail_open(
                    record_capture_failure,
                    runs_dir=Path(runs_dir),
                    run_id=research_run_id,
                    bundle_id=cap.bundle_id,
                    lineage_key=lineage_key,
                    market_id=market_id,
                    reason_code=GATE_STATE_MISSING_FOR_EXACT,
                    detail=(
                        "post-gate exact upgrade refused (invalid/missing "
                        "gate-state evidence); bundle stays "
                        "assembled_partial (#236 PR-C3)"
                    ),
                )
            result = cap.safe_finalize()
            if not result.ok:
                logger.info(
                    "replay bundle %s not finalized (readiness PARTIAL):"
                    " %s",
                    cap.bundle_id,
                    "; ".join(p.detail for p in result.problems)[:500],
                )
                # #249 R1 P1-5: durable, lineage-keyed capture-failure
                # journal — "a decision happened but capture failed"
                # is auditable from disk, not just from logs.
                for p in result.problems:
                    _fail_open(
                        record_capture_failure,
                        runs_dir=Path(runs_dir),
                        run_id=research_run_id,
                        bundle_id=cap.bundle_id,
                        lineage_key=lineage_key,
                        market_id=market_id,
                        reason_code=p.reason_code,
                        detail=p.detail,
                    )
        return result.ok
    except Exception:  # noqa: BLE001 — capture never blocks trades
        logger.exception("decision capture finalize failed (fail-open)")
        _fail_open(
            record_capture_failure,
            runs_dir=Path(runs_dir),
            run_id=research_run_id,
            bundle_id=getattr(cap, "bundle_id", "unknown"),
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=CAPTURE_HOOK_EXCEPTION,
            detail="finalize_v2_decision_capture raised unexpectedly",
        )
        return False


def capture_v2_decision_bundle(
    *,
    store_root: str | Path | None = None,
    runs_dir: str | Path | None = None,
    research_run_id: str,
    market_id: str,
    lineage_key: str,
    decision_at: str,
    decision_cutoff: str,
    research_regime: str,
    repo_sha: str,
    workflow_id: str | None = None,
    candidate_key: str | None = None,
    dispatch_id: str | None = None,
    attempt: int | None = None,
    capture_level: str = "assembled_partial",
    research_json: bytes,
    forecast_payload: bytes,
    counterfactual_rows: list[dict[str, Any]],
    market_snapshot: dict[str, Any],
    snapshot_id: int | str,
    config_bytes: bytes,
    strategy_bytes: bytes,
    sizing_bytes: bytes,
    risk_snapshot_bytes: bytes,
    calibration_version: str,
    research_schema_bytes: bytes,
    feature_snapshot_payload: bytes | None = None,
    feature_snapshot_status: str | None = None,
) -> bool:
    """Assemble + publish the decision bundle in one shot (never
    raises; failures journal and return ``False``).

    Kept as the pre-gate one-shot entry for callers that finalize at
    decision-freeze time (no_edge/size_zero paths, tests, canary).
    With ONE explicit exception: passing a ``capture_level`` other
    than "assembled_partial" is refused with ``ValueError`` (#249
    R2 P1-1) — this hook is a HAND-ASSEMBLED pre-gate builder and
    can never emit ``exact``; the exact upgrade belongs to the
    post-gate path (``begin_v2_decision_capture`` +
    ``finalize_v2_decision_capture(gate_state=…)``, #236 PR-C3).
    """
    if capture_level != "assembled_partial":
        raise ValueError(
            "capture_v2_decision_bundle is a hand-assembled pre-gate "
            "hook and can never emit capture_level="
            f"{capture_level!r}; only 'assembled_partial' is accepted "
            "(exact is reserved for the post-gate builder — "
            "finalize_v2_decision_capture, #236 PR-C3); refused "
            "(#249 R2 P1-1)"
        )
    cap = begin_v2_decision_capture(
        hold_lock=True,  # #249 R3 P0: keep the lock through finalize
        store_root=store_root,
        runs_dir=runs_dir,
        research_run_id=research_run_id,
        market_id=market_id,
        lineage_key=lineage_key,
        decision_at=decision_at,
        decision_cutoff=decision_cutoff,
        research_regime=research_regime,
        repo_sha=repo_sha,
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        dispatch_id=dispatch_id,
        attempt=attempt,
        research_json=research_json,
        forecast_payload=forecast_payload,
        counterfactual_rows=counterfactual_rows,
        market_snapshot=market_snapshot,
        snapshot_id=snapshot_id,
        config_bytes=config_bytes,
        strategy_bytes=strategy_bytes,
        sizing_bytes=sizing_bytes,
        risk_snapshot_bytes=risk_snapshot_bytes,
        calibration_version=calibration_version,
        research_schema_bytes=research_schema_bytes,
        feature_snapshot_payload=feature_snapshot_payload,
        feature_snapshot_status=feature_snapshot_status,
    )
    return finalize_v2_decision_capture(
        cap,
        runs_dir=runs_dir,
        research_run_id=research_run_id,
        lineage_key=lineage_key,
        market_id=market_id,
    )


# ----------------------------------------------------------------------
# 2b. durable capture-failure journal (#249 R1 P1-5)
# ----------------------------------------------------------------------


def _failures_path(runs_dir: str | Path, run_id: str) -> Path:
    return (
        Path(runs_dir) / CAPTURE_DIRNAME / run_id / "failures.jsonl"
    )


@contextmanager
def _journal_append_lock(path: Path) -> Iterator[None]:
    """#249 R3 P1-3: exclusive flock around one WHOLE journal append.

    ``O_APPEND`` only pins the file offset per ``write(2)`` syscall;
    :func:`_write_all` issues MULTIPLE syscalls once a write is
    short — two appenders could interleave inside one line. The lock
    file (``failures.jsonl.lock``) is a runtime artifact, never
    journal content.
    """
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # releases the flock


@contextmanager
def _journal_read_lock(lock_path: Path) -> Iterator[None]:
    """#249 R4 P1-3 / R5 P1: shared (LOCK_SH) flock on the SAME lock
    file as :func:`_journal_append_lock`, held for the journal
    reader's WHOLE existence check + read + validate section.

    #249 R5 P1: the reader NEVER creates the lock file (no
    ``O_CREAT``) — a pure read must not mutate the data tree.
    Callers linearize first: no lock + no journal == the read
    happened before the first write (return ``[]``, zero writes);
    journal present but lock missing is fail-closed (the writer
    always creates the lock before the journal, so that state is
    anomalous).

    A reader that hits the journal mid-short-write would otherwise
    observe a temporarily truncated last line and PERMANENTLY judge
    it corruption (false CaptureJournalError on a legal append in
    flight), or lose a create race and return an empty list. With
    the shared lock, the reader blocks until the writer's
    whole-append exclusive section completes and then always sees
    the full line; multiple readers still run concurrently.
    """
    # #249 R6 P1: O_RDONLY (+ O_NOFOLLOW) — the reader must work
    # under read-only mounts / read-only backup restore / read-only
    # audit accounts; O_RDWR would fail to OPEN even though we
    # never write. flock(2) works on a read-only fd.
    fd = os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)  # releases the flock


# strict journal-record schema (#249 R3 P1-3): required fields and
# their types — a syntactically-valid JSON line that violates this
# is a CORRUPT journal, not data to accept.
_JOURNAL_RECORD_FIELDS: tuple[tuple[str, type], ...] = (
    ("bundle_id", str),
    ("lineage_key", str),
    ("market_id", str),
    ("reason_code", str),
    ("detail", str),
    ("timestamp", str),
)


def record_capture_failure(
    *,
    runs_dir: str | Path,
    run_id: str,
    bundle_id: str,
    lineage_key: str,
    market_id: str,
    reason_code: str,
    detail: str = "",
) -> Path:
    """Append one durable capture-failure record (append-only JSONL).

    Written whenever a decision occurred but the bundle was NOT
    published (missing sidecar, failed invariants, ...). The journal
    lives under ``runs/capture/<run_id>/failures.jsonl`` and lets a
    Gate-0 audit enumerate "decision happened, capture failed" per
    lineage — a fact that previously existed only in logs.

    #249 R2 P1-3:

    - **SSOT taxonomy**: ``reason_code`` is validated against
      ``readiness.ALL_REASON_CODES`` (classification codes + the
      journal-only codes) — an unregistered code is REFUSED
      (fail-closed), never silently persisted.
    - **crash-durable write**: ``O_APPEND`` write-all of the full
      line + ``fsync`` of the file and of the parent directory.
      #249 R3 P1-3: the WHOLE append (write-all + fsync, which may
      span several ``write(2)`` syscalls after a short write) holds
      an exclusive ``flock`` on ``failures.jsonl.lock`` — two
      appenders can never interleave inside one line even under
      forced short writes.
      Honest boundary: this makes an appended record survive a
      process/host crash *given the storage honors fsync* — journal
      I/O failures still propagate to the caller (who keeps the
      trading path fail-open); we do NOT claim a journal write can
      never be lost (e.g. disk-level loss), only that we never
      report success without fsync-completing the write.
    """
    if reason_code not in ALL_REASON_CODES:
        raise ValueError(
            f"unknown capture-failure reason code {reason_code!r} — "
            "codes are SSOT-registered in trader.replay.readiness "
            "(REASON_CODES | JOURNAL_REASON_CODES); refusing to "
            "journal unregistered taxonomy (#249 R2 P1-3)"
        )
    path = _failures_path(runs_dir, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "bundle_id": bundle_id,
        "lineage_key": lineage_key,
        "market_id": market_id,
        "reason_code": reason_code,
        "detail": detail,
        "timestamp": _fallback_now_iso(),
    }
    line = json.dumps(rec, sort_keys=True).encode() + b"\n"
    # #249 R3 P1-3: whole-append exclusive lock — a short-written
    # line (multiple write(2) syscalls) can never interleave with a
    # concurrent appender's line.
    with _journal_append_lock(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            _write_all(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)
    _fsync_dir(path.parent)
    return path


def read_capture_failures(
    runs_dir: str | Path, run_id: str, *, lineage_key: str | None = None
) -> list[dict[str, Any]]:
    """Read durable capture failures (optionally by lineage).

    #249 R2 P1-3: fail-closed — a malformed/truncated JSON line is a
    CORRUPT JOURNAL, not data to skip silently: it raises
    :class:`CaptureJournalError` so an audit stops and counts the
    damage instead of under-reporting failures.
    #249 R3 P1-3: STRICT schema validation — a line that parses as
    JSON but is not a well-formed journal record (missing/typed-wrong
    required fields, ``reason_code`` outside the SSOT
    ``ALL_REASON_CODES``) is likewise CORRUPT: ``{}``, unknown codes
    and wrong types are rejected, never accepted as records.
    """
    path = _failures_path(runs_dir, run_id)
    lock_path = path.with_name(path.name + ".lock")
    # #249 R5 P1: read path is PURE — never creates state.
    #   * lock absent + journal absent  -> the read linearizes
    #     BEFORE the first write: ``[]``, zero filesystem writes
    #     (works for historical runs whose capture dir never
    #     existed — parent missing no longer raises).
    #   * journal present + lock absent -> fail-closed: the writer
    #     creates the lock before the journal, so this is anomalous
    #     state we refuse to interpret silently.
    if not lock_path.is_file():
        if path.is_file():
            raise CaptureJournalError(
                "journal exists but its writer lock file is missing "
                f"({lock_path}) — anomalous state, refusing to read "
                "(#249 R5 P1)"
            )
        return []
    # #249 R4 P1-3: the existence check AND the full read happen
    # under the journal's SHARED lock — a concurrent writer's
    # short-write-in-progress can no longer be observed as a
    # truncated ("corrupt") last line, and the create race can no
    # longer yield a silently empty journal. Validation runs on the
    # immutable snapshot read under the lock.
    with _journal_read_lock(lock_path):
        if not path.is_file():
            return []
        text = path.read_text(encoding="utf-8")
    out: list[dict[str, Any]] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError as exc:
            raise CaptureJournalError(
                f"corrupt capture-failure journal {path}: "
                f"line {lineno} is not valid JSON ({exc}); "
                "fail-closed (#249 R2 P1-3)"
            ) from exc
        if not isinstance(rec, dict):
            raise CaptureJournalError(
                f"corrupt capture-failure journal {path}: line {lineno} "
                "is not a JSON object; fail-closed (#249 R3 P1-3)"
            )
        for field, expected_type in _JOURNAL_RECORD_FIELDS:
            if field not in rec:
                raise CaptureJournalError(
                    f"corrupt capture-failure journal {path}: line "
                    f"{lineno} is missing required field {field!r}; "
                    "fail-closed (#249 R3 P1-3)"
                )
            if not isinstance(rec[field], expected_type):
                raise CaptureJournalError(
                    f"corrupt capture-failure journal {path}: line "
                    f"{lineno} field {field!r} has type "
                    f"{type(rec[field]).__name__}, expected "
                    f"{expected_type.__name__}; "
                    "fail-closed (#249 R3 P1-3)"
                )
        if rec["reason_code"] not in ALL_REASON_CODES:
            raise CaptureJournalError(
                f"corrupt capture-failure journal {path}: line {lineno} "
                f"carries unregistered reason_code "
                f"{rec['reason_code']!r} (SSOT: readiness."
                "ALL_REASON_CODES); fail-closed (#249 R3 P1-3)"
            )
        if lineage_key is None or rec.get("lineage_key") == lineage_key:
            out.append(rec)
    return out


# ----------------------------------------------------------------------
# 3. settlement label (settle_v2_market)
# ----------------------------------------------------------------------


def capture_settlement_label(
    *,
    store_root: str | Path | None = None,
    bundle_id: str,
    label: dict[str, Any],
    idempotent: bool = False,
) -> Path | None:
    """Append the post-game label to the bundle's isolated chain.

    #249 R1 P1-4: callers settle FIRST, then label with
    ``idempotent=True`` — a retried settlement of the exact same
    settled-id set appends no duplicate label.
    """
    root = Path(store_root) if store_root else _REPO_ROOT / "data"
    return _fail_open(
        append_settlement_label, root, bundle_id, label, idempotent=idempotent
    )


# ----------------------------------------------------------------------
# 4. strategy-plan + T2-dispatch sidecars (#236 PR-C2 Gate-0)
# ----------------------------------------------------------------------


def _guard_live_runs_capture(root: Path) -> bool:
    """Skip default-runs-tree sidecar writes under pytest (#119 pattern).

    Production (non-test) is a no-op pass. Under ``PYTEST_CURRENT_TEST``
    a hook that would write into THIS checkout's live ``runs/`` tree
    (default-runs callers like the T-2 dispatcher claim wiring) is
    skipped instead — tests either pass an explicit tmp ``runs_dir``
    or stay hermetic; the live data tree is never polluted.
    """
    from trader.dbpaths import is_test_mode, repo_root

    if not is_test_mode():
        return True
    return root.resolve() != (repo_root() / "runs").resolve()


def _semantically_same(existing: bytes, incoming: bytes) -> bool:
    """Byte-identical, or JSON-identical ignoring volatile
    ``recorded_at`` stamps (legitimate retries re-stamp; the SEMANTIC
    fields decide conflict — same rule as identity-fallback.json)."""
    if existing == incoming:
        return True
    try:
        a = json.loads(existing)
        b = json.loads(incoming)
    except ValueError:
        return False
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    a.pop("recorded_at", None)
    b.pop("recorded_at", None)
    return a == b


def _write_once_conflict_poisoned(
    *,
    d: Path,
    files: dict[str, bytes],
    scope_id: str,
    lineage_key: str,
    market_id: str,
    runs_dir: Path,
    run_id: str,
) -> None:
    """Write-once publish of ``files`` into ``d`` (PR-C1 fence reused).

    Same bytes → idempotent no-op; DIFFERENT bytes → durable conflict
    marker + journal + :class:`DispatchCaptureConflictError` (the
    scope is poisoned; zero relaxation of the #249 R2 P0 fence).
    """
    d.mkdir(parents=True, exist_ok=True)
    conflict_files = [
        name
        for name, data in files.items()
        if (d / name).is_file()
        and not _semantically_same((d / name).read_bytes(), data)
    ]
    if not conflict_files and all(
        (d / name).is_file() for name in files
    ):
        return  # idempotent re-publish of identical bytes
    if conflict_files:
        with sidecar_exclusive_lock(d):
            _poison_sidecar_conflict(
                d, files, conflict_files, dispatch_id=scope_id, attempt=1
            )
        _fail_open(
            record_capture_failure,
            runs_dir=runs_dir,
            run_id=run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=DISPATCH_CAPTURE_CONFLICT,
            detail=f"conflicting capture bytes in {d}: {conflict_files}",
        )
        raise DispatchCaptureConflictError(
            f"capture sidecar {d} already holds DIFFERENT bytes for "
            f"{conflict_files}; scope poisoned (write-once fence)"
        )
    staging = d.parent / f".staging-{uuid.uuid4().hex}"
    staging.mkdir()
    try:
        for name, data in files.items():
            _durable_create(staging / name, data)
        _fsync_dir(staging)
        try:
            os.rename(staging, d)
        except OSError:
            if not d.is_dir():
                raise
            shutil.rmtree(staging, ignore_errors=True)
            # raced a concurrent identical publish: verify then no-op
            raced = [
                name
                for name, data in files.items()
                if not (d / name).is_file()
                or not _semantically_same((d / name).read_bytes(), data)
            ]
            if raced:
                raise
            return
        _fsync_dir(d.parent)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def persist_strategy_plan_capture(
    *,
    runs_dir: str | Path | None = None,
    plan_path: str | Path,
    phase: str,
) -> Path | None:
    """Write-once sidecar of the EXACT strategy-plan bytes (#236 PR-C2).

    #236 PR-C2 Gate-0 mount point (strategy plan): the T-24 / T-2
    finalize writes ``strategy-plan.json`` / ``t2-strategy-plan.json``
    — this hook durably freezes the exact bytes at the REAL
    production write point. The sidecar is keyed by the plan file's
    OWN location under ``runs/`` (scoped T-2 attempt plans live in
    per-fingerprint attempt dirs and are each frozen separately —
    same plan file ⇒ same sidecar, different bytes ⇒ conflict
    poison, never overwrite).

    Layout: ``<runs>/capture/strategy-plans/<phase>-<slug>/strategy-plan.json``
    (one EXCLUSIVE per-plan sidecar directory — see the P1-2 note
    at the publish site). The plan is a RUN-scoped artifact (many markets per plan);
    per-market bundle binding of the plan slice stays with the
    T2-phase bundle assembly (deferred to PR-C3 with v1 forecast
    outputs — see the PR body scope statement).
    """
    if phase not in ("T24", "T2"):
        raise ValueError(f"phase must be T24 or T2: {phase!r}")
    root = Path(runs_dir) if runs_dir else _default_runs_dir()
    if not _guard_live_runs_capture(root):
        return None
    plan = Path(plan_path).resolve()
    try:
        rel = plan.relative_to(root.resolve())
    except ValueError:
        # plan outside the runs tree (component tests): fall back to a
        # flat sanitized key so the hook stays usable hermetically
        rel = Path(plan.parent.name) / plan.name
    slug = "-".join(rel.with_suffix("").parts) or "plan"
    slug = _BUNDLE_ID_SANITIZE.sub("-", slug)[:120]
    # PR #259 final-review P1-2: each plan sidecar owns an EXCLUSIVE
    # per-plan directory (``capture/strategy-plans/<key>/``) — the
    # previous shared-directory layout made the staging→target
    # whole-DIRECTORY rename structurally impossible for any second,
    # different plan (rename onto a NON-EMPTY existing dir fails)
    # which silently killed every later plan capture after the first
    # (fail-open at the caller). Per-plan dirs restore the atomic
    # whole-directory publish with the SAME write-once + conflict
    # poison fence (per-plan scope, no relaxation).
    d = root / CAPTURE_DIRNAME / "strategy-plans" / f"{phase.lower()}-{slug}"
    target = d / "strategy-plan.json"
    _write_once_conflict_poisoned(
        d=d,
        files={target.name: plan.read_bytes()},
        scope_id=f"strategy-plan:{rel}",
        lineage_key=f"strategy-plan:{rel}",
        market_id=f"strategy-plan:{rel}",
        runs_dir=root,
        run_id=rel.parts[0] if rel.parts else "unknown",
    )
    return target


def persist_t2_dispatch_capture(
    *,
    runs_dir: str | Path | None = None,
    run_id: str,
    workflow_id: str,
    market_id: str,
    attempt: int,
    prompt: str,
    command: str,
    scheduled_for: str,
    lease_expires_at: str,
) -> Path | None:
    """Write-once sidecar of the T-2 dispatcher claim prompt (#236 PR-C2).

    #236 PR-C2 Gate-0 mount point (T2 dispatch capture): the T-2
    dispatcher tick hands the automation worker the EXACT directive
    prompt + command for one claimed candidate — the T2-phase
    producer payload (the T-2 escalation research runs inside the
    agent session; the k3-dispatch escalation branch reuses the T24
    dispatch sidecar, same ``dispatch_id + attempt`` scope).

    Scope: ``<runs>/capture/<run_id>/t2-dispatch/<market_id>/
    attempt-<claim_count>/`` — occurrence-scoped (``run_id`` is the
    per-occurrence automation run id) with the claim count as the
    attempt analogue. Same write-once fence as PR-C1.
    """
    root = Path(runs_dir) if runs_dir else _default_runs_dir()
    if not _guard_live_runs_capture(root):
        return None
    d = (
        root
        / CAPTURE_DIRNAME
        / run_id
        / "t2-dispatch"
        / market_id
        / f"attempt-{max(1, int(attempt))}"
    )
    files = {
        "prompt-message.bin": prompt.encode(),
        "identity.json": _j(
            {
                "kind": "t2_dispatch_claim",
                "run_id": run_id,
                "workflow_id": workflow_id,
                "market_id": market_id,
                "attempt": max(1, int(attempt)),
                "scheduled_for": scheduled_for,
                "lease_expires_at": lease_expires_at,
                "command": command,
                "recorded_at": _fallback_now_iso(),
            }
        ),
    }
    _write_once_conflict_poisoned(
        d=d,
        files=files,
        scope_id=f"{run_id}:{market_id}",
        lineage_key=f"{run_id}:{market_id}",
        market_id=market_id,
        runs_dir=root,
        run_id=run_id,
    )
    return d


# ----------------------------------------------------------------------
# 5. T-2 phase decision-side bundle assembler (#281 PR-B, G1)
# ----------------------------------------------------------------------


def resolve_t2_producer_request(
    runs_dir: str | Path | None = None,
    *,
    market_id: str,
    run_id: str | None = None,
) -> tuple[bytes, bytes] | None:
    """Resolve the LATEST T-2 dispatcher claim sidecar for a market.

    #281 PR-B (G1): the T-2 escalation's producer request evidence is
    the write-once ``t2-dispatch`` claim sidecar
    (``persist_t2_dispatch_capture``). This read-only resolver picks
    the latest claim sidecar holding ``prompt-message.bin`` and
    returns ``(prompt_bytes, identity_bytes)``; ``None`` when no
    claim sidecar exists. Never raises (evidence resolution is
    fail-open).

    Selection (#284 review P2-2): attempt ordinals compare
    NUMERICALLY (``attempt-10`` beats ``attempt-2`` — never a
    lexicographic ``attempt-N`` string sort), candidates narrow to
    ``run_id`` when given, and the cross-run winner is the claim
    with the latest ``recorded_at`` identity stamp (falling back to
    the run name) — the most recent authorization actually granted
    for this market, never another run's claim picked by name sort.
    """
    try:
        root = Path(runs_dir) if runs_dir else _default_runs_dir()
        base = root / CAPTURE_DIRNAME
        if not base.is_dir():
            return None
        best: tuple[tuple[str, str, int], Path] | None = None
        for run_cand in base.iterdir():
            if not run_cand.is_dir():
                continue
            if run_id is not None and run_cand.name != run_id:
                continue  # narrowed to one occurrence run (#284 P2-2)
            mdir = run_cand / "t2-dispatch" / market_id
            if not mdir.is_dir():
                continue
            for att in mdir.iterdir():
                m = _T2_ATTEMPT_DIR_RE.match(att.name)
                if m is None or not att.is_dir():
                    continue
                if not (att / "prompt-message.bin").is_file():
                    continue
                recorded = ""
                try:
                    recorded = str(
                        json.loads(
                            (att / "identity.json").read_bytes()
                        ).get("recorded_at", "")
                    )
                except (OSError, ValueError):
                    recorded = ""
                key = (recorded, run_cand.name, int(m.group(1)))
                if best is None or key > best[0]:
                    best = (key, att)
        if best is None:
            return None
        att = best[1]
        prompt = (att / "prompt-message.bin").read_bytes()
        ident_p = att / "identity.json"
        ident = ident_p.read_bytes() if ident_p.is_file() else b"{}"
        return prompt, ident
    except Exception:  # noqa: BLE001 — evidence resolution is fail-open
        logger.exception(
            "t2 producer-request resolution failed for %s (fail-open)",
            market_id,
        )
        return None


def next_t2_bundle_attempt(
    store_root: str | Path | None = None,
    *,
    market_id: str,
    lineage_key: str,
    decision_at: str | None = None,
) -> int:
    """First reusable-or-free T-2 bundle attempt ordinal (#284 P2-3).

    The T-2 lineage (``{run}:{market}:t2``) may legitimately fire
    more than once (a second T-2 recheck of the same run+market must
    leave its own evidence — one write-once bundle per occurrence,
    never a ``BundleConflictError`` that journals away the new
    evidence). Returns the first attempt ``N >= 1`` whose bundle dir
    is absent, or — when ``decision_at`` matches an existing
    occurrence's manifest — that attempt (an idempotent retry of the
    SAME occurrence republishes identical bytes). Fail-open: any
    error degrades to ``1`` (the caller's write-once fence still
    arbitrates races).
    """
    try:
        store = BundleStore(
            Path(store_root) if store_root else _REPO_ROOT / "data"
        )
        for attempt in range(1, 1000):
            d = store.bundle_dir(
                derive_bundle_id(
                    phase="T2",
                    market_id=market_id,
                    lineage_key=lineage_key,
                    attempt=attempt,
                )
            )
            if not d.is_dir():
                return attempt
            if decision_at is not None:
                try:
                    manifest = json.loads(
                        (d / "manifest.json").read_bytes()
                    )
                    if manifest.get("decision_at") == decision_at:
                        return attempt  # same occurrence: idempotent
                except (OSError, ValueError):
                    pass  # unreadable manifest: keep scanning
        return 1000
    except Exception:  # noqa: BLE001 — attempt selection is fail-open
        logger.exception("next_t2_bundle_attempt failed (fail-open)")
        return 1


def capture_v2_t2_decision_bundle(
    *,
    store_root: str | Path | None = None,
    runs_dir: str | Path | None = None,
    research_run_id: str,
    market_id: str,
    lineage_key: str,
    decision_at: str,
    decision_cutoff: str,
    research_regime: str,
    repo_sha: str,
    workflow_id: str | None = None,
    candidate_key: str | None = None,
    attempt: int | None = None,
    research_json: bytes,
    forecast_payload: bytes,
    counterfactual_rows: list[dict[str, Any]],
    market_snapshot: dict[str, Any],
    snapshot_id: int | str,
    config_bytes: bytes,
    strategy_bytes: bytes,
    sizing_bytes: bytes,
    risk_snapshot_bytes: bytes,
    calibration_version: str,
    research_schema_bytes: bytes,
    t2_revision_evidence: bytes | None = None,
    t2_strategy_plan_bytes: bytes | None = None,
    t2_producer_request_bytes: bytes | None = None,
    t2_producer_request_identity: bytes | None = None,
    feature_snapshot_payload: bytes | None = None,
    feature_snapshot_status: str | None = None,
) -> bool:
    """Assemble + publish the T-2 phase decision-side bundle (#281
    PR-B, G1) — one shot, never raises (failures journal and return
    ``False``).

    Completely independent of ``run_v2_decision`` /
    ``begin_v2_decision_capture`` (whose phase stays hardcoded
    "T24"): a NEW function, no existing signature touched, zero
    ``pipeline_v2`` changes (bump-guard boundary of #236).

    Producer evidence chain (fail-open, honest degrades):

    - envelope/prompt/model-provenance: resolved from the T-24
      dispatch-capture sidecar of the same candidate (the T-2
      escalation branch reuses the T24 dispatch lineage — module
      docstring section 2). A poisoned sidecar is refused
      (#249 R2 P0 conflict fence); a missing sidecar journals
      ``dispatch_capture_dir_not_found``.
    - the T-2 producer REQUEST: the write-once ``t2-dispatch`` claim
      sidecar bytes (``prompt-message.bin`` + ``identity.json``),
      bound as ``inputs/t2-producer-request.bin`` — pass
      ``t2_producer_request_bytes`` explicitly or let the resolver
      find the latest sidecar.
    - the probability-revision evidence chain:
      ``t2_revision_evidence`` (caller-supplied JSON bytes, e.g.
      T-24 vs T-2 probability maps) is bound as
      ``inputs/t2-revision-evidence.json``.

    The bundle lands in the EXISTING store layout
    (``data/replay-bundles/<bundle_id>``) via the same write-once
    BundleStore contract; a conflicting re-publication raises
    BundleConflictError inside ``safe_finalize`` -> journaled, the
    OLD bundle is preserved untouched (PR#249 R2 lesson).
    """
    root = Path(store_root) if store_root else _REPO_ROOT / "data"
    if runs_dir is None:
        runs_dir = _default_runs_dir()
    rd_runs = Path(runs_dir)
    try:
        cap = DecisionTimeCapture(
            store=BundleStore(root),
            market_id=market_id,
            phase="T2",
            lineage_key=lineage_key,
            decision_at=decision_at,
            decision_cutoff=decision_cutoff,
            research_regime=research_regime,
            repo_sha=repo_sha,
            workflow_id=workflow_id,
            run_id=research_run_id,
            candidate_key=candidate_key,
            attempt=attempt or 1,
            capture_level="assembled_partial",
        )
        # ---- producer evidence: T24 dispatch sidecar (envelope /
        # prompt / model identity), read under the per-attempt
        # exclusive lock (same fence discipline as the T24 body).
        rd = _dispatch_capture_dir(rd_runs, research_run_id, candidate_key)
        if rd is None:
            if candidate_key is not None:
                cap.record_problem(
                    DISPATCH_CAPTURE_DIR_NOT_FOUND,
                    (
                        "no T24 dispatch capture sidecar for candidate "
                        f"{candidate_key!r} under run {research_run_id!r} "
                        "(T-2 escalation reuses the T24 dispatch lineage)"
                    ),
                )
        else:
            with sidecar_exclusive_lock(rd):
                # poison check happens INSIDE _bind_sidecar_evidence
                # (single choke-point; #284 P3-1 removed the outer
                # duplicate journal entry)
                _bind_sidecar_evidence(cap, rd)
        # ---- T-2 producer request (t2-dispatch claim sidecar) ----
        request = t2_producer_request_bytes
        request_ident = t2_producer_request_identity
        if request is None:
            resolved = resolve_t2_producer_request(
                rd_runs, market_id=market_id
            )
            if resolved is not None:
                request, request_ident = resolved
        if request is not None:
            cap.capture_t2_evidence(
                "inputs/t2-producer-request.bin", request
            )
            if request_ident:
                cap.capture_t2_evidence(
                    "inputs/t2-producer-request-identity.json",
                    request_ident,
                )
        else:
            cap.record_problem(
                T2_DISPATCH_CAPTURE_DIR_NOT_FOUND,
                (
                    "no t2-dispatch claim sidecar for market "
                    f"{market_id!r} — T-2 producer request evidence "
                    "missing (source: t2-dispatch claim sidecar, "
                    "distinct from the T24 dispatch capture sidecar; "
                    "bundle degrades; never guessed)"
                ),
            )
        # ---- T-2 revision evidence + plan slice --------------------
        if t2_revision_evidence is not None:
            cap.capture_t2_evidence(
                "inputs/t2-revision-evidence.json", t2_revision_evidence
            )
        if t2_strategy_plan_bytes is not None:
            cap.capture_strategy_plan(t2_strategy_plan_bytes)
        # ---- shared identity / evidence roles -----------------------
        cap.capture_research_schema(research_schema_bytes)
        cap.capture_decision_config(config_bytes)
        cap.capture_strategy_definition(strategy_bytes)
        cap.capture_sizing(sizing_bytes)
        cap.capture_account_risk_snapshot(risk_snapshot_bytes)
        cap.capture_calibration(
            version=calibration_version,
            payload=_j({"version": calibration_version}),
        )
        cap.capture_market_snapshot(
            snapshot_id=snapshot_id,
            payload=_j(market_snapshot),
        )
        if feature_snapshot_payload is not None:
            cap.capture_feature_snapshot(
                payload=feature_snapshot_payload,
                build_status=feature_snapshot_status or "ok",
            )
        cap.capture_validated_research(research_json)
        cap.capture_forecast(forecast_payload)
        cap.capture_counterfactuals(
            _j(
                {
                    "market_id": market_id,
                    "snapshot_id": snapshot_id,
                    "decision_at": decision_at,
                    "lineage_key": lineage_key,
                    "rows": counterfactual_rows,
                }
            )
        )
        result = cap.safe_finalize()
        if not result.ok:
            logger.info(
                "T-2 replay bundle %s not finalized: %s",
                cap.bundle_id,
                "; ".join(p.detail for p in result.problems)[:500],
            )
            for p in result.problems:
                _fail_open(
                    record_capture_failure,
                    runs_dir=rd_runs,
                    run_id=research_run_id,
                    bundle_id=cap.bundle_id,
                    lineage_key=lineage_key,
                    market_id=market_id,
                    reason_code=p.reason_code,
                    detail=p.detail,
                )
        return result.ok
    except Exception:  # noqa: BLE001 — capture never blocks trades
        logger.exception("T-2 decision bundle assembly failed (fail-open)")
        _fail_open(
            record_capture_failure,
            runs_dir=rd_runs,
            run_id=research_run_id,
            bundle_id="unknown",
            lineage_key=lineage_key,
            market_id=market_id,
            reason_code=CAPTURE_HOOK_EXCEPTION,
            detail="capture_v2_t2_decision_bundle raised unexpectedly",
        )
        return False
