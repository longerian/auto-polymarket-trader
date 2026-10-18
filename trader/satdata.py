"""#427: V1S shadow-arm declarations + quota gate (SSOT).

The V1S experiment charter (issue #427, pre-registered; input: #422
saturation backtest, Brier 0.4935 vs A 0.5259, paired p=0.0015)
runs a SHADOW arm ``v1s-shadow`` = the v2 T-24 market-blind research
contract with exactly ONE variable: the saturated PIT data block
(trader.football.pit_saturated) injected as the feature payload.

Key facts (see issue #427):

- **prediction-only**: the arm records research forecasts and NEVER
  places orders; V1 live and #420 V1L paths are untouched.
- the production flag ``strategy_v2.feature_snapshot_in_research``
  stays OFF — the V1S arm injects the saturated block through its own
  ISOLATED ``[v1s_shadow]`` config section (top-level, so
  ``strategy_v2_config_revision`` — the live decision identity hash —
  is byte-for-byte unaffected).
- samples land in ``runs/<run>/v1s-samples.jsonl`` aligned with the
  forecast-ledger caliber (market_id / decision_ts / p_raw / model
  identity / provenance) so #231 four-Gate / CLV evaluation can join
  them without adapters.

Quota gate (user ruling 2026-10-16, fail-closed, NOT a fault):

1. Kimi (``kimi/kimi-for-coding``) is the primary producer;
2. on a Kimi 403/quota exhaustion the day's remaining V1S spawns run
   fully degraded to GLM-5.2 (``zai/glm-5.2``, the repo's existing
   fallback ref — trader.delegation.GLM_FALLBACK_MODEL_REF);
3. when GLM is ALSO unavailable the day is closed as ``NO_RUN`` —
   recorded as a daily ledger marker (non-fault, fail-closed), and
   the remaining candidates are skipped without error propagation.

No low-frequency capping (GLM quota is generous).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

#: Canonical arm identity stamped on the V1S envelope + ledger rows.
V1S_ARM_ID = "v1s-shadow"

#: Issue that pre-registers the experiment.
V1S_ISSUE = 427

#: Samples ledger schema id (forecast-ledger-aligned caliber).
V1S_SAMPLE_SCHEMA = "v1s_sample/1"

#: Quota-gate daily-state schema id.
V1S_QUOTA_STATE_SCHEMA = "v1s_quota_state/1"

#: Producer states (quota gate): kimi primary → glm degraded → no_run.
QUOTA_KIMI = "kimi"
QUOTA_GLM = "glm"
QUOTA_NO_RUN = "no_run"

#: Prompt-side honesty note for the saturated block (market-blind:
#: pre-match facts only, unavailable fields stay unavailable).
V1S_SATURATION_NOTE = (
    "FootballPitSaturatedV1 (point-in-time, as_of = kickoff - 24h). "
    "Standings / recent form (incl. shots) / H2H / Elo are pre-match "
    "facts recomputed strictly from matches fully finished and "
    "reported before as_of (leakage-scan enforced). injuries / "
    "suspensions / expected_lineups are 'unavailable' — report them "
    "as unavailable; NEVER invent, infer, or zero-fill a value. No "
    "market price is visible to you (market-blind contract)."
)


def quota_state_path(runs_dir: str | Path, day: date | datetime) -> Path:
    """Daily quota-state ledger path (one JSON per calendar day)."""
    if isinstance(day, datetime):
        day = day.date()
    root = Path(runs_dir) / "v1s-shadow"
    return root / f"quota-state-{day.isoformat()}.json"


def load_quota_state(path: Path) -> dict[str, Any]:
    """Idempotent read of the daily state (missing ⇒ fresh kimi)."""
    if not path.is_file():
        return {
            "schema": V1S_QUOTA_STATE_SCHEMA,
            "state": QUOTA_KIMI,
            "updated_at": None,
            "evidence": [],
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        # corrupt/unreadable daily state (partial write, disk hiccup)
        # — #429 review P2-1: never let the read escape into the V1S
        # finisher; fail-closed to the fresh kimi default (the gate
        # re-derives from evidence on the next transition record).
        return {
            "schema": V1S_QUOTA_STATE_SCHEMA,
            "state": QUOTA_KIMI,
            "updated_at": None,
            "evidence": [],
        }
    if not isinstance(data, dict) or data.get("state") not in (
        QUOTA_KIMI,
        QUOTA_GLM,
        QUOTA_NO_RUN,
    ):
        # tampered/corrupt state — fail-closed to the safe default
        # (re-derive from evidence on the next record).
        return {
            "schema": V1S_QUOTA_STATE_SCHEMA,
            "state": QUOTA_KIMI,
            "updated_at": None,
            "evidence": [],
        }
    return data


def save_quota_state(
    path: Path, state: dict[str, Any], now: datetime | None = None
) -> None:
    """Write-once-per-transition daily state (atomic, non-fault)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(state)
    payload["updated_at"] = (
        now or datetime.now(tz=UTC)
    ).isoformat()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=1),
        encoding="utf-8",
    )
    tmp.replace(path)


def record_is_timeout_like(record: Any) -> bool:
    """#434: is this terminal record TIMEOUT-class (ambiguous evidence)?

    True when the terminal status is ``timed_out``, the fallback
    reason is timeout, or the error_class mentions timeout — the
    stateful specialist session may STILL complete after the
    parent-side timeout, so this is never proof the producer died.
    """
    status = getattr(record, "status", None)
    status_value = getattr(status, "value", status)
    fallback_reason = getattr(record, "fallback_reason", None)
    fallback_reason_value = (
        getattr(fallback_reason, "value", fallback_reason)
        if fallback_reason is not None
        else None
    )
    error_class = str(getattr(record, "error_class", "") or "")
    return (
        status_value == "timed_out"
        or fallback_reason_value == "timeout"
        or "timeout" in error_class
    )


def classify_delegation(
    record: Any,
    *,
    state: str | None = None,
) -> str | None:
    """Quota-gate transition implied by one delegation record, or None.

    ``state`` is the CURRENT daily gate state (kimi/glm/no_run) so a
    ``failed_provider`` outcome can distinguish "primary died, GLM
    not yet tried" from "GLM was already the producer and also died"
    (#429 review P1-2 — the pre-fix version mapped every
    failed_provider straight to NO_RUN, closing the whole day without
    ever attempting GLM).

    Mapping (fail-closed, conservative):

    - completed_valid with a kimi-family effective model, no fallback
      ⇒ ``None`` (state unchanged);
    - any completed/terminal record evidencing a kimi quota/rate/bill
      fallback (native-provider failover to GLM) ⇒ :data:`QUOTA_GLM`
      — the day's remaining spawns degrade fully to GLM;
    - ``failed_provider`` WITH evidence GLM was already tried (the
      day state is glm, the effective model is glm-family, or the
      fallback layer was already native-provider — kimi AND GLM both
      unavailable) ⇒ :data:`QUOTA_NO_RUN`;
    - ``failed_provider`` WITHOUT GLM-tried evidence (transient
      provider failure, e.g. a nonzero spawn exit before any fallback
      engaged) ⇒ :data:`QUOTA_GLM` — the next spawn is pinned to the
      GLM fallback ref and the day does NOT close on the first
      transient fault;
    - (#434) any TIMEOUT-class terminal record (``timed_out`` status,
      ``fallback_reason=timeout``, or a timeout ``error_class``) is
      AMBIGUOUS evidence (the stateful specialist session may complete
      AFTER the parent-side timeout, as observed on 2026-10-17/18) —
      it never closes the day. #434 review P2-2: while the day is
      still on the kimi channel a timeout degrades the day to GLM
      (retry on the fallback producer — a hanging kimi must not pin
      the whole day); once the day already degraded to GLM the
      timeout returns ``None`` (the day stays open; only the
      consecutive-timeout circuit breaker —
      ``V1S_TIMEOUT_STRIKE_LIMIT`` in trader.cli — may close it).
    """
    status = getattr(record, "status", None)
    status_value = getattr(status, "value", status)
    fallback_layer = getattr(record, "fallback_layer", None)
    fallback_layer_value = (
        getattr(fallback_layer, "value", fallback_layer)
        if fallback_layer is not None
        else None
    )
    effective_model = str(getattr(record, "effective_model", "") or "")
    # #434 P1: a TIMEOUT-class failure is NOT proof the producer died.
    # The OpenClaw agent session is stateful and keeps running after
    # the CLI-side timeout fires (observed: pinned-GLM completions
    # landed ~5 minutes AFTER the phase recorded the timeout as
    # failed_provider). A timeout-like terminal record therefore must
    # NEVER close the day. #434 review P2-2: on the kimi channel a
    # timeout degrades to GLM (a hanging kimi must not pin the whole
    # day); only once GLM is already the producer does the timeout
    # leave the state unchanged (day stays open, the consecutive
    # timeout strike counter watches for a genuinely dead provider).
    if record_is_timeout_like(record):
        if state == QUOTA_GLM or state == QUOTA_NO_RUN:
            return None
        return QUOTA_GLM
    glm_already_tried = (
        fallback_layer_value == "native_provider"
        or state == QUOTA_GLM
        or "glm" in effective_model.lower()
    )
    if status_value == "failed_provider":
        if glm_already_tried:
            # the native chain (kimi primary → GLM fallback) exhausted
            return QUOTA_NO_RUN
        # transient provider death with GLM never attempted — retry
        # the day's remaining spawns fully degraded to GLM
        return QUOTA_GLM
    if fallback_layer_value == "native_provider" and effective_model:
        # proven native failover (typically kimi 403/quota → GLM):
        # degrade the day's remaining V1S spawns to GLM in full
        return QUOTA_GLM
    return None


def append_v1s_sample(
    path: Path,
    record: dict[str, Any],
) -> bool:
    """Append one forecast-ledger-aligned V1S sample (write-once
    JSONL, lineage-deduped: a repeated ``(run_id, market_id)`` pair is
    a NO-OP — #429 review P3-5, a crashed-and-rerun phase must not
    double-append the same run's sample). Returns True when appended.
    """
    lineage = (record.get("run_id"), record.get("market_id"))
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    prior = json.loads(line)
                except json.JSONDecodeError:
                    continue  # unparseable legacy line — never blocks
                if (prior.get("run_id"), prior.get("market_id")) == lineage:
                    return False
        except OSError:
            pass  # unreadable ledger — append (best effort, as before)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return True


def v1s_sample_record(
    *,
    run_id: str,
    candidate_key: str,
    market_id: str,
    decision_ts: str,
    kickoff_utc: str,
    task_id: str,
    status: str,
    effective_model: str | None,
    requested_model: str | None,
    fallback_used: bool,
    fallback_layer: str | None,
    saturation_status: str,
    p_raw: dict[str, str] | None,
    research_path: str | None,
    quota_state: str,
) -> dict[str, Any]:
    """One V1S sample row — forecast-ledger caliber (aligns with
    trader.ledgers forecast_ledger columns so #231 four-Gate / CLV
    evaluation can join without adapters). ``orders`` is always
    ``"none"``: the arm is prediction-only."""
    return {
        "schema": V1S_SAMPLE_SCHEMA,
        "arm": V1S_ARM_ID,
        "issue": V1S_ISSUE,
        "run_id": run_id,
        "candidate_key": candidate_key,
        "market_id": market_id,
        "decision_ts": decision_ts,
        "kickoff_utc": kickoff_utc,
        "task_id": task_id,
        "status": status,
        "p_raw": p_raw,
        "requested_model": requested_model,
        "effective_model": effective_model,
        "fallback_used": fallback_used,
        "fallback_layer": fallback_layer,
        "saturation_status": saturation_status,
        "research_path": research_path,
        "quota_state": quota_state,
        "orders": "none",
    }


__all__ = [
    "QUOTA_GLM",
    "QUOTA_KIMI",
    "QUOTA_NO_RUN",
    "V1S_ARM_ID",
    "V1S_ISSUE",
    "V1S_QUOTA_STATE_SCHEMA",
    "V1S_SATURATION_NOTE",
    "V1S_SAMPLE_SCHEMA",
    "append_v1s_sample",
    "classify_delegation",
    "load_quota_state",
    "quota_state_path",
    "record_is_timeout_like",
    "save_quota_state",
    "v1s_sample_record",
]
