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

- WIRED (PR-C1): dispatch sidecar (``persist_dispatch_capture``),
  decision bundle (``capture_v2_decision_bundle``), settlement
  label (``capture_settlement_label``).
- TODO(#236) PR-C2 Gate-0 gaps (NOT wired into a production path
  yet — see issue #236 comment 5697467271): T2-phase capture,
  retrieval producer evidence (``capture_retrieval``), raw producer
  response (``capture_raw_producer_response``), strategy plan
  (``capture_strategy_plan``), final delegation receipt
  (``capture_delegation_receipt``) and the feature snapshot wired
  from ``run_v2_decision``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from trader.replay.capture import (
    DecisionTimeCapture,
    append_settlement_label,
)
from trader.replay.contract import BundleStore

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parent.parent
CAPTURE_DIRNAME = "capture"


def _fail_open(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:  # noqa: BLE001 — capture must never block trades
        logger.exception("replay capture hook failed (fail-open)")
        return None


def _write_once(path: Path, data: bytes) -> bool:
    """Atomic write-once file create (#249 R1 P0-1).

    ``O_CREAT | O_EXCL``: the first writer wins, forever. A later
    write with IDENTICAL bytes is a no-op (idempotent); conflicting
    bytes keep the original and only log — the write-once fence is
    never relaxed.
    """
    import os

    if path.is_file() and path.read_bytes() == data:
        return True  # idempotent re-write of the same bytes
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        logger.warning(
            "write-once fence: keeping original bytes of %s "
            "(conflicting rewrite refused)",
            path,
        )
        return False
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return True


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
    and every file is atomic write-once — a second physical dispatch
    of the same task, or the attempt-2 semantic retry, lands in its
    OWN directory and can never pollute another occurrence's
    identity. ``dispatch_id`` is REQUIRED (no legacy write shape).
    """
    if not dispatch_id:
        raise ValueError(
            "persist_dispatch_capture requires dispatch_id "
            "(dispatch-scoped sidecar, #249 R1 P0-1)"
        )
    d = _attempt_dir(runs_dir, run_id, task_id, dispatch_id, attempt)
    d.mkdir(parents=True, exist_ok=True)
    # v1 wiring: the rendered delegation message IS the envelope
    # record (exact bytes, hash-bound into the bundle manifest)
    _write_once(d / "envelope.json", Path(envelope_path).read_bytes())
    _write_once(d / "prompt-message.bin", Path(message_path).read_bytes())
    _write_once(
        d / "identity.json",
        json.dumps(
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
    )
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
    """
    import os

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
    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    try:
        os.write(fd, body)
    finally:
        os.close(fd)
    return p


def _fallback_now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(tz=UTC).isoformat().replace("+00:00", "Z")


# ----------------------------------------------------------------------
# 2. decision-side bundle assembly (pipeline_v2)
# ----------------------------------------------------------------------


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
    """Assemble + publish the decision bundle. Never raises (logged).

    #249 R1 P0-1: ``dispatch_id``/``attempt`` select the WINNING
    physical occurrence's sidecar (from the final delegation receipt
    lineage). #249 R1 P0-2: the default ``capture_level`` honestly
    marks the strategy-identity roles as hand-assembled — such a
    bundle verifies but can never classify FULL_STRATEGY_REPLAY.
    """
    root = Path(store_root) if store_root else _REPO_ROOT / "data"
    store = BundleStore(root)
    if runs_dir is None:
        runs_dir = _REPO_ROOT / "runs"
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
        capture_level=capture_level,
    )
    rd = _dispatch_capture_dir(
        Path(runs_dir),
        research_run_id,
        candidate_key,
        dispatch_id=dispatch_id,
        attempt=attempt,
    )
    if rd is None:
        if candidate_key is not None:
            # #236 review P0-1 / #249 R1 P0-1: NEVER guess a sidecar —
            # record the mismatch as a first-class readiness problem
            # (the bundle degrades to PARTIAL/no-envelope instead of
            # binding the WRONG occurrence's envelope/prompt bytes).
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
            "replay bundle %s not finalized (readiness PARTIAL): %s",
            cap.bundle_id,
            "; ".join(p.detail for p in result.problems)[:500],
        )
        # #249 R1 P1-5: durable, lineage-keyed capture-failure journal
        # — "a decision happened but capture failed" is auditable
        # from disk, not just from logs. Journal writes are
        # themselves fail-open (never block the trading path).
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


# ----------------------------------------------------------------------
# 2b. durable capture-failure journal (#249 R1 P1-5)
# ----------------------------------------------------------------------


def _failures_path(runs_dir: str | Path, run_id: str) -> Path:
    return (
        Path(runs_dir) / CAPTURE_DIRNAME / run_id / "failures.jsonl"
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
    """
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
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    return path


def read_capture_failures(
    runs_dir: str | Path, run_id: str, *, lineage_key: str | None = None
) -> list[dict[str, Any]]:
    """Read durable capture failures (optionally by lineage)."""
    path = _failures_path(runs_dir, run_id)
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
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
