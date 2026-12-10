import argparse
import dataclasses
import hmac
import json
import sys
import traceback
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from trader.approvals import EXACT_APPROVAL_PHRASES, ApprovalService
from trader.auto_execution import AutoDecisionStatus, AutoExecutionService
from trader.automation import (
    HEAVY_RESEARCH_FINALIZE_RESERVE_SECONDS,
    HEAVY_RESEARCH_MIN_SECONDS,
    HEAVY_RESEARCH_REQUIRED_ACTIONS,
    T2_DISPATCH_DEFAULT_BATCH,
    automation_run_id,
    dispatch_due_t2_work,
    finalize_auto_execute_t2_tail,
    inspect_t2_dispatch_state,
    reconcile_t2_occurrences,
    renew_t2_claim_lease,
    requeue_budget_deferred_t2_occurrence,
    t2_directive_usable_until,
    t2_fence_root_cause,
    t2_occurrence_outcome,
    t2_tail_allows_tokenless_finalize,
    t2_tick_budget,
    validate_t2_claim_token,
)
from trader.automation import (
    _parse_timestamp as _parse_ts,
)
from trader.batch import execute_t2_plan
from trader.cash_reconciliation import CashReconciliationService
from trader.config import load_config
from trader.daily import (
    BASE_SCAN_HORIZON_HOURS,
    RUN_ID_PATTERN,
    finalize_daily_run,
    finalize_t2_run,
    prepare_daily_run,
    prepare_t2_run,
    v2_sampling_enabled,
)
from trader.dashboard_server import serve_dashboard
from trader.execution import (
    ExecutionRejected,
    ExecutionService,
    PreSubmissionFailure,
    RemoteConfirmedLocalFailure,
    RemoteSubmissionUnknown,
    SafeOperatorError,
)
from trader.fuse import load_fused_competitions
from trader.models import (
    ExecutionMode,
    FootballMarket,
    ResearchAssessment,
    StrategyMode,
)
from trader.operations import (
    AdvanceResult,
    DailyOperationsService,
    WorkflowStatus,
    is_retry_later_error,
)
from trader.operations_models import (
    NON_TERMINAL_T2_REQUIRED_ACTIONS,
    DiagnosticSeverity,
    WorkflowSource,
)
from trader.operations_storage import OperationsStorage
from trader.polymarket_live import (
    CredentialInitializationError,
    build_live_gateway_from_env,
)
from trader.polymarket_public import PublicDataUnavailable, PublicPolymarket
from trader.risk import strategy_expiry
from trader.settlement import SettlementService
from trader.storage import Storage
from trader.strategy_versions import (
    STRATEGY_KEY,
    build_versioned_candidate,
    research_blockers_for_definition,
    strategy_code_revision,
)

_BACKGROUND_READ_ERRORS = (
    CredentialInitializationError,
    PublicDataUnavailable,
    httpx.HTTPError,
    TimeoutError,
    OSError,
)


def _format_sync_summary(summary: Any, cash_reconciliation: Any | None = None) -> str:
    message = (
        f"synced open_orders={summary.open_orders} "
        f"trades={summary.trades} positions={summary.positions} "
        f"reconciled_orders={summary.reconciled_orders} "
        f"confirmed_fills={summary.confirmed_fills} "
        f"incomplete_orders={summary.incomplete_orders} "
        f"attribution_errors={summary.attribution_errors} "
        f"external_fills={summary.external_fills}"
    )
    if summary.cash is not None:
        message += (
            f" cash={summary.cash} "
            f"position_value={summary.position_value} equity={summary.equity}"
        )
    if cash_reconciliation is not None:
        message += (
            f" cash_reconcile_checked={cash_reconciliation.checked}"
            f" cash_reconcile_matched={cash_reconciliation.matched}"
            f" cash_reconcile_pending={cash_reconciliation.pending}"
            f" cash_reconcile_mismatch={cash_reconciliation.mismatched}"
            f" cash_reconcile_ambiguous={cash_reconciliation.ambiguous}"
        )
    return message


def _base_retry_horizon_hours(row) -> int:
    """Issue #35 R5 (review P0-1): the horizon a Base recovery resume uses.

    Prefers the ORIGINAL occurrence ``hours`` persisted in the Base retry
    payload (written by ``persist_base_scan_retry_later`` from the
    service's ``horizon_hours``); falls back to the canonical Base scan
    horizon constant for legacy rows persisted before the payload existed.
    NEVER derives the horizon from ``trading.t2_hours``.
    """
    try:
        payload = json.loads(row.payload_json) if row.payload_json else {}
    except (ValueError, TypeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    hours = payload.get("hours")
    if isinstance(hours, int) and not isinstance(hours, bool) and hours > 0:
        return hours
    return BASE_SCAN_HORIZON_HOURS


def _coerce_utc(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    return _parse_ts(value)


def _v1l_shadow_phase(
    *,
    enabled: bool,
    delegate: Callable[..., Any],
    model_ref: str | None,
    run_id: str,
    workflow_id: str,
    ordered_keys: list[str],
    records_by_key: dict[str, Any],
    by_key: dict[str, Any],
    live_research_dir,
    shadow_research_dir,
    runs_dir,
    time_budget_seconds: float | None,
    now,
    budget_probe: Callable[[], float | None],
    promote_lock,
    wall_remaining: Callable[[], float | None],
    budget_allows: Callable[[float | None], bool],
    budget_guard: dict[str, Any],
    results_out: list[dict[str, Any]],
    feature_snapshot_provider_factory: Callable[[Any], Any],
    lesson_context_provider_factory: Callable[[Any], Any],
    lesson_id_whitelist: tuple[str, ...] = (),
) -> None:
    """#420 V1L: dedicated SHADOW dispatch phase.

    Review P1-1/P1-2 hardening: runs strictly AFTER the whole live
    batch has settled, sequentially, gated by its own remaining-budget
    check, and every shadow failure (delegate exception OR pair-log
    exception) is recorded into ``budget_guard["v1l_pair_log_errors"]``
    — the live cohort selection and dispatch loop are never affected.
    """
    if not enabled:
        return
    from trader.k3_dispatch import T24_DELEGATION_PHASE
    from trader.lessons.v1l import V1L_ARM_ID
    from trader.v1l_records import (
        append_paired_decision,
        paired_decision_record,
    )

    for key in ordered_keys:
        candidate = by_key.get(key)
        live_record = records_by_key.get(key)
        if candidate is None or live_record is None:
            continue
        remaining = wall_remaining()
        if not budget_allows(remaining):
            stop = budget_guard.setdefault("v1l_shadow_stop", {})
            stop["stopped_reason"] = (
                "budget_unavailable_fail_closed"
                if remaining is None
                else "remaining_below_threshold"
            )
            stop["stopped_at_candidate"] = key
            stop["remaining_seconds_at_stop"] = remaining
            break
        try:
            shadow_record = delegate(
                model_ref=model_ref,
                run_id=run_id,
                workflow_id=workflow_id,
                candidate=candidate,
                research_dir=shadow_research_dir,
                runs_dir=runs_dir,
                time_budget_seconds=time_budget_seconds,
                now=now,
                marker=None,
                budget_probe=budget_probe,
                promote_lock=promote_lock,
                research_contract="v2",
                feature_snapshot_provider=(
                    feature_snapshot_provider_factory(candidate)
                ),
                lesson_context_provider=(
                    lesson_context_provider_factory(candidate)
                ),
                experiment_arm=V1L_ARM_ID,
            )
        except Exception as exc:  # noqa: BLE001
            budget_guard.setdefault("v1l_pair_log_errors", []).append(
                {
                    "candidate_key": key,
                    "stage": "shadow_delegate",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue
        results_out.append(
            {
                "candidate_key": key,
                "task_id": shadow_record.task_id,
                "status": shadow_record.status.value,
                "lesson_context_status": shadow_record.lesson_context_status,
                "lesson_injected_count": shadow_record.lesson_injected_count,
            }
        )
        # #420 V1L: decision-time PAIRED record — durable, write-once
        # (market+phase keyed, rerun-safe). Shadow-evidence ONLY; its
        # failure modes are fail-open to the live dispatch loop.
        try:
            append_paired_decision(
                Path(str(runs_dir)) / run_id / "v1l-pairs.jsonl",
                paired_decision_record(
                    run_id=run_id,
                    candidate_key=key,
                    market_id=getattr(candidate, "market_id", None),
                    phase=T24_DELEGATION_PHASE,
                    decided_at=(
                        shadow_record.finished_at
                        or shadow_record.started_at
                    ),
                    live={
                        "task_id": live_record.task_id,
                        "status": live_record.status.value,
                        "research_path": str(
                            Path(str(live_research_dir)) / f"{key}.json"
                        ),
                    },
                    shadow={
                        "task_id": shadow_record.task_id,
                        "status": shadow_record.status.value,
                        "research_path": str(
                            Path(str(shadow_research_dir)) / f"{key}.json"
                        ),
                        "lesson_context_status": (
                            shadow_record.lesson_context_status
                        ),
                        "lesson_injected_count": (
                            shadow_record.lesson_injected_count
                        ),
                    },
                    lesson_refs=shadow_record.lesson_refs,
                    lesson_id_whitelist=lesson_id_whitelist,
                ),
            )
        except Exception as exc:  # noqa: BLE001
            budget_guard.setdefault("v1l_pair_log_errors", []).append(
                {
                    "candidate_key": key,
                    "stage": "pair_log",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )


def _v1s_pit_saturated_provider(candidate, at):
    """#427 V1S: lazy per-candidate saturated PIT snapshot wiring.

    Reuses the #427-hardened entity resolver (manual overrides +
    token-fuzzy tiers) for fixture resolution, then builds the
    saturated block strictly as-of kickoff-24h with the fail-closed
    leakage scan. Every failure mode converts to the wiring envelope
    (``build_failed:<reason>``) — a snapshot/leak problem NEVER blocks
    the research delegation itself (same contract as the #126 thin
    snapshot wiring).
    """

    def _provider():
        import hashlib

        from trader.football.pit_saturated import (
            PIT_SATURATED_INPUT_REF_TYPE,
            PitLeakageViolation,
            build_pit_saturated_snapshot,
            canonical_snapshot_json,
        )
        from trader.football.research_wiring import (
            resolve_fixture_for_candidate,
        )
        from trader.football.warehouse import FootballWarehouse
        from trader.satdata import V1S_SATURATION_NOTE

        def _failed(reason: str) -> dict[str, Any]:
            return {
                "status": f"build_failed:{reason}",
                "regime": "B",
                "input_ref": None,
                "feature_snapshot": None,
                "note": V1S_SATURATION_NOTE,
            }

        warehouse = FootballWarehouse.open()
        try:
            try:
                fixture_id = resolve_fixture_for_candidate(
                    warehouse, candidate
                )
            except LookupError as exc:
                # reason fidelity (#427 follow-up, 2026-10-21 production
                # triage): resolve_fixture_for_candidate raises distinct
                # LookupError reasons (``team_unresolved`` from the alias
                # tiers, ``fixture_unresolved`` for pairing/kickoff gaps).
                # Collapsing everything to "fixture_unresolved" hid the
                # actual root cause in 24/26 production samples — surface
                # the true prefix instead (same convention as
                # build_candidate_feature_snapshot in research_wiring).
                reason = str(exc).split(":", 1)[0].strip()
                return _failed(reason or "fixture_unresolved")
            except ValueError as exc:
                reason = str(exc).split(":", 1)[0].strip()
                return _failed(reason or "fixture_ambiguous")
            row = warehouse.get_fixture(fixture_id)
            if row is None:
                return _failed("unknown_fixture")
            try:
                payload = build_pit_saturated_snapshot(
                    warehouse.conn,
                    fixture_id=fixture_id,
                    competition_id=row["competition_id"],
                    season=row["season"],
                    kickoff=row["kickoff_at"],
                    home_team_id=row["home_team_id"],
                    away_team_id=row["away_team_id"],
                )
            except PitLeakageViolation:
                # ⛔ fail-closed: a leaky block NEVER reaches the prompt
                return _failed("leak_scan")
            digest = hashlib.sha256(
                canonical_snapshot_json(payload).encode("utf-8")
            ).hexdigest()
            return {
                "status": "ok",
                "regime": "B",
                "input_ref": {
                    "type": PIT_SATURATED_INPUT_REF_TYPE,
                    "fixture_id": fixture_id,
                    "as_of": payload["as_of"],
                    "payload_hash": f"sha256:{digest}",
                },
                "feature_snapshot": payload,
                "note": V1S_SATURATION_NOTE,
            }
        except Exception:  # noqa: BLE001 — fail-closed, never block
            return _failed("provider_error")
        finally:
            warehouse.close()

    return _provider


def _v1s_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _bridge_root_from_env_or_none():
    """Issue #487: best-effort bridge root from the environment."""
    from trader.spawn_proxy import bridge_root_from_env

    return bridge_root_from_env()


class _V1sDryRunSpawn:
    """#427 V1S dry-run spawn: deterministic, consumes NO model quota.

    Writes a schema-valid v2 research artifact (uniform 1/3 x 1/3 x
    1/3 — deliberately uninformative, the dry run exercises the
    PLUMBING, not forecasting) so the whole validate→promote→sample
    lifecycle runs end-to-end without any provider call.
    """

    def __init__(self, market_id: str | None = None):
        self.market_id = market_id
        self.calls: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        self.calls.append({"task_id": task_id, "envelope": envelope})
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        market = self.market_id or envelope["candidate"]["market_id"]
        out.write_text(
            json.dumps(
                {
                    "market_id": market,
                    "researched_at": _v1s_now_iso(),
                    "forecast_probabilities": {
                        "home": "0.3333",
                        "draw": "0.3334",
                        "away": "0.3333",
                    },
                    "confidence": "low",
                    "evidence": [
                        {
                            "claim": "dry-run plumbing validation",
                            "source_url": "https://example.com/dry-run",
                            "source_name": "v1s-dry-run",
                            "published_at": envelope["created_at"],
                        }
                    ],
                    "veto_reasons": [],
                    "limitations": [
                        "v1s dry-run: deterministic stub, no model quota consumed"
                    ],
                    "contrary_case": "dry-run plumbing validation only",
                    "summary": "v1s dry-run",
                }
            ),
            encoding="utf-8",
        )
        from types import SimpleNamespace

        from trader.delegation import FallbackLayer

        return SimpleNamespace(
            returncode=0,
            effective_model="kimi/kimi-for-coding",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={"dry_run": True},
        )


#: #434: minimum per-candidate specialist budget when GLM is the
#: V1S producer. Measured pinned-GLM completions run ~5-10 minutes;
#: the historical 600s default (further clamped by the wall budget)
#: fired the CLI-side --timeout mid-flight, recording failed_provider
#: while the stateful specialist session was still running (and later
#: completed). The delegate-side wall clamp still caps/refuses the
#: actual spawn window, so this floor never violates the cron budget.
V1S_GLM_SPAWN_BUDGET_SECONDS = 900
#: Issue #545 hotfix: the v1s shadow budget reserve may claim at most
#: this fraction of the live wall-remaining at dispatch start. Without
#: the clamp, 3 x ledger-p95 (3780s on 2026-11-25) exceeded the whole
#: 1800s cron budget and the main admission gate fail-closed at the
#: first candidate (0 spawns all morning).
V1S_RESERVE_MAX_FRACTION = 0.35

#: #434 review P2-1: consecutive-timeout circuit breaker. A provider
#: that is genuinely dead while every failure surfaces as timeout
#: text (network black hole, persistent 504s) would otherwise keep the
#: V1S daily gate open forever and burn the whole day's budget. After
#: this many CONSECUTIVE timeout-class records with no completed_valid
#: in between, the gate closes the day as NO_RUN (reason
#: ``timeout_strike``). Any valid completion resets the counter — the
#: "a late completion must not close the day" #434 semantics are
#: preserved for any provider that is still producing winners.
V1S_TIMEOUT_STRIKE_LIMIT = 5


def _v1s_shadow_phase(
    *,
    enabled: bool,
    delegate: Callable[..., Any],
    model_ref: str | None,
    run_id: str,
    workflow_id: str,
    ordered_keys: list[str],
    by_key: dict[str, Any],
    live_research_dir,
    shadow_research_dir,
    runs_dir,
    time_budget_seconds: float | None,
    now,
    budget_probe: Callable[[], float | None],
    promote_lock,
    wall_remaining: Callable[[], float | None],
    budget_allows: Callable[[float | None], bool],
    budget_guard: dict[str, Any],
    results_out: list[dict[str, Any]],
    dry_run: bool = False,
    # #551 PR-3: optional lesson-wiring factory for the shadow arm
    # (None — the default and the historical behavior — keeps the
    # V1S arm BLIND: the dual-arm contrast needs the control arm
    # lesson-free while the live arm injects).
    lesson_context_provider_factory: Callable[[Any], Any] | None = None,
) -> None:
    """#427 V1S: dedicated SHADOW dispatch phase (prediction-only).

    Same isolation rules as the #420 V1L phase: strictly AFTER the
    whole live batch settles, sequential, independently
    budget-guarded, exception-isolated — the live v1.1.1 loop and the
    V1L frozen-research sharing are never touched.

    Quota gate (user ruling 2026-10-16, three states):

    - kimi primary (``kimi/kimi-for-coding``);
    - kimi 403/quota → the day's remaining V1S spawns are pinned to
      the repo GLM fallback ref (full degradation, spawn-level
      ``model_override`` — no ping-pong);
    - GLM also unavailable → the day closes as NO_RUN (daily ledger
      marker, NON-FAULT — ``budget_guard["v1s_no_run"]`` records the
      close; nothing raises into the live path).

    ``dry_run=True`` swaps the physical spawn for the deterministic
    stub (:class:`_V1sDryRunSpawn`) — zero model quota, full
    validate→promote→sample plumbing.
    """
    if not enabled:
        return
    import json as _json

    from trader.delegation import GLM_FALLBACK_MODEL_REF
    from trader.k3_dispatch import spawn_specialist
    from trader.satdata import (
        QUOTA_GLM,
        QUOTA_NO_RUN,
        V1S_ARM_ID,
        append_v1s_sample,
        classify_delegation,
        load_quota_state,
        quota_state_path,
        record_is_timeout_like,
        save_quota_state,
        v1s_sample_record,
    )

    state_path = quota_state_path(runs_dir, now)
    quota_state = load_quota_state(state_path)
    if quota_state["state"] == QUOTA_NO_RUN:
        budget_guard["v1s_no_run"] = {
            "reason": "daily_quota_state_no_run",
            "state_path": str(state_path),
        }
        return

    # 2026-11-03 (#510): production model_ref moved to
    # deepseek/deepseek-v4-pro (#490 four-arm matrix). The kimi-403
    # degradation pin applies to KIMI-family refs (kimi/k3,
    # kimi/kimi-for-coding — the kimi channel is the thing that 403s)
    # and the direct GLM ref; a ds-v4-pro ref passes through verbatim
    # (a QUOTA_GLM state says the KIMI channel is dead, nothing about
    # deepseek). Forcing GLM onto a ds-v4-pro request produced
    # spawn_model_route_mismatch rejections (2026-11-02 m013).
    _glm_ref = model_ref in (
        GLM_FALLBACK_MODEL_REF,
        "kimi/k3",
        "kimi/kimi-for-coding",
    )

    def _glm_is_producer() -> bool:
        """#434 P2: GLM is the day's producer when the arm's ref is
        kimi-family (the 403-degradation chain pins GLM for the rest
        of the day) or the direct GLM ref. Non-kimi/non-GLM refs
        (e.g. ds-v4-pro) are never overridden (#510)."""
        return (
            quota_state["state"] == QUOTA_GLM and _glm_ref
        ) or model_ref == GLM_FALLBACK_MODEL_REF

    def _spawn(*, task_id, message_path, timeout_seconds, **kwargs):
        if dry_run:
            return _V1sDryRunSpawn()(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )
        model_override = kwargs.get("model_override")
        if model_override is None:
            kwargs = dict(kwargs)
            if _glm_is_producer():
                # kimi-family ref + 403-degraded day (or direct GLM ref):
                # pin the GLM fallback for every spawn (#434 P2).
                kwargs["model_override"] = GLM_FALLBACK_MODEL_REF
            elif model_ref != GLM_FALLBACK_MODEL_REF and not _glm_ref:
                # #510/#516 follow-up: a NON-kimi, NON-GLM production ref
                # (e.g. deepseek/deepseek-v4-pro) must pass through as an
                # explicit override — otherwise spawn_specialist routes to
                # the agent-profile default (kimi), the dispatcher sees a
                # requested!=effective model split, and every sample lands
                # in the wrong cohort (2026-11-06: 7 valid all executed on
                # kimi despite model_ref=ds-v4-pro).
                kwargs["model_override"] = model_ref
        return spawn_specialist(
            task_id=task_id,
            message_path=message_path,
            timeout_seconds=timeout_seconds,
            **kwargs,
        )

    samples_path = Path(str(runs_dir)) / run_id / "v1s-samples.jsonl"

    def _record_transition(transition: str, evidence: dict) -> None:
        quota_state["state"] = transition
        quota_state.setdefault("evidence", []).append(evidence)
        save_quota_state(state_path, quota_state, now=now)

    for key in ordered_keys:
        candidate = by_key.get(key)
        if candidate is None:
            continue
        # #434 P1: when GLM is the producer, the per-candidate
        # requested budget is floored at the measured GLM latency
        # (~5-10 min) so the CLI-side --timeout does not fire while
        # the specialist session is still productively running. The
        # whole-run wall clamp inside the delegate still applies (and
        # refuses the spawn, DEFERRED_BUDGET — never failed_provider
        # — when the remaining window cannot fit it), so the
        # fail-closed budget contract is preserved.
        candidate_budget = time_budget_seconds
        if (
            _glm_is_producer()
            and candidate_budget is not None
            and candidate_budget < V1S_GLM_SPAWN_BUDGET_SECONDS
        ):
            candidate_budget = V1S_GLM_SPAWN_BUDGET_SECONDS
        remaining = wall_remaining()
        if not budget_allows(remaining):
            stop = budget_guard.setdefault("v1s_shadow_stop", {})
            stop["stopped_reason"] = (
                "budget_unavailable_fail_closed"
                if remaining is None
                else "remaining_below_threshold"
            )
            stop["stopped_at_candidate"] = key
            stop["remaining_seconds_at_stop"] = remaining
            break
        try:
            shadow_record = delegate(
                model_ref=model_ref,
                run_id=run_id,
                workflow_id=workflow_id,
                candidate=candidate,
                research_dir=shadow_research_dir,
                runs_dir=runs_dir,
                time_budget_seconds=candidate_budget,
                now=now,
                marker=None,
                budget_probe=budget_probe,
                promote_lock=promote_lock,
                research_contract="v2",
                spawn=_spawn,
                feature_snapshot_provider=_v1s_pit_saturated_provider(
                    candidate, now
                ),
                experiment_arm=V1S_ARM_ID,
                # #551 PR-3: lesson wiring gate — the BLIND control arm
                # default; the caller passes the provider factory
                # only when the master switch + v1s arm flag are ON.
                lesson_context_provider=lesson_context_provider_factory(
                    candidate
                )
                if lesson_context_provider_factory is not None
                else None,
            )
        except Exception as exc:  # noqa: BLE001
            budget_guard.setdefault("v1s_shadow_errors", []).append(
                {
                    "candidate_key": key,
                    "stage": "shadow_delegate",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            continue
        results_out.append(
            {
                "candidate_key": key,
                "task_id": shadow_record.task_id,
                "status": shadow_record.status.value,
                "saturation_status": shadow_record.feature_snapshot_status,
            }
        )
        # quota gate transition (kimi → glm → no_run), fail-closed
        transition = classify_delegation(
            shadow_record, state=quota_state["state"]
        )
        if transition is not None and transition != quota_state["state"]:
            _record_transition(
                transition,
                {
                    "candidate_key": key,
                    "task_id": shadow_record.task_id,
                    "status": shadow_record.status.value,
                    "effective_model": shadow_record.effective_model,
                    "fallback_layer": (
                        shadow_record.fallback_layer.value
                        if shadow_record.fallback_layer is not None
                        else None
                    ),
                },
            )
            if transition == QUOTA_NO_RUN:
                budget_guard["v1s_no_run"] = {
                    "reason": "producer_chain_unavailable",
                    "stopped_at_candidate": key,
                    "state_path": str(state_path),
                }
                break
        # #434 review P2-1: consecutive-timeout circuit breaker. Track
        # the streak of timeout-class records with no completed_valid
        # in between; any valid completion resets it (a provider still
        # producing winners is alive — a late completion still never
        # closes the day). When the streak reaches the limit the gate
        # closes NO_RUN so a provider that only ever presents as a
        # network black hole cannot burn the whole day's budget.
        if record_is_timeout_like(shadow_record):
            quota_state["timeout_streak"] = (
                int(quota_state.get("timeout_streak", 0)) + 1
            )
            save_quota_state(state_path, quota_state, now=now)
        elif (
            shadow_record.status.value == "completed_valid"
            and quota_state.get("timeout_streak")
        ):
            quota_state["timeout_streak"] = 0
            save_quota_state(state_path, quota_state, now=now)
        if (
            quota_state["state"] != QUOTA_NO_RUN
            and int(quota_state.get("timeout_streak", 0))
            >= V1S_TIMEOUT_STRIKE_LIMIT
        ):
            quota_state["state"] = QUOTA_NO_RUN
            quota_state.setdefault("evidence", []).append(
                {
                    "candidate_key": key,
                    "task_id": shadow_record.task_id,
                    "reason": "timeout_strike",
                    "timeout_streak": quota_state["timeout_streak"],
                }
            )
            save_quota_state(state_path, quota_state, now=now)
            budget_guard["v1s_no_run"] = {
                "reason": "timeout_strike",
                "stopped_at_candidate": key,
                "state_path": str(state_path),
            }
            break
        # forecast-ledger-caliber sample (p_raw from the promoted v2
        # artifact when the delegation completed valid; fail-open on
        # any read error — the delegation row is already durable)
        p_raw = None
        research_path = (
            Path(str(shadow_research_dir)) / f"{candidate.candidate_key}.json"
        )
        try:
            if shadow_record.status.value == "completed_valid":
                payload = _json.loads(
                    research_path.read_text(encoding="utf-8")
                )
                raw = payload.get("forecast_probabilities")
                if isinstance(raw, dict):
                    p_raw = {
                        str(k): str(v) for k, v in raw.items()
                    }
        except (OSError, ValueError):
            p_raw = None
        try:
            append_v1s_sample(
                samples_path,
                v1s_sample_record(
                    run_id=run_id,
                    candidate_key=key,
                    market_id=getattr(candidate, "market_id", None),
                    decision_ts=(
                        shadow_record.finished_at or shadow_record.started_at
                    ),
                    kickoff_utc=candidate.kickoff_utc.isoformat(),
                    task_id=shadow_record.task_id,
                    status=shadow_record.status.value,
                    effective_model=shadow_record.effective_model,
                    requested_model=shadow_record.requested_model,
                    fallback_used=bool(shadow_record.fallback_used),
                    fallback_layer=(
                        shadow_record.fallback_layer.value
                        if shadow_record.fallback_layer is not None
                        else None
                    ),
                    saturation_status=shadow_record.feature_snapshot_status,
                    p_raw=p_raw,
                    research_path=str(research_path),
                    quota_state=quota_state["state"],
                ),
            )
        except Exception as exc:  # noqa: BLE001
            budget_guard.setdefault("v1s_shadow_errors", []).append(
                {
                    "candidate_key": key,
                    "stage": "sample_log",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )


class CodexTraderApp:
    def __init__(
        self,
        *,
        config_path: str | Path = "config.toml",
        db_path: str | Path | None = None,
        reports_dir: str | Path = "reports",
        runs_dir: str | Path = "runs",
        public: Any | None = None,
        live_builder: Callable[[], Any] = build_live_gateway_from_env,
        operations_builder: Callable[[Any, int], Any] | None = None,
        approval_builder: Callable[[Any], Any] | None = None,
        wall_clock: Callable[[], datetime] | None = None,
    ):
        self.config = load_config(config_path)
        from .dbpaths import resolve_db_path

        resolved_db_path = resolve_db_path(db_path)
        self.storage = Storage.open(Path(resolved_db_path))
        self.storage.initialize(self.config.strategies)
        self.config_path = Path(config_path)
        self.db_path = Path(resolved_db_path)
        self.reports_dir = Path(reports_dir)
        self.runs_dir = Path(runs_dir)
        self._public: Any | None = public
        self._live: Any | None = None
        self._live_builder = live_builder
        self._operations_builder = operations_builder or _build_operations_service
        self._approval_builder = approval_builder or _build_approval_service
        self._approval: Any | None = None
        # Issue #57 R2: the candidate-scoped approval clock is injectable
        # so operator-facing status/approve/auto-execute enforce the
        # candidate's usable window against a deterministic wall clock in
        # tests while production reads the real one.
        self._wall_clock = wall_clock or (lambda: datetime.now(UTC))

    @property
    def public(self) -> PublicPolymarket:
        if self._public is None:
            self._public = PublicPolymarket(httpx.Client(timeout=20))
        return self._public

    @property
    def live(self) -> Any:
        if self._live is None:
            self._live = self._live_builder()
        return self._live

    def scan(self, *, hours: int) -> str:
        now = datetime.now(UTC)
        markets = self.public.scan(
            self.config.competitions.codes,
            starts_after=now,
            starts_before=now + timedelta(hours=hours),
        )
        # Record a heartbeat after the public API responded so the read-only
        # dashboard can surface "public API reachable" even when off-season
        # scans find zero eligible markets (no market_snapshot would be written).
        self._record_public_scan_heartbeat("scan", len(markets), now)
        for market in markets:
            self.storage.save_market_snapshot(market, now)
        return f"eligible markets: {len(markets)}"

    def daily_prepare(self, *, hours: int) -> str:
        result = prepare_daily_run(
            storage=self.storage,
            public=self.public,
            competition_codes=self.config.competitions.codes,
            runs_dir=self.runs_dir,
            hours=hours,
            now=datetime.now(UTC),
        )
        return (
            f"daily run prepared: {result.run_id} "
            f"candidates={result.candidates_markdown} "
            f"research_brief={result.research_brief}"
        )

    def daily_finalize(self, *, run_id: str) -> str:
        global_blocker = None
        # #415: post-retirement the production config keeps
        # strategy_v2.enabled=true (settlement of the existing V2
        # paper rows depends on it), so the finalize preflight must
        # be selected from the same lifecycle-aware generation gate
        # as sampling — otherwise a retired V2 with enabled=true
        # would wrongly take the paper-baseline preflight and raise
        # on the missing freeze context.
        v2_enabled = v2_sampling_enabled(self.config)
        try:
            if v2_enabled:
                # R9 (PR #118 P0-2): the dual-paper finalize's paper
                # baseline path never dereferences/builds the live
                # gateway — ExecutionService holds a paper-safe None;
                # missing/failed live credentials can never decide
                # whether the baseline Paper is produced.
                service = ExecutionService(
                    self.config, self.storage, self.public, None
                )
                # R8 (PR #118 P0-2): the dual-paper A/B baseline is a
                # PAPER-ONLY eligibility/sizing context — geo / remote
                # account / collateral / live risk / live fee can never
                # decide whether the baseline Paper is produced
                preflight = service.paper_baseline_preflight_strategy
            else:
                service = ExecutionService(
                    self.config,
                    self.storage,
                    self.public,
                    self.live,
                )
                preflight = service.preflight_strategy
        except Exception as exc:
            global_blocker = f"live preflight unavailable: {type(exc).__name__}"

            def preflight(strategy_id: str, now: datetime):
                _ = strategy_id, now
                raise RuntimeError("unavailable preflight callback")

        result = finalize_daily_run(
            storage=self.storage,
            config=self.config,
            runs_dir=self.runs_dir,
            run_id=run_id,
            now=self._wall_clock(),
            preflight_strategy=preflight,
            global_blocker=global_blocker,
        )
        recommendations = sum(
            candidate.decision == "recommend"
            for candidate in result.plan.candidates
        )
        return (
            f"daily plan finalized: {result.run_id} "
            f"recommendations={recommendations} plan={result.plan_markdown}"
        )

    def daily_recheck_prepare(self, *, run_id: str, hours_before: int) -> str:
        result = prepare_t2_run(
            self.storage,
            self.public,
            self.runs_dir,
            run_id,
            hours_before,
            datetime.now(UTC),
        )
        return (
            f"T2 recheck prepared: {result.run_id} "
            f"candidates={result.candidates_json} "
            f"research_brief={result.research_brief}"
        )

    def daily_recheck_finalize(self, *, run_id: str) -> str:
        global_blocker = None
        try:
            service = ExecutionService(
                self.config, self.storage, self.public, self.live
            )
            preflight = service.preflight_strategy
        except Exception as exc:
            global_blocker = f"live preflight unavailable: {type(exc).__name__}"

            def preflight(strategy_id: str, now: datetime):
                _ = strategy_id, now
                raise RuntimeError("unavailable preflight callback")

        result = finalize_t2_run(
            self.storage,
            self.config,
            self.runs_dir,
            run_id,
            datetime.now(UTC),
            preflight,
            global_blocker,
        )
        recommendations = sum(
            candidate.decision == "recommend" for candidate in result.plan.candidates
        )
        return (
            f"T2 plan finalized: {result.run_id} "
            f"recommendations={recommendations} plan={result.plan_markdown}"
        )

    def daily_execute(self, *, run_id: str, approved: bool) -> str:
        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise ValueError("invalid daily run ID")
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        summary = execute_t2_plan(
            self.runs_dir / run_id,
            approved=approved,
            execution_mode=self.config.trading.mode,
            now=datetime.now(UTC),
            execute_strategy=service.execute,
        )
        if summary.failed_strategy_id is not None:
            raise ExecutionRejected(
                f"T2 batch stopped after {len(summary.submitted)} submissions; "
                f"failed_strategy={summary.failed_strategy_id} "
                f"error_type={summary.error_type}"
            )
        return (
            f"T2 batch submitted={len(summary.submitted)} "
            f"remote_orders={','.join(summary.remote_order_ids)}"
        )

    def daily_run(
        self,
        *,
        workflow_id: str | None,
        source: str,
        hours: int,
        remote_writes_allowed: bool,
        market_id: str | None = None,
        claim_token: str | None = None,
    ) -> dict[str, Any]:
        workflow_source = WorkflowSource(source)
        if workflow_source is WorkflowSource.AUTOMATION:
            remote_writes_allowed = False
        service = self._operations_builder(self, hours)
        # Issue #57 R2/R3: the injectable operator wall clock keeps the
        # selection/reconcile decisions deterministic in tests while
        # defaulting to the real UTC now in production.
        now = self._wall_clock()
        background = workflow_source is WorkflowSource.AUTOMATION
        candidate_key = None
        # Issue #63 R4 review P0: for dispatcher-owned candidate work the
        # handoff claim token is validated BEFORE any service.resume() /
        # candidate workflow mutation. A stale worker replaying its
        # original command after a newer tick reclaimed the row must stop
        # here (claim_ownership_lost) — never resume, never research, and
        # never adopt the newer worker's running status.
        if (
            workflow_source is WorkflowSource.AUTOMATION
            and market_id is not None
        ):
            if not validate_t2_claim_token(
                service.operations,
                workflow_id=workflow_id,
                market_id=market_id,
                claim_token=claim_token,
            ):
                # Issue #198 observability: distinguish a worker that
                # LOST the token (tokenless rerun / reconstructed
                # command) from a worker whose ORIGINAL token was
                # superseded by a newer dispatcher reclaim. Both stay
                # fail-closed (#63 R4 semantics unchanged); only the
                # message becomes actionable.
                if claim_token is None:
                    blocker_code = "claim_token_missing"
                    blockers = [
                        "claim ownership lost before candidate resume: "
                        "--claim-token was not passed. Rerun the exact "
                        "command from the t2-dispatch claim (it embeds "
                        "--claim-token); never reconstruct the daily-run "
                        "command from the directive prompt alone"
                    ]
                else:
                    blocker_code = "claim_token_superseded"
                    blockers = [
                        "claim ownership lost before candidate resume: the "
                        "presented claim token no longer matches the "
                        "durable row's live claim — superseded by a newer "
                        "dispatcher tick, released by a requeue (lease "
                        "expiry or budget defer), or malformed. Stop; the "
                        "next fixed tick owns the recovery"
                    ]
                # Issue #197: classify the fence miss against the
                # authoritative durable row so the two m015 root causes
                # (orchestration token loss vs genuine ownership race)
                # are distinguishable in alerts, and the tokenless-
                # against-a-live-claim case carries the verified
                # read-only recovery recipe. Fence semantics unchanged.
                diagnosis = t2_fence_root_cause(
                    service.operations,
                    workflow_id=workflow_id,
                    market_id=market_id,
                    claim_token=claim_token,
                    now=now,
                )
                return {
                    "command": "daily-run",
                    "workflow_id": workflow_id,
                    "market_id": market_id,
                    "required_action": "none",
                    "session_action": "stop",
                    "continue_dispatch": False,
                    "session_reason": "claim_ownership_lost",
                    "blocker_code": blocker_code,
                    "blockers": blockers,
                    "fence_root_cause": diagnosis["fence_root_cause"],
                    "recovery": diagnosis["recovery"],
                    "remote_writes_allowed": False,
                }
        # Issue #198: lease heartbeat. The ownership pre-check above
        # passed, so this worker provably owns the live claim — renew
        # the dispatch lease (now + T2_DISPATCH_LEASE_MINUTES) so a long
        # multi-stage flow (research → rerun → auto-execute) cannot
        # outlive its lease and be rearmed to scheduled by
        # reconcile_t2_occurrences mid-flight. The renewal is a CAS
        # (status='running' AND claimed_at=token stamp) and is strictly
        # best-effort: any failure (token mismatch, reclaimed row, db
        # error) must NOT block the main flow — the worker simply
        # continues under its existing lease and the unchanged #127 R4
        # fence in daily-auto-execute still fail-closes on stale
        # ownership. Never weakens validate_t2_claim_token semantics.
        # Issue #198 review P3-2: renewal is scoped to the SAME
        # candidate-level gate as the ownership pre-check above
        # (source=automation + market) — the only shape whose token can
        # ever match a live running row. Non-candidate-level calls
        # (manual source, no market scope) never reach this point, so
        # they skip the guaranteed-miss CAS and its useless DB write.
        if (
            workflow_source is WorkflowSource.AUTOMATION
            and market_id is not None
            and claim_token is not None
        ):
            try:
                renew_t2_claim_lease(
                    service.operations,
                    workflow_id=workflow_id,
                    market_id=market_id,
                    claim_token=claim_token,
                    now=now,
                )
            except Exception:
                # Heartbeat failure is never fatal: proceed with the
                # pre-renewal lease state (identical to pre-#198
                # behavior).
                pass
        if market_id is not None:
            if workflow_id is None:
                raise ValueError("--market requires --workflow")
            candidate_key = service.candidate_key_for_market(workflow_id, market_id)
        # Issue #96 R3 P0-1: for k3-on workflows the reconcile→quarantine
        # receipt gate runs HERE — at the completion authority, BEFORE
        # service.resume() — and gates the EXACT workflow this occurrence
        # will resume, resolved with the SAME canonical selector as the
        # resume below (#57/#54 lifecycle/freshness semantics), never a
        # divergent latest_active fallback. For k3-on + prepared T24
        # evidence any gate failure is FATAL (fail closed): the error
        # propagates and resume never runs, so receipt-less research can
        # never be consumed downstream. k3-off workflows and the genuine
        # no-manifest/new-workflow case remain a no-op.
        from trader.k3_dispatch import k3_t24_enabled as _k3_enabled

        if _k3_enabled(self.config):
            gate_wf = workflow_id
            if gate_wf is None:
                if workflow_source is WorkflowSource.AUTOMATION:
                    _select_base = getattr(
                        service, "select_base_occurrence_workflow", None
                    )
                    gate_current = (
                        _select_base(now)
                        if callable(_select_base)
                        else service.operations.latest_active_workflow()
                    )
                else:
                    gate_current = service.operations.latest_active_workflow()
                gate_wf = gate_current.id if gate_current is not None else None
            if gate_wf is not None and (
                service.scan_batch_view(gate_wf, now=now) is not None
            ):
                # prepared T24 evidence exists: no swallow — a gate error
                # raises here and resume never happens (fail closed).

                def _gate_marker(candidate_key: str, stage: str) -> None:
                    # R3 P1-4: reconciled completions close the #54
                    # progress marker at the production daily-run path.
                    service.record_scan_research_marker(
                        gate_wf,
                        candidate_key=candidate_key,
                        stage=stage,
                        now=self._wall_clock(),
                    )

                self._k3_receipt_gate(
                    service, gate_wf, now=now, marker=_gate_marker
                )
        if workflow_id is not None:
            result = service.resume(
                workflow_id,
                now=now,
                candidate_key=candidate_key,
                background=background,
            )
        else:
            if workflow_source is WorkflowSource.AUTOMATION:
                # Issue #57 R3 (review 4943797761 blocker 1): for a base
                # automation occurrence with NO explicit workflow id,
                # lifecycle reconciliation runs BEFORE the reusable base
                # workflow is selected, so an eligible stale zombie can
                # never consume the whole scheduled base occurrence — this
                # one invocation both terminalizes obsolete rows and
                # continues with the correct fresh/live workflow (or
                # creates a new one below). Explicit-id occurrences keep
                # resume(background=True)'s own reconcile instead.
                select_base = getattr(
                    service, "select_base_occurrence_workflow", None
                )
                current = (
                    select_base(now)
                    if callable(select_base)
                    else service.operations.latest_active_workflow()
                )
            else:
                current = service.operations.latest_active_workflow()
            result = (
                service.resume(current.id, now=now, background=background)
                if current is not None
                else service.create(
                    source=workflow_source,
                    now=now,
                    background=background,
                )
            )
        if workflow_source is WorkflowSource.AUTOMATION and market_id is None:
            pending_directives = getattr(service, "pending_t2_directives", None)
            if callable(pending_directives):
                result = dataclasses.replace(
                    result,
                    automation_directives=pending_directives(now),
                )
        payload = self._operations_payload(
            result,
            now=now,
            remote_writes_allowed=remote_writes_allowed,
        )
        if (
            workflow_source is WorkflowSource.AUTOMATION
            and workflow_id is not None
            and market_id is not None
            and claim_token is not None
        ):
            # Issue #198 structural token relay: EVERY candidate-scoped
            # automation daily-run payload echoes the ORIGINAL claim
            # token (already validated above) plus the exact rerun
            # command embedding it, so a worker deep in the multi-stage
            # research → producer → rerun → auto-execute ladder never
            # has to reconstruct the command from memory or the
            # tokenless directive-prompt template (the m015/m022
            # regression path). Ownership still comes ONLY from the
            # token handed at t2-dispatch claim time — nothing here
            # re-derives it from the live row (#127 R3/R4 fence kept).
            payload["claim_token"] = claim_token
            payload["rerun_command"] = (
                "python trader.py daily-run "
                f"--workflow {workflow_id} --market {market_id} "
                "--source automation --read-only --hours 48 --json "
                f"--claim-token {claim_token}"
            )
        if (
            workflow_source is WorkflowSource.AUTOMATION
            and workflow_id is not None
            and market_id is not None
            and claim_token is not None
            and result.required_action == "approve_trade"
        ):
            # Issue #127 R3 review P0-4: the exact auto-execute command
            # handed to the Agent carries the ORIGINAL t2-dispatch claim
            # token of THIS worker — the tail never re-derives ownership
            # from the live row.
            payload["auto_execute_command"] = (
                "python trader.py daily-auto-execute "
                f"--workflow {workflow_id} --market {market_id} "
                f"--claim-token {claim_token} --json"
            )
        if workflow_source is WorkflowSource.AUTOMATION and market_id is None:
            # Issue #54: the base occurrence payload carries the
            # machine-readable scan_batch progress block (completed /
            # remaining / bounded next batch / blockers), derived purely
            # from durable checkpoint state, so the scan Agent — and any
            # post-mortem after a timeout — sees exactly where the long
            # research phase stands and never restarts it from scratch.
            scan_view = getattr(service, "scan_batch_view", None)
            view = (
                scan_view(result.workflow_id, now=now)
                if callable(scan_view)
                else None
            )
            if view is not None:
                payload["scan_batch"] = view.payload()
        if (
            workflow_source is WorkflowSource.AUTOMATION
            and market_id is not None
            and workflow_id is not None
        ):
            # Issue #55 R4 (review 4943390797): the candidate-scoped
            # dispatcher job output carries a machine-readable,
            # state-driven loop signal derived from the durable row the
            # dispatcher claimed. Only a clearly successful durable
            # outcome (completed / still-running research ladder) says
            # "continue"; a retry-later requeue, terminal failed, or
            # fail-closed missed says "stop", so the production Agent
            # ends this dispatcher session instead of re-invoking
            # t2-dispatch and burning the bounded claim budget on the
            # same transient failure within minutes.
            # Issue #63 P1-2: the signal now also carries an explicit
            # terminal reason — a terminal candidate (NO_TRADE completed /
            # missed / deterministic failed) STOPS the session instead of
            # rerunning through the batch-level wait_t2 view.
            # Issue #63 P2-1 (R1 review P0-2/P0-3): heavy-research
            # budget gate, encoded in code — NOT natural-language
            # arithmetic. When the NEXT step is a heavy research write
            # (research_t24 / research_t2) and the remaining tick
            # budget cannot fit one heavy research step
            # (HEAVY_RESEARCH_MIN_SECONDS = 720s of the 900s cron
            # budget), the Agent must NOT start it: the occurrence is
            # durably requeued (lease released, claim_count preserved)
            # and the session stops — the next fixed 15-minute tick
            # reclaims it and resumes from the durable research
            # checkpoint.
            budget = t2_tick_budget(
                service.operations,
                workflow_id=workflow_id,
                market_id=market_id,
                now=now,
            )
            if budget is not None:
                elapsed, remaining, claim_run_id, claim_stamp = budget
                # Issue #63 R3 review P0: ownership comes ONLY from the
                # token handed to this worker at t2-dispatch claim time
                # (carried by the candidate command). A stale worker
                # replaying its ORIGINAL command after a newer reclaim
                # presents the OLD token; if the live row now holds a
                # different claim, the CAS below must miss — never
                # rediscover and adopt the new worker's identity here.
                if claim_token is not None:
                    token_parts = claim_token.split(":", 1)
                    if len(token_parts) != 2:
                        raise ValueError("malformed --claim-token")
                    claim_run_id, claim_stamp = token_parts
                payload["tick_elapsed_seconds"] = elapsed
                payload["tick_budget_remaining_seconds"] = remaining
                heavy_next = getattr(result, "required_action", None) in (
                    HEAVY_RESEARCH_REQUIRED_ACTIONS
                )
                # R2 review P1-2: the start threshold includes explicit
                # post-research finalize/checkpoint headroom — starting a
                # heavy step must leave room to write the checkpoint,
                # rerun finalize/report, and durably defer/terminalize
                # before the 900s hard kill.
                if (
                    heavy_next
                    and remaining
                    < HEAVY_RESEARCH_MIN_SECONDS
                    + HEAVY_RESEARCH_FINALIZE_RESERVE_SECONDS
                ):
                    deferred = requeue_budget_deferred_t2_occurrence(
                        service.operations,
                        workflow_id=workflow_id,
                        market_id=market_id,
                        now=now,
                        run_id=claim_run_id,
                        claimed_at=claim_stamp,
                    )
                    if deferred is not None:
                        # Review P2 (#198): the defer above RELEASED this
                        # worker's claim lease, so the echoed claim token
                        # is expired from this instant — a blind rerun of
                        # the earlier rerun_command would be correctly
                        # fenced (claim_token_superseded). Never hand the
                        # worker a runnable command on this path: null the
                        # rerun_command and state the recovery explicitly
                        # (the next fixed tick reclaims the row).
                        payload["session_action"] = "stop"
                        payload["continue_dispatch"] = False
                        payload["session_reason"] = "budget_deferred"
                        payload["rerun_command"] = None
                        payload["blockers"] = [
                            "budget deferred: the occurrence was durably "
                            "requeued and this worker's claim lease was "
                            "released — the echoed claim_token is already "
                            "expired. Do NOT rerun any command; the next "
                            "fixed 15-minute dispatcher tick reclaims "
                            "the occurrence and resumes from the durable "
                            "research checkpoint"
                        ]
                        return payload
                    # R2 review P0-1: ownership CAS missed (a newer
                    # worker reclaimed the row after our lease expired).
                    # Do NOT report budget_deferred as if this worker
                    # performed it — fall through and derive the
                    # authoritative outcome from the durable row.
            action, session_reason = t2_occurrence_outcome(
                service.operations,
                workflow_id=workflow_id,
                market_id=market_id,
            )
            payload["session_action"] = action
            payload["continue_dispatch"] = action == "continue"
            payload["session_reason"] = session_reason
        return payload

    def daily_status(self, *, workflow_id: str | None) -> dict[str, Any]:
        service = self._operations_builder(self, 48)
        if workflow_id is None:
            current = service.operations.latest_active_workflow()
            if current is None:
                raise LookupError("no active operations workflow")
            workflow_id = current.id
        now = self._wall_clock()
        result = service.status(workflow_id, now=now)
        return self._operations_payload(
            result, now=now, remote_writes_allowed=False
        )

    def scan_progress(self, *, workflow_id: str | None) -> dict[str, Any]:
        """Issue #54: read-only base-scan research progress projection.

        Never advances the workflow and never touches a remote service:
        reports the durable T-24 checkpoint state of one workflow — how
        many candidates have completed research, how many remain inside
        their usable window, the bounded next occurrence batch, and the
        workflow-level blocker — so a timed-out or failed scan leaves a
        machine-readable trail instead of a silent multi-slot gap.
        Mirrors the ``scan_batch`` block of ``daily-run --source
        automation --json`` without running the stage machine.
        """

        service = self._operations_builder(self, 48)
        if workflow_id is None:
            # Issue #54 R2 (review 4943983201 blocker 1): the default
            # owner is the same canonical unfinished-base selector the
            # no-workflow base occurrence uses, so a post-mortem can
            # never land on an unrelated newer workflow (e.g. a fresh
            # interactive run) while the checkpointed automation base
            # still owns durable unfinished T-24 research.
            select_base = getattr(
                service.operations,
                "latest_automation_pre_t2_workflow",
                None,
            )
            current = (
                select_base()
                if callable(select_base)
                else service.operations.latest_active_workflow()
            )
            if current is None:
                current = service.operations.latest_active_workflow()
            if current is None:
                raise LookupError("no active operations workflow")
            workflow_id = current.id
        run = service.operations.load_workflow(workflow_id)
        view = service.scan_batch_view(workflow_id, now=self._wall_clock())
        if view is None:
            raise LookupError("workflow has no prepared T24 manifest")
        # Issue #54 R3 (review 4945041512, blocker 2): combine the durable
        # Agent-boundary markers with the file-backed checkpoints so a
        # post-mortem after a hard gateway kill reports not only
        # completed / remaining but also WHICH candidate/stage was in
        # flight at the kill point (the marker's most recent un-superseded
        # 'started' candidate).
        in_flight = service.scan_in_flight(
            workflow_id, now=self._wall_clock()
        )
        return {
            "command": "scan-progress",
            "remote_writes_allowed": False,
            "workflow_status": run.status.value,
            "pending_action": run.pending_action,
            "last_error": run.last_error,
            "in_flight": in_flight[-1] if in_flight else None,
            "in_flight_keys": [entry["candidate_key"] for entry in in_flight],
            **view.payload(),
        }

    def _k3_receipt_gate(
        self,
        service: Any,
        workflow_id: str,
        *,
        now: Any,
        marker: Any = None,
    ) -> dict[str, Any]:
        """Issue #96 R2 P0-1: the deterministic reconcile→quarantine
        receipt gate, shared by k3-dispatch AND daily-run pre-resume.

        Runs the SAME authority sequence the k3-dispatch batch runner
        uses: (1) reconcile dangling SPAWNED rows for every manifest
        candidate (R1 P0-3), then (2) quarantine any authoritative
        research artifact without a fully-valid K3 delegation receipt
        (R1 P0-2). Centralizing it here means the routing invariant is
        enforced at the completion authority (daily-run resume) rather
        than depending on a later k3-dispatch invocation to clean up
        parent direct research.

        Tolerant by design for daily-run: workflows without a prepared
        T24 manifest return empty lists (nothing to gate).
        """
        from trader.k3_dispatch import (
            candidate_has_valid_delegation_receipt,
            dangling_spawned_tasks,
            k3_t24_enabled,
            quarantine_unauthorized_artifact,
            reconcile_terminal_accounting,
            task_recovery_used,
        )

        if not k3_t24_enabled(self.config):
            return {"reconciled": [], "quarantined": [], "marker_repaired": []}

        view = service.scan_batch_view(workflow_id, now=now)
        if view is None:
            return {"reconciled": [], "quarantined": [], "marker_repaired": []}

        from trader.operations_models import WorkflowStage as _Stage

        prepared = service._latest_attempt(  # noqa: SLF001
            workflow_id, _Stage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            return {"reconciled": [], "quarantined": [], "marker_repaired": []}
        from trader.daily import DailyManifest

        manifest = DailyManifest.model_validate(
            json.loads(
                Path(str(prepared.output["candidates_json"])).read_text(
                    encoding="utf-8"
                )
            )
        )
        by_key = {c.candidate_key: c for c in manifest.candidates}

        run_id = view.manifest_run_id
        research_dir = view.research_dir

        # R1 P0-3: reconcile dangling SPAWNED rows for EVERY manifest
        # candidate (including already-promoted ones that left
        # batch_keys) BEFORE quarantine/batch selection — a dangling
        # SPAWNED row means the artifact may be a legitimate specialist
        # promote whose terminal accounting crashed, NOT parent direct
        # research; reconciling first prevents mis-quarantine.
        reconciled: list[dict[str, Any]] = []
        for key, spawned_row in sorted(
            dangling_spawned_tasks(run_id=run_id, runs_dir=self.runs_dir).items()
        ):
            candidate = by_key.get(key)
            if candidate is None:
                continue
            # Issue #287: config-driven metadata model ref.
            from trader.delegation import resolve_k3_model_ref

            record = reconcile_terminal_accounting(
                model_ref=resolve_k3_model_ref(self.config),
                run_id=run_id,
                workflow_id=workflow_id,
                candidate=candidate,
                research_dir=research_dir,
                runs_dir=self.runs_dir,
                now=now,
                marker=marker,
                research_contract=(
                    "v2" if self.config.strategy_v2.enabled else "v1"
                ),
            )
            if record is not None:
                reconciled.append(
                    {
                        "candidate_key": key,
                        "task_id": spawned_row.task_id,
                        "status": record.status.value,
                        "effective_model": record.effective_model,
                        # R2-P1-BLOCKER: a reconciled authoritative-only
                        # recovery must be machine-visible in the gate
                        # output — same any-attempt semantics.
                        "artifact_recovery_used": task_recovery_used(
                            runs_dir=self.runs_dir,
                            run_id=run_id,
                            task_id=spawned_row.task_id,
                        ),
                    }
                )

        # R4 P1 (review 5020558019): marker repair must be independent
        # of "dangling SPAWNED". A crash between the durable terminal
        # receipt and the #54 completed marker leaves the candidate
        # observably in flight forever (any non-SPAWNED terminal row
        # removes it from dangling_spawned_tasks). For EVERY manifest
        # candidate with a fully-valid receipt, idempotently ensure
        # the completed marker exists (no-op when already closed or
        # never opened).
        marker_repaired: list[dict[str, Any]] = []
        if marker is not None and hasattr(
            service, "ensure_scan_completed_marker"
        ):
            for key in sorted(by_key):
                if not candidate_has_valid_delegation_receipt(
                    run_id=run_id,
                    candidate_key=key,
                    runs_dir=self.runs_dir,
                    research_dir=research_dir,
                    workflow_id=workflow_id,
                ):
                    continue
                if service.ensure_scan_completed_marker(
                    workflow_id,
                    candidate_key=key,
                    now=self._wall_clock(),
                ):
                    marker_repaired.append({"candidate_key": key})

        # R1 P0-2: routing invariant enforced at the authoritative
        # completion path — any manifest candidate whose authoritative
        # research file exists WITHOUT a fully-valid K3 receipt is
        # parent direct research: quarantine the artifact so it can
        # never count as a completed_key, and leave the candidate
        # pending for the specialist path.
        quarantined: list[dict[str, Any]] = []
        for key in view.completed_keys:
            if candidate_has_valid_delegation_receipt(
                run_id=run_id,
                candidate_key=key,
                runs_dir=self.runs_dir,
                research_dir=research_dir,
                workflow_id=workflow_id,
            ):
                continue
            destination = quarantine_unauthorized_artifact(
                research_dir, key
            )
            quarantined.append(
                {
                    "candidate_key": key,
                    "quarantined_to": str(destination) if destination else None,
                    "reason": "no_valid_k3_delegation_receipt",
                }
            )
        return {
            "reconciled": reconciled,
            "quarantined": quarantined,
            "marker_repaired": marker_repaired,
        }

    # ------------------------------------------------------------------
    # Issue #487: spawn-bridge arming (agent-exec environments only)
    # ------------------------------------------------------------------

    def _spawn_bridge_root(self, run_id: str):
        """Issue #487: queue root for this run's spawn bridge."""
        return Path(str(self.runs_dir)) / run_id / "spawn-bridge"

    def _arm_spawn_bridge(self, run_id: str):
        """Arm K3_SPAWN_BRIDGE_ROOT when running under the gateway agent
        exec marker. Returns the arming descriptor (for the dispatch
        summary) or None when the CLI transport stays active.

        Fail-closed direction: an exec environment NEVER silently
        falls back to the CLI transport (the gateway would reject the
        nested spawn anyway and the delegation would burn a
        failed_provider row)."""
        import os as _os

        exec_env = _os.environ.get("OPENCLAW_SHELL", "") == "exec"
        if not exec_env:
            return None
        root = Path(str(self.runs_dir)) / run_id / "spawn-bridge"
        root.mkdir(parents=True, exist_ok=True)
        _os.environ["K3_SPAWN_BRIDGE_ROOT"] = str(root)
        return {"root": str(root), "transport": "bridge", "reason": "agent-exec"}


    def k3_dispatch(
        self,
        *,
        workflow_id: str | None,
        budget_seconds: int,
        run_started_at_epoch: float | None = None,
        whole_run_budget_seconds: int | None = None,
        candidate_key: str | None = None,
        v1s_only: bool = False,
    ) -> dict[str, Any]:
        """Issue #96: deterministically run the k3-on T-24 delegation
        batch for one workflow. This is the structural replacement for
        the prompt-instructed specialist spawn in scan-12h.md: the
        cron session invokes this command instead of researching the
        candidates itself; every batch_keys candidate goes through a
        polymarket-specialist spawn with durable ledger accounting.
        k3-off workflows are refused (legacy prompt path unchanged).

        Issue #121: ``candidate_key`` narrows the dispatch to exactly
        ONE manifest candidate — the sanctioned single-candidate
        catch-up producer for the T-2 dispatcher's
        ``required_action=research_t24`` branch. The dispatcher session
        must never write ``research/<candidate>.json`` directly (such
        writes are quarantined by the #112/#114 routing validator); it
        calls this entry instead, which routes through the SAME
        ``delegate_t24_candidate()`` envelope/staging/validate/promote
        lifecycle as the batch path — no duplicated producer logic.
        Producer failure/timeout/budget leaves the candidate pending
        for the next occurrence; a candidate that is already completed
        is a no-op."""

        from trader.k3_dispatch import (
            T24_DELEGATION_PHASE,
            budget_allows_new_delegation,
            delegate_t24_candidate,
            k3_t24_enabled,
            task_recovery_used,
            whole_run_budget_remaining,
        )

        if not k3_t24_enabled(self.config):
            raise ValueError(
                "k3-dispatch requires k3_specialists.enabled=true and "
                "t24_research=true (k3-off scans use the legacy path)"
            )
        service = self._operations_builder(self, 48)
        now = self._wall_clock()
        wf = workflow_id
        if wf is None:
            # Same canonical unfinished-base selector as scan-progress
            # (#54 R2): the default owner is never an unrelated newer
            # workflow while the checkpointed automation base still owns
            # unfinished T-24 research.
            select_base = getattr(
                service.operations,
                "latest_automation_pre_t2_workflow",
                None,
            )
            if callable(select_base):
                # #190: canonical selector takes no freshness filter
                # (#54 R2 semantics) — never pass `now` (signature is
                # `updated_after`, mismatch raised TypeError on every
                # no-workflow-id k3_dispatch occurrence).
                current = select_base()
            else:
                current = service.operations.latest_active_workflow()
            if current is None:
                raise LookupError("no active workflow with T-24 research")
            wf = current.id
        view = service.scan_batch_view(wf, now=now)
        if view is None:
            raise LookupError(
                f"workflow {wf} has no prepared T24 manifest"
            )
        # Load the manifest through the same authority as
        # scan_batch_view (the prepared attempt's candidates_json), not
        # by guessing the run-dir layout.
        from trader.operations_models import WorkflowStage as _Stage

        prepared = service._latest_attempt(  # noqa: SLF001
            wf, _Stage.SCANNED, "prepare_t24"
        )
        if prepared is None or prepared.output is None:
            raise LookupError(
                f"workflow {wf} has no prepared T24 manifest"
            )
        from trader.daily import DailyManifest

        manifest = DailyManifest.model_validate(
            json.loads(
                Path(str(prepared.output["candidates_json"])).read_text(
                    encoding="utf-8"
                )
            )
        )
        by_key = {c.candidate_key: c for c in manifest.candidates}

        run_id = view.manifest_run_id
        research_dir = view.research_dir

        # Issue #487: arm the attributed spawn-bridge transport when
        # this dispatch runs inside a gateway agent-exec environment
        # (nested gateway-agent CLI spawns are rejected there since
        # gateway 2026.10.7). The orchestrating cron session drains
        # the queue with its native sessions_spawn tool while this
        # command runs; interactive shells keep the CLI transport.
        bridge_armed = self._arm_spawn_bridge(run_id)

        def _marker(candidate_key: str, stage: str) -> None:
            # R1 P1-6: #54 hard-kill observability preserved inside the
            # deterministic runner (started before spawn, completed
            # only after promote + durable receipt). R3 P1-4: defined
            # BEFORE the receipt gate so reconciled completions close
            # the marker in the production k3-dispatch path too.
            service.record_scan_research_marker(
                wf,
                candidate_key=candidate_key,
                stage=stage,
                now=self._wall_clock(),
            )

        gate = self._k3_receipt_gate(
            service, wf, now=now, marker=_marker
        )
        reconciled = gate["reconciled"]
        quarantined = gate["quarantined"]
        marker_repaired = gate.get("marker_repaired", [])

        # Refresh the batch view after quarantine + reconciliation so
        # the dispatch batch reflects the true pending set.
        view = service.scan_batch_view(wf, now=now)
        if view is None:
            raise LookupError(
                f"workflow {wf} has no prepared T24 manifest"
            )

        # Issue #292: effective budget anchor. Batch mode keeps the
        # #116 run-start anchor unchanged; single-candidate catch-up
        # mode re-anchors at THIS dispatch invocation (each catch-up
        # gets its own independent 1800s window) so a delegation hours
        # after workflow creation is no longer mathematically
        # impossible. Missing anchor (either path) → None → fail closed.
        from trader.k3_dispatch import budget_anchor_epoch_for_dispatch

        budget_anchor_epoch, budget_anchor_kind = (
            budget_anchor_epoch_for_dispatch(
                candidate_key=candidate_key,
                run_started_at_epoch=run_started_at_epoch,
                dispatch_started_epoch=now.timestamp(),
            )
        )

        # Issue #121: single-candidate catch-up mode — the sanctioned
        # producer entry for the T-2 dispatcher's research_t24 branch.
        # Binds (workflow, manifest run) + candidate_key exactly like
        # the batch path; unknown keys fail closed.
        if candidate_key is not None:
            if candidate_key not in by_key:
                raise LookupError(
                    f"candidate {candidate_key!r} not in the prepared "
                    f"T24 manifest of workflow {wf}"
                )
            # Issue #121 R1 P0 (review 5059860755): decide by REAL
            # checkpoint state, never by batch membership —
            # ``view.batch_keys`` is only the bounded unfinished
            # occurrence batch (first SCAN_RESEARCH_BATCH_LIMIT of
            # ``remaining_keys``), so a deferred candidate can still
            # miss the T-24 batch and be in ``remaining_keys`` but NOT
            # in ``batch_keys``. Treating "not in batch_keys" as
            # already_completed never converges for the 9th/10th
            # still-missing candidate (the exact #121 incident).
            if candidate_key in view.completed_keys:
                # already completed (receipt + artifact): no-op, never
                # re-research a checkpointed candidate.
                return {
                    "command": "k3-dispatch",
                    "workflow_id": wf,
                    "manifest_run_id": run_id,
                    "candidate_key": candidate_key,
                    "batch_keys": [candidate_key],
                    "already_completed": True,
                    "budget_guard": {
                        "run_started_at_epoch": run_started_at_epoch,
                        "budget_anchor": budget_anchor_kind,
                        "budget_anchor_epoch": budget_anchor_epoch,
                        "whole_run_budget_seconds": (
                            whole_run_budget_seconds
                            if whole_run_budget_seconds is not None
                            else 1800
                        ),
                        "stopped_reason": None,
                        "stopped_at_candidate": None,
                        "remaining_seconds_at_stop": None,
                    },
                    "quarantined": quarantined,
                    "reconciled": reconciled,
                    "marker_repaired": marker_repaired,
                    "results": [],
                    "remote_writes_allowed": False,
                }
            if candidate_key in view.malformed_keys:
                # fail closed: a malformed prior artifact means
                # investigate, never silently re-research it.
                raise ValueError(
                    f"candidate {candidate_key!r} has malformed prior "
                    "T-24 research — fail closed (investigate the "
                    "artifact; single-candidate dispatch never re-does "
                    "a malformed candidate)"
                )
            if candidate_key in view.window_closed_keys:
                # fail closed: past the kickoff-relative usable window
                # (kickoff − 60s), the expired semantics apply — no spawn.
                raise ValueError(
                    f"candidate {candidate_key!r} T-24 usable window is "
                    "closed (kickoff − 60s passed) — expired semantics, "
                    "no single-candidate dispatch"
                )
            if candidate_key not in view.remaining_keys:
                raise LookupError(
                    f"candidate {candidate_key!r} is not in an "
                    "unfinished T-24 state of workflow "
                    f"{wf} — refusing to dispatch"
                )
            # Sanctioned catch-up override (#121): the candidate is in
            # ``remaining_keys`` with its usable window still open, so
            # single-candidate dispatch is allowed EVEN IF it is not in
            # the current bounded ``batch_keys`` (e.g. the 9th/10th
            # still-missing candidate). The base batch limit and the
            # batch dispatch's ``view.batch_keys`` semantics are
            # unchanged; this single key still goes through the same
            # manifest binding, usable window, budget, and
            # receipt/provenance/schema guards below.
            batch_keys = [candidate_key]
            # Issue #158 P1 review item: compute the deadline-pressure
            # diagnostic on the SAME basis as the batch path so the
            # capacity_prediction schema is identical for single-
            # candidate catch-up dispatches; the expansion itself is
            # NOT applied here (candidate_key pins exactly one key).
            from trader.k3_dispatch import t24_deadline_pressure_limit

            pressure = t24_deadline_pressure_limit(
                remaining_keys=view.remaining_keys,
                candidates_by_key=by_key,
                now=now,
                base_limit=view.batch_limit,
            )
        else:
            batch_keys = list(view.batch_keys)
            # Issue #158 P1: deadline-pressure batch expansion — when
            # the deadline-critical (tier-0) prefix of the ranked
            # remaining set exceeds the base batch limit, raise the
            # limit so those candidates are serviced in the CURRENT
            # slot instead of silently rolling past their T-24 SLA.
            # Purely deterministic (same ranked prefix); the #116/#117
            # per-candidate budget guard below still stops new
            # delegations fail-safely when the run budget runs out.
            from trader.k3_dispatch import t24_deadline_pressure_limit

            pressure = t24_deadline_pressure_limit(
                remaining_keys=view.remaining_keys,
                candidates_by_key=by_key,
                now=now,
                base_limit=view.batch_limit,
            )
            if pressure["expanded"]:
                batch_keys = list(
                    view.remaining_keys[: pressure["batch_limit"]]
                )

        # Issue #158 P1: capacity prediction BEFORE dispatch —
        # deterministic dense-cohort overload diagnostic emitted
        # before any spawn (never discovered on the next scan).
        from trader.k3_dispatch import (
            T24_DISPATCH_MAX_CONCURRENCY,
            predict_t24_capacity,
            t24_capacity_estimate,
        )

        per_delegation_seconds, latency_source = t24_capacity_estimate(
            self.runs_dir, run_id
        )
        capacity_prediction = predict_t24_capacity(
            pending_count=len(batch_keys),
            per_delegation_seconds=per_delegation_seconds,
            remaining_seconds=whole_run_budget_remaining(
                run_started_at_epoch=budget_anchor_epoch,
                now_epoch=self._wall_clock().timestamp(),
                whole_run_budget_seconds=whole_run_budget_seconds,
            ),
            # Issue #158 P2: the serviceability model mirrors the
            # bounded-concurrency dispatch timeline (waves of at most
            # T24_DISPATCH_MAX_CONCURRENCY parallel delegations).
            max_concurrent_delegations=T24_DISPATCH_MAX_CONCURRENCY,
        )
        capacity_prediction["latency_source"] = latency_source
        capacity_prediction["batch_expansion"] = pressure
        if capacity_prediction["overload"]:
            serviceable = capacity_prediction["serviceable_estimate"]
            capacity_prediction["expected_deferred_keys"] = list(
                batch_keys[serviceable:]
            )

        results: list[dict[str, Any]] = []

        def _wall_remaining() -> float | None:
            return whole_run_budget_remaining(
                run_started_at_epoch=budget_anchor_epoch,
                now_epoch=self._wall_clock().timestamp(),
                whole_run_budget_seconds=whole_run_budget_seconds,
            )

        def _budget_probe() -> float | None:
            """Issue #116 R1: live whole-run remaining-budget probe —
            consumed right before EVERY real spawn inside the delegate
            lifecycle (attempt-1 and the semantic retry), so clamping
            always sees post-previous-candidate truth.

            Issue #158 P2: the probe stays WALL-anchored. Parallel
            in-flight delegations share wall-clock time (their windows
            overlap, they do not add), and each spawn window is
            individually clamped so timeout + grace + finalize fits
            the whole-run remaining budget; the in-flight RESERVATION
            applies at admission (below), never inside the clamp —
            subtracting it here would double-count parallel time."""
            return _wall_remaining()

        budget_guard: dict[str, Any] = {
            "run_started_at_epoch": run_started_at_epoch,
            # Issue #292 observability: which anchor produced the
            # budget window (run_start vs this dispatch invocation).
            "budget_anchor": budget_anchor_kind,
            "budget_anchor_epoch": budget_anchor_epoch,
            "whole_run_budget_seconds": (
                whole_run_budget_seconds
                if whole_run_budget_seconds is not None
                else 1800
            ),
            # Issue #158 P2: bounded-concurrency dispatch audit fields.
            "max_inflight_delegations": T24_DISPATCH_MAX_CONCURRENCY,
            "stopped_reason": None,
            "stopped_at_candidate": None,
            "remaining_seconds_at_stop": None,
            "inflight_reserve_seconds_at_stop": None,
        }

        # ── Issue #158 P2: bounded-concurrency T-24 dispatch ────────
        #
        # Concurrency model (hard cap T24_DISPATCH_MAX_CONCURRENCY = 2,
        # user ruling 2026-09; raising it requires a new ruling — K3
        # quota + budget semantics):
        #
        # * ADMISSION is single-threaded and stays on the dispatcher
        #   (main) thread: candidates are admitted strictly in the
        #   deterministic ranked batch order (deadline tier-0 prefix
        #   first), at most 2 in flight (spawned -> completed).
        #
        # * BUDGET RESERVATION (fail-closed, zero relaxation): before
        #   admitting a NEW delegation the guard checks
        #   wall_remaining - Σ(in-flight remaining estimates) against
        #   the shared #116/#117 floor (360s). In-flight delegations
        #   run in parallel on the wall clock, so the reservation is
        #   per-delegation remaining window (decaying as wall time
        #   advances) — NOT a 2× serial sum. A missing anchor (None)
        #   still refuses every spawn. A finishing/failed delegation
        #   releases its reservation, which may re-admit later
        #   candidates in the same occurrence.
        #
        # * RACE SAFETY:
        #   - ledger/quarantine-event JSONL appends are serialized by a
        #     process-local lock (trader.delegation, #158 P2);
        #   - the validate→atomic-promote critical section is
        #     serialized by a shared promote_lock, so the authoritative
        #     research path keeps a single-writer promote authority
        #     (#112/#114 semantics unchanged: no valid receipt -> the
        #     gate still quarantines);
        #   - spawn sidecars/staging/final/quarantine artifacts are
        #     per-(task, attempt, dispatch-id) scoped — disjoint paths;
        #   - scan-note markers (SQLite) are FUNNELED to the
        #     dispatcher thread via a queue (the sqlite connection is
        #     not safe for cross-thread use); worker marker calls block
        #     until the dispatcher drains, so marker ordering stays
        #     single-threaded and deterministic.
        #
        # * FAILURE ISOLATION: one in-flight delegation failing (any
        #   terminal bucket) never touches the other in-flight
        #   delegation; its ledger rows are task-scoped, and its
        #   reservation release is the ONLY budget interaction.
        import concurrent.futures
        import queue as _queue
        import threading as _threading

        from trader.k3_dispatch import (
            T24_MARKER_DRAIN_TIMEOUT_SECONDS,
            T24InflightRegistry,
            concurrency_adjusted_remaining,
        )

        inflight = T24InflightRegistry(per_delegation_seconds)
        promote_lock = _threading.Lock()
        marker_requests: _queue.Queue = _queue.Queue()

        def _queued_marker(candidate_key: str, stage: str) -> None:
            """Worker-thread marker shim: enqueue and wait until the
            dispatcher (main) thread executes the real marker. Keeps
            every SQLite write on the dispatcher thread — no
            cross-thread sqlite connection use, no interleaved audit
            rows.

            #158 P2 review P1-2: the wait is BOUNDED. If the
            dispatcher thread crashed (batch-key LookupError, marker
            failure, KeyboardInterrupt) it can never drain the queue,
            and an unbounded wait would hang the worker inside the
            pool's ``shutdown(wait=True)`` — a dispatcher-thread
            exception would then deadlock the whole command. On
            timeout the marker is abandoned, the audit gap is
            recorded in the budget-guard diagnostics, and the worker
            returns so the pool can shut down."""
            done = _threading.Event()
            marker_requests.put((candidate_key, stage, done))
            if not done.wait(T24_MARKER_DRAIN_TIMEOUT_SECONDS):
                budget_guard.setdefault(
                    "marker_drain_timeouts", []
                ).append(
                    {
                        "candidate_key": candidate_key,
                        "stage": stage,
                        "waited_seconds": T24_MARKER_DRAIN_TIMEOUT_SECONDS,
                    }
                )

        def _drain_markers() -> None:
            first_exc: BaseException | None = None
            while True:
                try:
                    ck, stage, done = marker_requests.get_nowait()
                except _queue.Empty:
                    if first_exc is not None:
                        raise first_exc
                    return
                try:
                    _marker(ck, stage)
                except BaseException as exc:  # noqa: BLE001
                    # #158 P2 review P1-2: a marker failure must not
                    # strand the OTHER queued markers — drain the
                    # whole queue (every waiter is released) and
                    # re-raise the first failure afterwards so the
                    # dispatcher error path keeps its original
                    # semantics.
                    if first_exc is None:
                        first_exc = exc
                finally:
                    done.set()

        def _t24_feature_snapshot_provider(candidate, at):
            # #126 Phase D: lazy per-candidate warehouse access for the
            # FootballFeatureSnapshotV1 build+persist. Live-DB
            # protection comes from FootballWarehouse.open()'s
            # guard_live_football_db for every caller (no test-mode
            # branch here); a missing/empty
            # warehouse resolves fail-closed inside the builder
            # ("build_failed:*"), never raising past the delegation.
            def _provider():
                from trader.football.research_wiring import (
                    build_candidate_feature_snapshot,
                )
                from trader.football.warehouse import FootballWarehouse

                warehouse = FootballWarehouse.open()
                try:
                    return build_candidate_feature_snapshot(
                        warehouse, candidate, now=at
                    )
                finally:
                    warehouse.close()

            return _provider

        def _t24_lesson_context_provider(
            candidate, at, lesson_id_whitelist=None
        ):
            # #253: lazy per-candidate lesson retrieval from the #215
            # registry. Fail-open by construction inside
            # retrieve_lesson_context (missing registry / tampered log /
            # zero injectable lessons → status "unavailable", no lesson
            # block); the delegation is never blocked.
            #
            # #420 V1L: ``lesson_id_whitelist`` narrows retrieval to the
            # user-approved hypothesis carriers (L003+L006) for the
            # shadow arm only — None keeps live semantics.
            #
            # #302 PR-D3 / #308 review (P3-2): ``scene`` is
            # deliberately NOT derived here — the current T-24 market
            # metadata snapshot carries no scene field yet, so
            # production retrieval is league-only by design (宁可宽
            # 检索也不臆造 scene, #302 设计裁定). Once the candidate /
            # market metadata exposes a derivable scene (e.g. a
            # rotation-week / derby classification on the feature
            # snapshot), pass it through here to activate the
            # exact-match narrowing in retrieve_lesson_context; the
            # parameter is tested and ready, not speculative.
            def _provider():
                from trader.lessons.injection import retrieve_lesson_context
                from trader.lessons.registry import DEFAULT_REGISTRY_ROOT

                return retrieve_lesson_context(
                    DEFAULT_REGISTRY_ROOT,
                    league=candidate.competition,
                    now=at.isoformat() if hasattr(at, "isoformat") else None,
                    lesson_id_whitelist=lesson_id_whitelist,
                )

            return _provider

        records_by_key: dict[str, object] = {}
        v1l_shadow_results: list[dict[str, Any]] = []
        v1s_shadow_results: list[dict[str, Any]] = []
        worker_error: BaseException | None = None

        # Issue #287: config-driven metadata model ref (envelope
        # model_ref + ledger requested_model). Metadata ONLY — never
        # a spawn model parameter; the executed model is decided by
        # the OpenClaw agent config.
        from trader.delegation import resolve_k3_model_ref
        from trader.k3_route_proof import K3_FAMILY_MODEL_REFS

        k3_metadata_model_ref = resolve_k3_model_ref(self.config)

        # Issue #545 A: whole-run budget reserved for the v1s shadow
        # phase, computed ONCE per dispatch (the ledger-p95 latency is
        # stable within a run). Zero when the shadow arm is disabled.
        _v1s_reserve_cache: list[float | None] = []

        def _v1s_budget_reserve() -> float:
            if _v1s_reserve_cache:
                return _v1s_reserve_cache[0]
            vcfg = getattr(self.config, "v1s_shadow", None)
            if vcfg is None or not vcfg.enabled:
                _v1s_reserve_cache.append(0.0)
                return 0.0
            from trader.k3_dispatch import (
                V1S_SHADOW_BUDGET_RESERVE_DELEGATIONS,
                t24_capacity_estimate,
            )
            per_delegation, _src = t24_capacity_estimate(
                self.runs_dir, run_id
            )
            reserve = max(
                1,
                int(V1S_SHADOW_BUDGET_RESERVE_DELEGATIONS),
            ) * float(per_delegation)
            # 2026-11-25 hotfix: the naive 3 x p95 sizing OVERSHOOTS the
            # whole-run budget itself (1800s cron window vs 3780s reserve
            # -> the main gate went negative at the first candidate and
            # the 08:00 round did 0 spawns). Clamp the reserve to a
            # bounded fraction of the CURRENT wall remaining so the
            # main arm always keeps the majority share: the shadow arm
            # gets its guarantee only within what the run can actually
            # spare.
            wall = _wall_remaining()
            if wall is not None:
                cap = V1S_RESERVE_MAX_FRACTION * float(wall)
                reserve = min(reserve, max(0.0, cap))
            _v1s_reserve_cache.append(reserve)
            return reserve

        def _delegate_worker(key: str, candidate):
            live_record = delegate_t24_candidate(
                model_ref=k3_metadata_model_ref,
                run_id=run_id,
                workflow_id=wf,
                candidate=candidate,
                research_dir=research_dir,
                runs_dir=self.runs_dir,
                time_budget_seconds=budget_seconds,
                now=now,
                marker=_queued_marker,
                budget_probe=_budget_probe,
                promote_lock=promote_lock,
                # R2 (PR #118 P0-2): with the v2 generation enabled the
                # T-24 delegation dispatches the market-blind v2
                # envelope; default OFF keeps the v1 envelope.
                research_contract=(
                    "v2" if self.config.strategy_v2.enabled else "v1"
                ),
                # #126 Phase D: default-OFF feature-snapshot wiring into
                # the research input. The provider opens the football
                # warehouse lazily, per candidate, and is itself
                # fail-closed — a build failure degrades the delegation
                # (no feature block) and never blocks it.
                feature_snapshot_provider=(
                    _t24_feature_snapshot_provider(candidate, now)
                    if getattr(
                        self.config.strategy_v2,
                        "feature_snapshot_in_research",
                        False,
                    )
                    else None
                ),
                # #253: default-OFF lesson-context wiring (V2 research
                # experience loop). Same fail-open provider pattern as
                # the feature snapshot.
                lesson_context_provider=(
                    # #551 PR-3: live V1 T-24 research prompt lesson
                    # gate. Layered: the master switch must be ON and
                    # the live v1.1.1 pipeline running (strategy_v2
                    # disabled — the retired V2 envelope path is
                    # skipped entirely) before any provider attaches.
                    _t24_lesson_context_provider(candidate, now)
                    if (
                        getattr(
                            self.config,
                            "domain_insight_injection",
                            False,
                        )
                        and not self.config.strategy_v2.enabled
                    )
                    else None
                ),
            )
            # #420 V1L (review P1-1/P1-2): the shadow delegation is
            # NOT dispatched inside the live worker. Live workers stay
            # behavior-identical to the v1.1.1 baseline; the shadow arm
            # runs in a dedicated sequential phase AFTER the whole live
            # batch settles (see _dispatch_v1l_shadow_phase), so it can
            # never consume live wall budget (cohort-selection
            # pollution) nor propagate an exception into the live loop.
            return live_record

        # Issue #548: standalone v1s slot (--v1s-only). The main-arm
        # batch is skipped entirely (its whole-run window belongs to the
        # shadow arm today), leaving every pending candidate to the v1s
        # phase below with the FULL budget anchor of this invocation.
        # The shared delegate lifecycle, budget floors, receipt/identity
        # gates and promote contract are unchanged — this only changes
        # WHO consumes the window, never any guard.
        pending_keys = [] if v1s_only else list(batch_keys)
        futures: dict[concurrent.futures.Future, str] = {}
        stopped = False
        try:
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=T24_DISPATCH_MAX_CONCURRENCY,
                thread_name_prefix="t24-dispatch",
            ) as pool:
                while (
                    (pending_keys and not stopped and worker_error is None)
                    or futures
                ):
                    _drain_markers()
                    # reap completed delegations (release reservations
                    # BEFORE collecting results so the admission pass below
                    # sees post-completion truth)
                    for fut in [f for f in futures if f.done()]:
                        key = futures.pop(fut)
                        inflight.release(key)
                        exc = fut.exception()
                        if exc is not None:
                            if worker_error is None:
                                worker_error = exc
                            continue
                        records_by_key[key] = fut.result()
                    if not pending_keys or stopped or worker_error is not None:
                        if futures:
                            concurrent.futures.wait(
                                list(futures), timeout=0.05
                            )
                        continue
                    # admission pass — single-threaded, ranked order,
                    # bounded by T24_DISPATCH_MAX_CONCURRENCY in flight
                    while (
                        pending_keys
                        and len(futures) < T24_DISPATCH_MAX_CONCURRENCY
                        and not stopped
                        and worker_error is None
                    ):
                        key = pending_keys[0]
                        # Issue #116/#117 budget guard, #158 P2 concurrency
                        # form: wall remaining MINUS the in-flight
                        # reservation must still clear the shared 360s
                        # floor (or the anchor is missing -> fail closed).
                        wall = _wall_remaining()
                        reserved = inflight.reserved_remaining_seconds(
                            now_epoch=self._wall_clock().timestamp()
                        )
                        # Issue #545 A: reserve a bounded budget for the
                        # v1s shadow arm BEFORE the main batch admits new
                        # delegations, so main-arm timeout overruns cannot
                        # starve the shadow phase (2026-11-24: 4 timeouts
                        # burned the whole-run budget, v1s got 0 spawns).
                        # The reserve = N x ledger-p95 per-delegation
                        # latency, computed once per dispatch; the v1s
                        # phase consumes it AFTER the main loop, and any
                        # unused remainder simply remains wall budget.
                        # Fail-closed is NOT relaxed: the main gate treats
                        # reserved seconds as spoken for while the shadow
                        # arm is enabled.
                        v1s_reserve = _v1s_budget_reserve()
                        remaining = concurrency_adjusted_remaining(
                            wall, reserved + v1s_reserve
                        )
                        if not budget_allows_new_delegation(remaining):
                            budget_guard["stopped_reason"] = (
                                "budget_unavailable_fail_closed"
                                if remaining is None
                                else "remaining_below_threshold"
                            )
                            budget_guard["stopped_at_candidate"] = key
                            budget_guard["remaining_seconds_at_stop"] = remaining
                            budget_guard[
                                "inflight_reserve_seconds_at_stop"
                            ] = reserved
                            stopped = True
                            break
                        candidate = by_key.get(key)
                        if candidate is None:
                            raise LookupError(
                                f"batch key {key} missing from manifest"
                            )
                        inflight.register(
                            key, started_epoch=self._wall_clock().timestamp()
                        )
                        fut = pool.submit(_delegate_worker, key, candidate)
                        futures[fut] = key
                        pending_keys.pop(0)
                    if futures:
                        concurrent.futures.wait(list(futures), timeout=0.05)
        finally:
            # #158 P2 review P1-2: dispatcher-thread teardown backstop.
            # ANY dispatcher exception escaping the dispatch loop
            # (batch-key LookupError, marker failure re-raised by
            # _drain_markers, KeyboardInterrupt) must release every
            # queued marker waiter before the pool's shutdown(wait=True)
            # blocks on workers still running. Best effort: workers
            # admitted after this drain are covered by the bounded
            # marker wait above and never hang.
            try:
                _drain_markers()
            except BaseException:  # noqa: BLE001
                pass
        _drain_markers()
        if worker_error is not None:
            # surface the first worker exception after cleanup — the
            # serial loop raised in place; ordering of the durable
            # side effects (ledger rows, artifacts) is unchanged
            raise worker_error

        # #420 V1L: dedicated shadow phase — strictly post-live,
        # sequential, independently budget-guarded, exception-isolated
        # (review P1-1/P1-2). Runs only for candidates whose LIVE
        # delegation already settled in records_by_key.
        v1l_cfg = getattr(self.config, "v1l_shadow", None)
        if v1l_cfg is not None and v1l_cfg.enabled:
            _v1l_shadow_phase(
                enabled=True,
                delegate=delegate_t24_candidate,
                model_ref=k3_metadata_model_ref,
                run_id=run_id,
                workflow_id=wf,
                ordered_keys=[
                    k for k in batch_keys if k in records_by_key
                ],
                records_by_key=records_by_key,
                by_key=by_key,
                live_research_dir=research_dir,
                shadow_research_dir=(
                    Path(research_dir).parent
                    / f"{Path(research_dir).name}-v1l-shadow"
                ),
                runs_dir=self.runs_dir,
                time_budget_seconds=budget_seconds,
                now=now,
                budget_probe=_budget_probe,
                promote_lock=promote_lock,
                wall_remaining=_wall_remaining,
                budget_allows=budget_allows_new_delegation,
                budget_guard=budget_guard,
                results_out=v1l_shadow_results,
                feature_snapshot_provider_factory=lambda cand: (
                    _t24_feature_snapshot_provider(cand, now)
                    if getattr(
                        self.config.strategy_v2,
                        "feature_snapshot_in_research",
                        False,
                    )
                    else None
                ),
                lesson_context_provider_factory=lambda cand: (
                    _t24_lesson_context_provider(
                        cand,
                        now,
                        lesson_id_whitelist=tuple(v1l_cfg.lesson_whitelist),
                    )
                ),
                lesson_id_whitelist=tuple(v1l_cfg.lesson_whitelist),
            )

        # #427 V1S: saturated-PIT shadow arm — post-live, post-V1L,
        # same isolation contract (sequential, budget-guarded,
        # exception-isolated; prediction-only). The live loop and the
        # V1L frozen-research sharing above are untouched.
        v1s_cfg = getattr(self.config, "v1s_shadow", None)
        # #551 PR-3: the V1S shadow-arm lesson gate — master switch ON
        # AND the v1s arm-level flag ON (layered: the arm keeps its
        # #427 PIT-saturation single variable unless BOTH flags go
        # ON together; the arm stays BLIND otherwise, which is the
        # control side of the dual-arm contrast).
        v1s_lessons = (
            getattr(self.config, "domain_insight_injection", False)
            and v1s_cfg is not None
            and getattr(v1s_cfg, "domain_insight_injection", False)
        )
        if v1s_cfg is not None and v1s_cfg.enabled:
            _v1s_shadow_phase(
                enabled=True,
                delegate=delegate_t24_candidate,
                # #434 P2: the V1S arm may pin its producer model
                # directly (production pins GLM — kimi is quota-dead,
                # so the daily 403 probe is pure waste). The three
                # state gate stays as the backstop: a genuine GLM
                # provider death still closes the day as NO_RUN.
                model_ref=(
                    v1s_cfg.model_ref or k3_metadata_model_ref
                ),
                run_id=run_id,
                workflow_id=wf,
                ordered_keys=[
                    k for k in batch_keys if k in records_by_key
                ],
                by_key=by_key,
                live_research_dir=research_dir,
                shadow_research_dir=(
                    Path(research_dir).parent
                    / f"{Path(research_dir).name}-v1s-shadow"
                ),
                runs_dir=self.runs_dir,
                time_budget_seconds=budget_seconds,
                now=now,
                budget_probe=_budget_probe,
                promote_lock=promote_lock,
                wall_remaining=_wall_remaining,
                budget_allows=budget_allows_new_delegation,
                budget_guard=budget_guard,
                results_out=v1s_shadow_results,
                # #551 PR-3: lesson wiring factory ONLY when the layered
                # gate is ON; None keeps the historical BLIND shadow.
                lesson_context_provider_factory=(
                    (lambda cand: _t24_lesson_context_provider(cand, now))
                    if v1s_lessons
                    else None
                ),
            )

        def _result_row(key: str, record) -> dict[str, Any]:
            return {
                "candidate_key": key,
                "task_id": record.task_id,
                "phase": T24_DELEGATION_PHASE,
                "status": record.status.value,
                "requested_model": record.requested_model,
                "effective_model": record.effective_model,
                "fallback_used": record.fallback_used,
                "fallback_layer": (
                    record.fallback_layer.value
                    if record.fallback_layer is not None
                    else None
                ),
                "fallback_reason": (
                    record.fallback_reason.value
                    if record.fallback_reason is not None
                    else None
                ),
                # Issue #112 R3 (triage Decision 1): proven-route
                # classification for canary acceptance. A delegated
                # occurrence is operationally acceptable when its
                # producer route is a K3 primary success OR a proven
                # native provider fallback (quota etc.); the
                # K3-effective cohort (#90) is measured separately
                # from the operational delegation sample.
                "route_proven": (
                    "k3_primary"
                    if (
                        record.status.value == "completed_valid"
                        and record.effective_model
                        in K3_FAMILY_MODEL_REFS
                        and not record.fallback_used
                    )
                    else "native_fallback"
                    if (
                        record.status.value == "completed_valid"
                        and record.fallback_used
                        and record.fallback_layer is not None
                        and record.fallback_layer.value
                        == "native_provider"
                    )
                    else "unproven"
                ),
                "validation_result": record.validation_result,
                # #99 machine-readable recovery provenance (NOT a
                # terminal status): ANY-ATTEMPT task-level semantics
                # (R2-P1-BLOCKER) — canary acceptance asserts
                # artifact_recovery_used == 0 before #90 resumes.
                "artifact_recovery_used": task_recovery_used(
                    runs_dir=self.runs_dir,
                    run_id=run_id,
                    task_id=record.task_id,
                ),
            }

        # deterministic result order: ranked batch order (tier-0 first),
        # independent of completion order on the parallel timeline
        results = [
            _result_row(key, records_by_key[key])
            for key in batch_keys
            if key in records_by_key
        ]
        return {
            "command": "k3-dispatch",
            "workflow_id": wf,
            "manifest_run_id": run_id,
            "candidate_key": candidate_key,
            "batch_keys": batch_keys,
            "budget_guard": budget_guard,
            "capacity_prediction": capacity_prediction,
            "quarantined": quarantined,
            "reconciled": reconciled,
            "marker_repaired": marker_repaired,
            "results": results,
            "spawn_bridge": bridge_armed,
            "v1l_shadow": {
                "enabled": bool(
                    getattr(
                        getattr(self.config, "v1l_shadow", None),
                        "enabled",
                        False,
                    )
                ),
                "delegations": v1l_shadow_results,
            },
            "v1s_shadow": {
                "enabled": bool(
                    getattr(
                        getattr(self.config, "v1s_shadow", None),
                        "enabled",
                        False,
                    )
                ),
                "delegations": v1s_shadow_results,
            },
            "remote_writes_allowed": False,
        }

    def k3_bridge(self, *, run_id: str | None) -> dict[str, Any]:
        """Issue #487: list pending spawn-bridge requests.

        The orchestrating cron session (the attributed run that owns
        the gateway sessions_spawn tool) runs this in a loop while its
        k3-dispatch exec child is blocked on the queue: every pending
        request is drained through the native sessions_spawn tool and
        answered by writing response.json next to the request."""
        from trader.spawn_proxy import list_pending_bridge_requests

        root = (
            self._spawn_bridge_root(run_id)
            if run_id
            else _bridge_root_from_env_or_none()
        )
        pending = list_pending_bridge_requests(root) if root else []
        return {
            "command": "k3-bridge",
            "run_id": run_id,
            "root": str(root) if root else None,
            "pending": pending,
        }

    def scan_note(
        self,
        *,
        workflow_id: str,
        candidate_key: str,
        stage: str,
    ) -> dict[str, Any]:
        """Issue #54 R3: record one durable local-only research-progress
        marker (candidate_started / candidate_completed) at the Agent /
        repo boundary. Append-only audit row keyed by workflow / manifest
        run / candidate; never advances the workflow, never creates
        scheduling state, never touches a remote service."""

        service = self._operations_builder(self, 48)
        # Issue #96: when K3 T-24 routing is enabled, a `completed`
        # marker is only valid with a matching COMPLETED_VALID
        # delegation receipt — parent-session direct research is not a
        # success path. Fail closed (routing invariant violation)
        # instead of letting the cron GLM silently complete candidates.
        from trader.k3_dispatch import (
            candidate_has_valid_delegation_receipt,
            k3_t24_enabled,
        )

        if stage == "completed" and k3_t24_enabled(self.config):
            view = service.scan_batch_view(workflow_id, now=self._wall_clock())
            if view is not None and not candidate_has_valid_delegation_receipt(
                run_id=view.manifest_run_id,
                candidate_key=candidate_key,
                runs_dir=self.runs_dir,
                research_dir=view.research_dir,
                workflow_id=workflow_id,
            ):
                raise ValueError(
                    "k3-on routing invariant: refusing completed marker "
                    f"for {candidate_key} without a COMPLETED_VALID "
                    "delegation receipt (issue #96)"
                )
        payload = service.record_scan_research_marker(
            workflow_id,
            candidate_key=candidate_key,
            stage=stage,
            now=self._wall_clock(),
        )
        return {
            "command": "scan-note",
            "remote_writes_allowed": False,
            **payload,
        }

    def daily_approve(
        self,
        *,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
    ) -> dict[str, Any]:
        service = self._operations_builder(self, 48)
        # Issue #53 R3: manual approval uses the same candidate-scoped
        # approval status as automatic execution. The strategy is resolved
        # to its candidate from this workflow's own completed stage
        # evidence (never parsed from the strategy-id string) and fails
        # closed when it cannot be uniquely bound.
        try:
            candidate_key = service.candidate_key_for_strategy(
                workflow_id, strategy_id
            )
        except (LookupError, ValueError) as exc:
            raise SafeOperatorError(
                "strategy_not_bound_to_candidate",
                "strategy is not uniquely bound to a workflow candidate",
            ) from exc
        workflow = service.status(
            workflow_id, candidate_key=candidate_key, now=self._wall_clock()
        )
        if workflow.required_action != "approve_trade":
            raise SafeOperatorError(
                "workflow_not_awaiting_approval",
                "workflow is not awaiting trade approval",
            )
        context = _validated_approval_context(workflow)
        if context is None or context[0] != strategy_id:
            raise SafeOperatorError(
                "approval_snapshot_unavailable",
                "prepared approval snapshot is unavailable",
            )
        stable_preflight_at = context[1]
        approval = self._approval_service()
        rebuilt = approval.prepare_snapshot(
            workflow_id,
            strategy_id,
            datetime.now(UTC),
            preflight_at=stable_preflight_at,
        )
        if not hmac.compare_digest(fingerprint, rebuilt.fingerprint):
            raise SafeOperatorError(
                "approval_snapshot_changed", "approval snapshot changed"
            )
        remote = approval.approve_and_execute(
            workflow_id,
            strategy_id,
            fingerprint,
            phrase,
            datetime.now(UTC),
        )
        return {
            "workflow_id": workflow_id,
            "strategy_id": strategy_id,
            "approval_fingerprint": fingerprint,
            "status": str(remote.status),
            "remote_order_id": str(remote.order_id),
            "remote_writes_allowed": True,
        }

    def daily_auto_execute(
        self,
        *,
        workflow_id: str,
        market_id: str,
        claim_token: str | None = None,
    ) -> dict[str, Any]:
        service = self._operations_builder(self, 48)
        candidate_key = service.candidate_key_for_market(workflow_id, market_id)
        operations_storage = OperationsStorage(self.storage)
        # Issue #127 R3 review P0-4: the auto-execute tail inherits the
        # ORIGINAL T-2 claim token from the candidate command. When a
        # durable T-2 occurrence exists for this workflow/market, the
        # token is validated HERE — before any service mutation, before
        # AutoExecutionService.execute(), and therefore before any
        # remote write. A stale worker replaying its old token after a
        # newer dispatcher tick reclaimed the row stops with
        # claim_ownership_lost and performs zero remote mutation.
        tail_directive = _t2_tail_directive(service, workflow_id, candidate_key)
        tokenless_tail_allowed = (
            claim_token is None
            and t2_tail_allows_tokenless_finalize(
                operations_storage,
                workflow_id=workflow_id,
                market_id=market_id,
            )
        )
        if tail_directive is not None and not (
            tokenless_tail_allowed
            or validate_t2_claim_token(
                operations_storage,
                workflow_id=workflow_id,
                market_id=market_id,
                claim_token=claim_token,
            )
        ):
            # Issue #198 observability: the fence stays fail-closed, but
            # the blocker is now distinguishable and actionable. A
            # tokenless call against a durable owned tail means the
            # worker dropped/never carried the ORIGINAL handoff token
            # (the m015/m022 regression): tell it exactly where the
            # tokened command lives. A presented-but-invalid token means
            # a newer dispatcher tick reclaimed the row: stop, recovery
            # belongs to the next fixed tick.
            durable_run_id = automation_run_id(tail_directive)
            if claim_token is None:
                blocker_code = "claim_token_missing"
                blockers = [
                    "claim ownership lost before auto execution: "
                    "--claim-token was not passed but durable T-2 "
                    f"occurrence {durable_run_id} owns this tail. Rerun "
                    "the candidate-scoped daily-run command from the "
                    "t2-dispatch claim (its payload echoes claim_token / "
                    "rerun_command / auto_execute_command); never "
                    "reconstruct daily-auto-execute without the token"
                ]
            else:
                blocker_code = "claim_token_superseded"
                blockers = [
                    "claim ownership lost before auto execution: the "
                    "presented claim token no longer matches durable "
                    f"occurrence {durable_run_id} — superseded by a newer "
                    "dispatcher tick, released by a requeue (lease expiry "
                    "or budget defer), or malformed. Stop; the next "
                    "fixed tick owns the recovery"
                ]
            # Issue #197: same root-cause classification + read-only
            # recovery recipe as the daily-run fence — fence stays
            # fail-closed, only the blocker payload becomes
            # self-healable for cron operators / AI triage.
            diagnosis = t2_fence_root_cause(
                operations_storage,
                workflow_id=workflow_id,
                market_id=market_id,
                claim_token=claim_token,
                now=self._wall_clock(),
            )
            return {
                "workflow_id": workflow_id,
                "market_id": market_id,
                "candidate_key": candidate_key,
                "status": "no_action",
                "required_action": "none",
                "blocker_code": blocker_code,
                "blockers": blockers,
                "fence_root_cause": diagnosis["fence_root_cause"],
                "recovery": diagnosis["recovery"],
                "remote_writes_allowed": False,
                "session_action": "stop",
                "continue_dispatch": False,
                "session_reason": "claim_ownership_lost",
            }
        # R3 review P0-4: the finalize CAS binds against the claim stamp
        # carried by THIS worker's original token — never a stamp
        # re-read from the live row.
        expected_claimed_at = None
        if claim_token and ":" in claim_token:
            expected_claimed_at = claim_token.split(":", 1)[1]

        def _finalize_tail(
            outcome: Literal[
                "completed",
                "failed",
                "requeue_retryable",
                "requeue_cooperative",
            ],
            finding: dict[str, Any],
        ) -> str | None:
            # R3 review P0-5: single tail finalizer — every exit path of
            # daily-auto-execute funnels through here so the durable row
            # always ends in a deterministic state (never "session stop
            # while the row is still running").
            if tail_directive is None:
                return None
            return finalize_auto_execute_t2_tail(
                operations_storage,
                run_id=automation_run_id(tail_directive),
                directive=tail_directive,
                outcome=outcome,
                finding=finding,
                now=self._wall_clock(),
                expected_claimed_at=expected_claimed_at,
            )

        # Issue #127 R4 review P0-7: the config-disabled exit now runs
        # INSIDE the tail-owner scope. If THIS call owns the exact T-2
        # tail, config-disabled is an explicit no-submit policy terminal
        # (failed) — the running row must never survive on lease-timeout
        # reconcile alone.
        if (
            self.config.trading.mode is not ExecutionMode.AUTO
            or not self.config.auto_trading.enabled
        ):
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "none",
                    "blockers": ["automatic trading is disabled"],
                    "auto_execute_terminal": "no_submit_policy",
                    "auto_decision_status": AutoDecisionStatus.DISABLED.value,
                    "config_disabled": True,
                },
            )
            return {
                "workflow_id": workflow_id,
                "market_id": market_id,
                "status": AutoDecisionStatus.DISABLED.value,
                "required_action": "none",
                "blockers": ["automatic trading is disabled"],
                "remote_writes_allowed": False,
                # Issue #55 R4: dispatcher loop signal - a disabled auto
                # path is not a clearly successful terminal outcome.
                "session_action": "stop",
                "continue_dispatch": False,
                "session_reason": "auto_trading_disabled",
            }

        # R4 review P0-7: every pre-execute exit below (not-at-gate,
        # snapshot-missing, any pre-execute validation exception) runs
        # inside the tail-owner scope — a call that owns the exact T-2
        # tail always leaves a deterministic durable state.
        try:
            workflow = service.status(
                workflow_id, candidate_key=candidate_key, now=self._wall_clock()
            )
            if workflow.required_action != "approve_trade":
                # R5 review P0-8: map the off-gate state semantically —
                # never a blanket completed. A non-terminal required
                # action (research_t2 / research_t24 / wait_t2 /
                # investigate) hands the SAME owned occurrence back to
                # the dispatcher authority via cooperative requeue
                # (claim-stamp fenced, lease released, failure_count
                # preserved, no retry gate); only a genuinely terminal
                # `none` may become completed; anything else is an
                # explicit fail-closed terminal with evidence.
                if workflow.required_action in NON_TERMINAL_T2_REQUIRED_ACTIONS:
                    _finalize_tail(
                        "requeue_cooperative",
                        {
                            "workflow_id": workflow_id,
                            "candidate_key": candidate_key,
                            "market_id": market_id,
                            "required_action": workflow.required_action,
                            "persisted_workflow_status": workflow.status.value,
                            "workflow_stage": workflow.stage.value,
                            "auto_execute_terminal": "cooperative_requeue",
                        },
                    )
                elif workflow.required_action == "none":
                    _finalize_tail(
                        "completed",
                        {
                            "workflow_id": workflow_id,
                            "candidate_key": candidate_key,
                            "market_id": market_id,
                            "required_action": "none",
                            "persisted_workflow_status": workflow.status.value,
                            "workflow_stage": workflow.stage.value,
                            "auto_execute_terminal": "not_at_approval_gate",
                        },
                    )
                else:
                    _finalize_tail(
                        "failed",
                        {
                            "workflow_id": workflow_id,
                            "candidate_key": candidate_key,
                            "market_id": market_id,
                            "required_action": workflow.required_action,
                            "persisted_workflow_status": workflow.status.value,
                            "workflow_stage": workflow.stage.value,
                            "blockers": list(workflow.blockers),
                            "auto_execute_terminal": "not_at_approval_gate_fail_closed",
                        },
                    )
                return {
                    "workflow_id": workflow_id,
                    "market_id": market_id,
                    "candidate_key": candidate_key,
                    "status": "no_action",
                    "required_action": workflow.required_action,
                    "blockers": list(workflow.blockers),
                    "remote_writes_allowed": False,
                    # Issue #55 R4: dispatcher loop signal - not at the
                    # approval gate is not a successful approval-auto
                    # decision; conservatively stop the session.
                    "session_action": "stop",
                    "continue_dispatch": False,
                    "session_reason": "not_at_approval_gate",
                }
            context = _validated_approval_context(workflow)
            if context is None:
                raise SafeOperatorError(
                    "auto_snapshot_unavailable",
                    "automatic execution snapshot is unavailable",
                )
        except SafeOperatorError:
            # R4 review P0-7: snapshot missing is a deterministic
            # fail-closed terminal — never a running-tail zombie.
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "blockers": ["automatic execution snapshot is unavailable"],
                    "auto_execute_terminal": "auto_snapshot_unavailable",
                },
            )
            raise
        except Exception as exc:
            # R4 review P0-7: any other pre-execute validation failure
            # is likewise fail-closed terminal for the owned tail.
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "blockers": ["auto-execute pre-execute validation failure"],
                    "auto_execute_terminal": "pre_execute_fail_closed",
                    "last_error": type(exc).__name__,
                },
            )
            raise
        strategy_id, preflight_at = context
        approval = self._approval_service()
        automatic = AutoExecutionService(
            self.config,
            self.storage,
            operations_storage,
            approval,
        )
        # Issue #127 review P0-3: daily-auto-execute owns the durable T-2
        # occurrence's TAIL. daily-run leaves the auto-enabled approval
        # gate as a non-terminal ``running`` row; this lane terminalizes
        # it on the exact occurrence (claim-stamp CAS via
        # finalize_auto_execute_t2_tail):
        #   * success                    -> completed
        #   * deterministic rejection    -> failed (terminal, no halt)
        #   * PreSubmissionFailure       -> retryable requeue (scheduled,
        #     #55 backoff/failure_count; next dispatcher tick reclaims)
        #   * RemoteSubmissionUnknown /
        #     RemoteConfirmedLocalFailure -> failed (fail closed; the
        #       Account Trust Gate is already open)
        try:
            result = automatic.execute(
                workflow_id,
                strategy_id,
                preflight_at=preflight_at,
                now=self._wall_clock(),
            )
        except PreSubmissionFailure as exc:
            _finalize_tail(
                "requeue_retryable",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "persisted_workflow_status": workflow.status.value,
                    "workflow_stage": workflow.stage.value,
                    "blockers": ["auto-execute pre-submission failure"],
                    "auto_execute_pre_submit_retry": True,
                    "retry_later": True,
                    "claim_released": True,
                    "last_error": type(exc).__name__,
                },
            )
            raise
        except ExecutionRejected:
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "persisted_workflow_status": workflow.status.value,
                    "workflow_stage": workflow.stage.value,
                    "blockers": ["auto-execute deterministic rejection"],
                    "auto_execute_terminal": "execution_rejected",
                },
            )
            raise
        except (
            RemoteSubmissionUnknown,
            RemoteConfirmedLocalFailure,
        ):
            # Fail closed: the system halt is already open (the exception
            # propagates after AutoExecutionService's upsert). The durable
            # occurrence must NOT be silently retried while the Account
            # Trust Gate is unresolved.
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "persisted_workflow_status": workflow.status.value,
                    "workflow_stage": workflow.stage.value,
                    "blockers": ["auto-execute remote side-effect failure"],
                    "auto_execute_terminal": "account_trust_gate_fail_closed",
                },
            )
            raise
        except Exception as exc:
            # Issue #127 R3 review P0-5: the tail's outcome table is
            # TOTAL — an unclassified exception must also leave a
            # deterministic durable state instead of stranding a
            # `running` lease zombie for lease-timeout reconcile.
            # Fail closed terminally; AutoExecutionService's own
            # fail-closed rules already opened the manual
            # auto_execution_halted gate for remote-unknown shapes.
            _finalize_tail(
                "failed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "approve_trade",
                    "persisted_workflow_status": workflow.status.value,
                    "workflow_stage": workflow.stage.value,
                    "blockers": ["auto-execute unclassified failure"],
                    "auto_execute_terminal": "unclassified_fail_closed",
                    "last_error": type(exc).__name__,
                },
            )
            raise
        decision = result.decision
        payload: dict[str, Any] = {
            "workflow_id": workflow_id,
            "market_id": market_id,
            "candidate_key": candidate_key,
            "strategy_id": strategy_id,
            "status": decision.status.value,
            "required_action": (
                "approve_trade"
                if decision.status is AutoDecisionStatus.MANUAL_REVIEW
                else "none"
            ),
            "blockers": list(decision.reasons),
            "policy": _json_value(decision),
            "remote_order_id": result.remote_order_id,
            "remote_status": result.remote_status,
            "remote_writes_allowed": result.remote_order_id is not None,
        }
        if decision.status is AutoDecisionStatus.MANUAL_REVIEW:
            payload["approval_snapshot"] = _json_value(result.snapshot)
            payload["approval_fingerprint"] = result.snapshot.fingerprint
        if result.remote_order_id is not None:
            try:
                payload["sync"] = self.sync()
            except Exception as exc:
                now = datetime.now(UTC)
                operations_storage.upsert_diagnostic(
                    code="auto_execution_halted",
                    severity=DiagnosticSeverity.CRITICAL,
                    scope_type="system",
                    scope_id="auto-trading",
                    approval_required=True,
                    evidence={
                        "workflow_id": workflow_id,
                        "strategy_id": strategy_id,
                        "remote_order_id": result.remote_order_id,
                        "error_type": type(exc).__name__,
                    },
                    recommendation=(
                        "The order was submitted but post-submit synchronization "
                        "failed. Inspect the exact remote order and explicitly "
                        "resolve the automatic halt before another attempt."
                    ),
                    now=now,
                )
                self.storage.record_audit(
                    "auto_execution_sync_failed",
                    {
                        "workflow_id": workflow_id,
                        "strategy_id": strategy_id,
                        "remote_order_id": result.remote_order_id,
                        "error_type": type(exc).__name__,
                    },
                    now,
                )
                payload["status"] = "submitted_unverified"
                payload["required_action"] = "diagnose_auto_halt"
                payload["blockers"] = [
                    "automatic post-submit synchronization failed"
                ]
        # Issue #127 review P0-3 / R3 review P0-5: the tail outcome
        # table is TOTAL. Every return of daily-auto-execute leaves the
        # durable T-2 row in a deterministic state:
        #   * clean remote submission           -> completed
        #   * manual_review policy outcome      -> completed (the auto
        #     lane is done; the exact snapshot is displayed for the
        #     human `批准当前策略` lane, which never touches this row)
        #   * disabled / rejected / halted      -> failed (explicit
        #     no-submit policy terminal; no silent retry)
        #   * typed failures                    -> see the except blocks
        #     above (requeue_retryable / failed fail-closed)
        if result.remote_order_id is not None:
            _finalize_tail(
                "completed",
                {
                    "workflow_id": workflow_id,
                    "candidate_key": candidate_key,
                    "market_id": market_id,
                    "required_action": "none",
                    "persisted_workflow_status": workflow.status.value,
                    "workflow_stage": workflow.stage.value,
                    "auto_execute_terminal": "submitted",
                    "remote_order_id": result.remote_order_id,
                    "remote_status": result.remote_status,
                },
            )
        elif tail_directive is not None:
            decision_status = decision.status
            if decision_status is AutoDecisionStatus.MANUAL_REVIEW:
                _finalize_tail(
                    "completed",
                    {
                        "workflow_id": workflow_id,
                        "candidate_key": candidate_key,
                        "market_id": market_id,
                        "required_action": "approve_trade",
                        "persisted_workflow_status": workflow.status.value,
                        "workflow_stage": workflow.stage.value,
                        "auto_execute_terminal": "manual_review",
                        "approval_fingerprint": result.snapshot.fingerprint,
                    },
                )
            else:
                # DISABLED / REJECTED / HALTED — explicit no-submit
                # policy terminal; never a retryable zombie.
                _finalize_tail(
                    "failed",
                    {
                        "workflow_id": workflow_id,
                        "candidate_key": candidate_key,
                        "market_id": market_id,
                        "required_action": "none",
                        "persisted_workflow_status": workflow.status.value,
                        "workflow_stage": workflow.stage.value,
                        "blockers": list(decision.reasons),
                        "auto_execute_terminal": "no_submit_policy",
                        "auto_decision_status": decision.status.value,
                    },
                )
        # Issue #63 P1-2 (R2 review 4967585970): the candidate-scoped
        # terminal contract now applies here too. A clean
        # submitted-and-synchronized execution is a TERMINAL outcome for
        # the CURRENT candidate — the session STOPS with an explicit
        # reason and any due sibling belongs to the next fixed
        # 15-minute tick, exactly like a daily-run terminal. The old
        # #55 same-session sibling chaining is retired.
        auto_success = result.remote_order_id is not None and payload.get(
            "status"
        ) != "submitted_unverified"
        payload["session_action"] = "stop"
        payload["continue_dispatch"] = False
        payload["session_reason"] = (
            "terminal_completed" if auto_success else "auto_execute_not_clean"
        )
        return payload

    def t2_dispatch(
        self,
        *,
        now_tick: bool,
        inspect_only: bool,
        batch_size: int = T2_DISPATCH_DEFAULT_BATCH,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Issue #55: fixed dispatcher tick over durable T-2 scheduler state.

        Pure SQLite scheduling authority: reconcile missed/expired work,
        claim due candidates with idempotent leases, and return the exact
        read-only research commands for the Agent worker. Never touches a
        remote service and never submits anything. Production semantics:
        one candidate claimed per tick (default ``batch_size`` = 1); the
        worker completes it fully, then re-invokes this tick for the next
        due candidate ONLY when the processed candidate's output reached
        a clearly successful terminal durable outcome
        (``session_action == "continue"``) - any retry-later requeue,
        deterministic failure, or fail-closed miss stops the dispatcher
        session so the next fixed 15-minute tick owns any reclaim
        (issue #55 R4). An explicit larger ``--batch-size`` is a
        diagnostics/manual opt-in only.
        """

        operations = OperationsStorage(self.storage)
        moment = now or datetime.now(UTC)
        if inspect_only:
            state = inspect_t2_dispatch_state(operations, now=moment)
            return {
                "command": "t2-dispatch",
                "mode": "inspect",
                "remote_writes_allowed": False,
                **state,
            }
        if not now_tick:
            raise ValueError("t2-dispatch requires --now or --inspect")
        result = dispatch_due_t2_work(
            operations,
            now=moment,
            batch_size=batch_size,
            # Issue #63 P1-1 (R2 review P0-1): fused leagues derived from
            # the authoritative AUTO_TUNING_RULES fuse table (with expiry)
            # never claim/advance T-2 work.
            no_trade_competitions=load_fused_competitions(
                self.config.competitions.fuse_rules_path
            ),
        )
        return {
            "command": "t2-dispatch",
            "mode": "tick",
            "now": result.now.isoformat().replace("+00:00", "Z"),
            "remote_writes_allowed": False,
            "claimed": [
                {
                    "run_id": job.run_id,
                    "workflow_id": job.workflow_id,
                    "market_id": job.market_id,
                    "scheduled_for": job.scheduled_for.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    "kickoff": job.kickoff.isoformat().replace("+00:00", "Z"),
                    "lease_expires_at": job.lease_expires_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    "claim_count": job.claim_count,
                    "prompt": job.prompt,
                    "command": job.command,
                }
                for job in result.claimed
            ],
            "missed": list(result.missed),
            "reconciled": list(result.reconciled),
            "batch_size": batch_size,
            # Issue #102 P1-B: machine-readable cohort capacity view
            # (evaluated while the window is still remediable).
            "capacity": result.capacity,
            # Issue #55 R4: state-driven loop signal for the dispatcher
            # Agent - "continue" iff this tick handed out claimable
            # work; "stop" ends the session (nothing further to do).
            "session_action": result.session_action,
            "continue_dispatch": result.session_action == "continue",
            # Issue #63 P2-1 (R1 review P0-1): real tick elapsed from the
            # claimed row's authoritative claimed_at (the dispatcher claim
            # IS the tick start for this candidate). The Agent combines it
            # with the per-step daily-run budget gate (see daily_run).
            "tick_elapsed_seconds": (
                max(
                    0.0,
                    (
                        moment
                        - _coerce_utc(getattr(result.claimed[0], "claimed_at"))
                    ).total_seconds(),
                )
                if result.claimed
                and getattr(result.claimed[0], "claimed_at", None)
                else 0.0
            ),
        }

    def recovery_dispatch(
        self,
        *,
        now_tick: bool,
        inspect_only: bool,
        now: datetime | None = None,
        resume_runner=None,
    ) -> dict[str, Any]:
        """Issue #35: fixed recurring recovery dispatcher tick (real worker).

        Stateless over durable ``network_retries`` state: atomically claims
        due rows under a lease, resumes the exact original Base workflow
        through the existing ``daily_run(workflow_id=...)`` continuation,
        and advances backoff on continuing outages. T-2 sidecars are
        passive gates left exclusively to ``t2-dispatch`` /
        ``reconcile_t2_occurrences()`` (never claimed, advanced, or
        terminalized here), and the due/inspect view is base_scan-only.
        Never sleeps, never creates dynamic crons, never touches a remote
        write path. T-2 claims stay exclusively with ``t2-dispatch``.
        """
        from trader.net_recovery import (
            due_network_retries,
        )
        from trader.recovery_dispatch import recovery_dispatch_tick

        conn = self.storage.conn
        moment = now or datetime.now(UTC)
        if inspect_only:
            # Issue #35 R5 (review P1-4): the worker-facing inspect view is
            # base_scan-only, matching the recovery dispatcher's authority.
            from trader.net_recovery import RETRY_KIND_BASE_SCAN

            due = due_network_retries(
                conn, now=moment, retry_kinds=(RETRY_KIND_BASE_SCAN,)
            )
            return {
                "command": "recovery-dispatch",
                "mode": "inspect",
                "remote_writes_allowed": False,
                "due": [
                    {
                        "failure_domain": r.failure_domain,
                        "retry_kind": r.retry_kind,
                        "scope_key": r.scope_key,
                        "retry_count": r.retry_count,
                        "next_retry_at": r.next_retry_at,
                    }
                    for r in due
                ],
            }
        if not now_tick:
            raise ValueError("recovery-dispatch requires --now or --inspect")

        def _resume_base(row):
            """Resume the exact original Base workflow/checkpoint.

            Runs the existing ``daily_run`` continuation for the owning
            workflow (#54 checkpoint resume). Returns (succeeded,
            transient): a run that reaches any clear terminal state is a
            successful recovery; a retry-later requeue (transient network
            trouble) advances the backoff; deterministic failures clear
            the gate and defer to normal workflow semantics.

            Issue #35 R3 P0-4: classification derives from the
            AUTHORITATIVE post-resume ``workflow_runs`` status +
            ``last_error`` and the #49 retry-later classifier — never
            from ad-hoc ``required_action`` strings. A #49 exhausted
            retry-later workflow is durably FAILED with
            ``required_action='investigate'``; a genuinely completed one
            derives ``required_action='none'`` — the old string parsing
            had exactly those two backwards.

            Issue #35 R5 (reviews P0-1 + P0-2 4959356522): the resume
            uses the ORIGINAL Base occurrence horizon persisted in the
            retry payload (fallback: the canonical Base scan horizon
            constant), NEVER ``trading.t2_hours``. And classification
            derives from post-resume evidence INCLUDING transient
            ``last_error`` / pending retry obligation — an ACTIVE
            workflow with a newly persisted retry-later failure is NOT
            recovered.
            """
            if resume_runner is not None:
                return resume_runner(row)
            if row.workflow_id is None:
                return (False, False)  # nothing resumable: deterministic
            self.daily_run(
                workflow_id=row.workflow_id,
                source="automation",
                hours=_base_retry_horizon_hours(row),
                remote_writes_allowed=False,
            )
            # Load authoritative workflow state after the resume attempt.
            wf_row = conn.execute(
                "SELECT status, last_error FROM workflow_runs WHERE id = ?",
                (row.workflow_id,),
            ).fetchone()
            if wf_row is None:
                # Workflow vanished; treat as gone deterministically.
                return (False, False)
            status = WorkflowStatus(wf_row["status"])
            last_error = str(wf_row["last_error"]) if wf_row["last_error"] else None
            # Still-transient FAILED (retry-later classified) → advance backoff.
            if status is WorkflowStatus.FAILED and is_retry_later_error(last_error):
                return (False, True)
            # Deterministic FAILED/BLOCKED → stop retrying, clear gate.
            if status in (WorkflowStatus.FAILED, WorkflowStatus.BLOCKED):
                return (False, False)
            # Issue #35 R5 (review P0-1 4959356522): status alone cannot classify a
            # continuing outage. R4's first/second transient failure keeps the
            # workflow ACTIVE + pending_action='investigate' with a transient
            # last_error and RE-PERSISTS the durable retry row; a clean stage
            # progression clears last_error (complete_stage sets last_error=NULL).
            # So any post-resume row still carrying retry-later-classified evidence
            # means THIS resume just failed transiently again: not recovered —
            # advance the backoff and stop this occurrence. Never force the
            # workflow to FAILED early just to simplify classification (#49).
            if is_retry_later_error(last_error):
                return (False, True)
            # Otherwise (ACTIVE/WAITING/COMPLETED with cleared transient evidence)
            # → progressed: recovered, clear the gate.
            return (True, False)

        report = recovery_dispatch_tick(
            conn,
            now=moment,
            resume_runner=_resume_base,
        )
        conn.commit()
        return {
            "command": "recovery-dispatch",
            "mode": "tick",
            "now": report.now.isoformat().replace("+00:00", "Z"),
            "remote_writes_allowed": False,
            "due": len(report.due),
            "claimed": len(report.claimed),
            "resumed_ok": len(report.resumed_ok),
            "advanced": [
                {"scope_key": r.scope_key, "next_retry_at": r.next_retry_at}
                for r in report.advanced
            ],
            "failed_terminal": len(report.failed_terminal),
            "terminalized": [
                {"scope_key": r.scope_key, "retry_kind": r.retry_kind}
                for r in report.terminalized
            ],
            "gated_t2": len(report.gated_t2),
            "session_action": (
                "continue" if (report.resumed_ok or report.terminalized) else "stop"
            ),
        }

    def lifecycle_reconcile(
        self,
        *,
        dry_run: bool,
        apply: bool,
        stale_with_evidence: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Issue #57: deterministic workflow lifecycle closure maintenance.

        Pure SQLite + stored-artifact evidence pass (never a remote
        write): expire pre-trade workflows whose candidates are all past
        their usable windows, retire abandoned BLOCKED/FAILED workflows
        past the 7-day TTL, and fail closed on any workflow with
        ambiguous remote order state. ``--dry-run`` lists the exact
        deterministic proposals (workflow id + terminal reason +
        evidence) without mutating anything; ``--apply`` performs
        exactly those transitions and is idempotent. See
        docs/scheduling.md "Workflow lifecycle closure".
        """
        if dry_run == apply:
            raise ValueError(
                "lifecycle-reconcile requires exactly one of --dry-run/--apply"
            )
        service = self._operations_builder(self, 48)
        if stale_with_evidence:
            # Issue #589: bulk retire stale-with-evidence workflows
            # (TTL-overdue rows whose execution_approvals carry
            # consumed/invalidated evidence) — never a remote write.
            report = service.retire_stale_with_evidence(
                now or datetime.now(UTC), dry_run=dry_run
            )
        else:
            report = service.reconcile_workflow_lifecycle(
                now or datetime.now(UTC), dry_run=dry_run
            )

        def _proposal_payload(proposal) -> dict[str, Any]:
            return {
                "workflow_id": proposal.workflow_id,
                "from_status": proposal.from_status.value,
                "from_stage": proposal.from_stage.value,
                "terminal_reason": proposal.terminal_reason,
                "evidence": dict(proposal.evidence),
            }

        payload = {
            "command": "lifecycle-reconcile",
            "mode": report.mode,
            "now": report.now.isoformat().replace("+00:00", "Z"),
            "proposals": [
                _proposal_payload(proposal) for proposal in report.proposals
            ],
            "applied": [
                _proposal_payload(proposal) for proposal in report.applied
            ],
            "skipped": [
                {
                    "workflow_id": skip.workflow_id,
                    "reason": skip.reason,
                    "evidence": dict(skip.evidence),
                }
                for skip in report.skipped
            ],
            "remote_writes_allowed": False,
        }
        if report.stats_impact is not None:
            payload["stats_impact"] = dict(report.stats_impact)
        return payload

    def diag_reconcile(
        self, *, dry_run: bool, apply: bool
    ) -> dict[str, Any]:
        """Issue #56: idempotent t2_recheck_missing diagnostic lifecycle.

        For each open ``t2_recheck_missing`` diagnostic (scope_type=automation_run):
          - Resolves deterministically when terminal evidence is provable:
            * Market durably settled (local settlement record)
            * Past usable cutoff (kickoff - 60s, the #53/#55 boundary)
            * Owning workflow COMPLETED with no execution/monitoring obligation
          - Fail-closed keeps open when:
            * Automation_run not found (orphan scope)
            * Kickoff not determinable (no market, no finding.kickoff)
            * Execution ambiguity: non-terminal orders or valid approvals
            * Run not in terminal state (scheduled/running)

        ``--dry-run`` lists proposals without mutating; ``--apply``
        performs exactly the reported transitions and is idempotent.
        """
        from trader.diagnostics import reconcile_t2_recheck_diagnostics

        operations = OperationsStorage(self.storage)
        report = reconcile_t2_recheck_diagnostics(
            operations, now=datetime.now(UTC), dry_run=dry_run
        )

        return {
            "command": "diag-reconcile",
            "now": report.now.isoformat().replace("+00:00", "Z"),
            "dry_run": report.dry_run,
            "resolved": [
                {
                    "diagnostic_id": r.diagnostic_id,
                    "automation_run_id": r.automation_run_id,
                    "workflow_id": r.workflow_id,
                    "market_id": r.market_id,
                    "kickoff": r.kickoff,
                    "terminal_reason": r.terminal_reason,
                }
                for r in report.resolved
            ],
            "skipped": [
                {
                    "diagnostic_id": s.diagnostic_id,
                    "automation_run_id": s.automation_run_id,
                    "reason": s.reason,
                }
                for s in report.skipped
            ],
            "remote_writes_allowed": False,
        }

    def diagnostics(self, *, open_only: bool) -> dict[str, Any]:
        from trader.diagnostics import reconcile_t2_recheck_diagnostics

        now = datetime.now(UTC)
        operations = OperationsStorage(self.storage)
        # Issue #56: bounded/idempotent reconcile before listing diagnostics
        reconcile_t2_recheck_diagnostics(operations, now=now, dry_run=False)

        repaired_occurrences = reconcile_t2_occurrences(operations, now=now)
        where = "WHERE status = 'open'" if open_only else ""
        rows = self.storage.conn.execute(
            f"SELECT * FROM diagnostics {where} ORDER BY last_seen_at DESC, id DESC"
        ).fetchall()
        diagnostics = []
        for row in rows:
            diagnostics.append(
                {
                    "id": int(row["id"]),
                    "code": str(row["code"]),
                    "severity": str(row["severity"]),
                    "scope_type": str(row["scope_type"]),
                    "scope_id": str(row["scope_id"]),
                    "status": str(row["status"]),
                    "approval_required": bool(row["approval_required"]),
                    "evidence": json.loads(row["evidence_json"]),
                    "recommendation": str(row["recommendation"]),
                    "first_seen_at": str(row["first_seen_at"]),
                    "last_seen_at": str(row["last_seen_at"]),
                    "occurrence_count": int(row["occurrence_count"]),
                    "resolved_at": row["resolved_at"],
                }
            )
        return {
            "diagnostics": diagnostics,
            "open_only": open_only,
            "reconciled_t2_occurrences": list(repaired_occurrences),
            "remote_writes_allowed": False,
        }

    def _approval_service(self) -> Any:
        if self._approval is None:
            self._approval = self._approval_builder(self)
        return self._approval

    def _operations_payload(
        self,
        result: AdvanceResult,
        *,
        now: datetime,
        remote_writes_allowed: bool,
    ) -> dict[str, Any]:
        payload = _json_value(result)
        # Issue #55 R2 (review blocker 3): surfaced directives include
        # already-due candidates whose usable T-2 window is still open —
        # they are immediately claimable durable scheduler work now —
        # and omit only directives past the real usable cutoff.
        payload["automation_directives"] = _json_value(
            tuple(
                directive
                for directive in result.automation_directives
                if directive.scheduled_for > now
                or now < t2_directive_usable_until(directive)
            )
        )
        payload["approval_snapshot"] = None
        payload["approval_fingerprint"] = None
        preflight = payload.get("preflight")
        strategy_id = (
            preflight.get("strategy_id") if isinstance(preflight, dict) else None
        )
        context = _validated_approval_context(result)
        if context is not None and not strategy_id:
            strategy_id = context[0]
        if (
            context is not None
            and strategy_id == context[0]
            and result.required_action == "approve_trade"
        ):
            snapshot = self._approval_service().prepare_snapshot(
                result.workflow_id,
                str(strategy_id),
                now,
                preflight_at=context[1],
            )
            payload["approval_snapshot"] = _json_value(snapshot)
            payload["approval_fingerprint"] = snapshot.fingerprint
        payload["remote_writes_allowed"] = remote_writes_allowed
        return payload

    def diagnose_leagues(self, *, days: int) -> str:
        now = datetime.now(UTC)
        rows = self.public.diagnose_leagues(
            self.config.competitions.codes,
            starts_after=now,
            starts_before=now + timedelta(days=days),
        )
        self._record_public_scan_heartbeat("diagnose-leagues", len(rows), now)
        return _format_diagnosis(rows)

    def _record_public_scan_heartbeat(
        self, source: str, count: int, now: datetime
    ) -> None:
        record_audit = getattr(self.storage, "record_audit", None)
        if record_audit is None:
            return
        record_audit(
            "public_scan_completed",
            {"source": source, "count": count},
            now,
        )

    def quote(self, *, market_id: str) -> str:
        now = datetime.now(UTC)
        identity = self.storage.load_market_identity(market_id)
        market = self.public.refresh_market(
            market_id,
            event_id=identity.event_id,
            league=identity.league,
        )
        self.storage.save_market_snapshot(market, now)
        return f"quoted market: {market.market_id}"

    def calculate(self, *, research_path: str, mode: str | None = None) -> str:
        # Issue #220: enforce the published_at write boundary on manual
        # CLI entry too (single parse; market_id is only known after).
        from trader.research import _require_published_at

        try:
            research = ResearchAssessment.model_validate_json(
                Path(research_path).read_text(encoding="utf-8")
            )
            _require_published_at(research)
        except (OSError, ValueError) as exc:
            return f"research invalid: {type(exc).__name__}: {exc}"
        market = _latest_market(self.storage, research.market_id)
        definitions = tuple(
            definition
            for definition in self.config.strategies
            if definition.key == self.config.trading.active_strategy_key
            and definition.lifecycle.value in ("live", "shadow")
        )
        live_definition = next(
            (
                definition
                for definition in definitions
                if definition.lifecycle.value == "live"
            ),
            None,
        )
        if live_definition is None:
            raise ValueError("No live strategy definition is configured")
        blockers = research_blockers_for_definition(
            live_definition,
            market,
            research,
        )
        if blockers:
            raise ValueError("; ".join(blockers))
        research_id = _research_id(research)
        self.storage.save_research(research_id, "T24", research, datetime.now(UTC))
        selected_modes = (StrategyMode(mode),) if mode else tuple(StrategyMode)
        saved_ids = []
        for definition in definitions:
            definition_modes = selected_modes
            if definition.key == STRATEGY_KEY:
                if (
                    mode is not None
                    and StrategyMode(mode) is not StrategyMode.CONSERVATIVE
                ):
                    raise ValueError(
                        "bounded-loss strategy supports conservative mode only"
                    )
                definition_modes = (StrategyMode.CONSERVATIVE,)
            for strategy_mode in definition_modes:
                candidate = build_versioned_candidate(
                    definition,
                    market,
                    research,
                    strategy_mode,
                )
                strategy_id = _strategy_id(
                    research.market_id,
                    strategy_mode,
                    definition.version,
                )
                self.storage.save_strategy(
                    strategy_id,
                    research_id,
                    candidate,
                    strategy_expiry(market.kickoff_at, "T24"),
                    definition=definition,
                    code_revision=strategy_code_revision(
                        definition,
                    ),
                )
                saved_ids.append(strategy_id)
        return "saved strategies: " + ", ".join(saved_ids)

    def execute(self, *, strategy_id: str, approved: bool) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        remote = service.execute(strategy_id, approved=approved, now=datetime.now(UTC))
        return f"submitted order: {remote.order_id} {remote.status}"

    def sync(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        now = datetime.now(UTC)
        summary = service.sync(now)
        cash_reconciliation = CashReconciliationService(self.storage).reconcile(now)
        return _format_sync_summary(summary, cash_reconciliation)

    def _strategy_v2_settlement_hook(self) -> Any | None:
        # R2 (PR #118 P0-2): the REAL resolution path invokes the v2
        # settlement hook ONLY when the v2 generation is enabled;
        # default OFF keeps the v1.1.1 settlement byte-for-byte.
        if not self.config.strategy_v2.enabled:
            return None
        from trader.ledgers import DEFAULT_LEDGERS_PATH, LedgerStore
        from trader.pipeline_v2 import StrategyV2SettlementHook

        return StrategyV2SettlementHook(
            self.config,
            LedgerStore(DEFAULT_LEDGERS_PATH),
            storage=self.storage,
        )

    def settle(self, *, market_id: str | None) -> str:
        now = datetime.now(UTC)
        summary = SettlementService(self.storage, self.public).settle(
            now, market_id, strategy_v2_settlement=self._strategy_v2_settlement_hook()
        )
        cash_reconciliation = CashReconciliationService(self.storage).reconcile(now)
        return (
            f"settled checked={summary.markets_checked} "
            f"resolved={summary.markets_resolved} "
            f"strategy_results={summary.strategy_results} "
            f"cash_reconcile_matched={cash_reconciliation.matched} "
            f"cash_reconcile_mismatch={cash_reconciliation.mismatched} "
            f"cash_reconcile_ambiguous={cash_reconciliation.ambiguous}"
        )

    def reconcile(self) -> str:
        summary = CashReconciliationService(self.storage).reconcile(datetime.now(UTC))
        return (
            f"cash reconciliation checked={summary.checked} "
            f"matched={summary.matched} pending={summary.pending} "
            f"mismatch={summary.mismatched} ambiguous={summary.ambiguous} "
            f"unavailable={summary.unavailable}"
        )

    def preflight_live(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        report = service.preflight_live(datetime.now(UTC))
        message = _format_live_preflight(report)
        if not report.ready:
            raise ExecutionRejected(message)
        return message

    def preflight_strategy(self, *, strategy_id: str) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        report = service.preflight_strategy(strategy_id, datetime.now(UTC))
        message = _format_strategy_preflight(report)
        if not report.ready:
            raise ExecutionRejected(message)
        return message

    def report(
        self,
        *,
        days: int,
        strategy_key: str | None = None,
        strategy_version: str | None = None,
    ) -> str:
        from trader.reporting import write_report

        paths = write_report(
            self.storage,
            self.reports_dir,
            days,
            None,
            None,
            strategy_key=strategy_key,
            strategy_version=strategy_version,
        )
        return (
            f"report csv: {paths.csv}; "
            f"strategy versions: {paths.strategy_versions_csv}; "
            f"token reconciliation: {paths.token_reconciliation_csv}"
        )

    def performance_summary(self) -> dict[str, Any]:
        """Issue #82: machine-readable canonical performance statistics.

        Daily-review / lessons-learned quantitative data must come from
        this projection, never from raw ad-hoc COUNT(strategy_results).
        """
        from trader.performance_query import performance_summary

        # P1-4: the final/cash projections bind to the configured
        # production strategy mode, mirroring _finalize_candidate().
        return performance_summary(
            self.storage.conn,
            production_mode=self.config.trading.strategy_mode.value,
        )

    def cancel_all(self) -> str:
        service = ExecutionService(self.config, self.storage, self.public, self.live)
        summary = service.cancel_all(datetime.now(UTC))
        return (
            f"canceled={len(summary.canceled)} not_canceled={len(summary.not_canceled)}"
        )

    def health(self) -> str:
        from trader.diagnostics import reconcile_t2_recheck_diagnostics
        from trader.health import HealthService

        # Issue #56: bounded/idempotent reconcile before health gate
        now = datetime.now(UTC)
        operations = OperationsStorage(self.storage)
        reconcile_t2_recheck_diagnostics(operations, now=now, dry_run=False)

        report = HealthService(self.storage).check(now)
        lines = [f"health: {report.status}"]
        for item in report.checks:
            lines.append(f"  {item.status:<9} {item.name}: {item.detail}")
        return "\n".join(lines)

    def db_backup(self, *, backup_dir: str | Path, keep: int) -> str:
        from trader.health import backup_database

        summary = backup_database(
            self.db_path, Path(backup_dir), keep=keep, now=datetime.now(UTC)
        )
        return (
            f"backed up {self.db_path} -> {summary.destination} "
            f"bytes={summary.bytes_copied} pruned={summary.pruned}"
        )

    def strategy_versions(self) -> str:
        from trader.strategy_management import list_strategy_versions

        rows = list_strategy_versions(self.config, self.storage)
        if not rows:
            return "strategy versions: none configured"
        lines = ["strategy versions:"]
        for row in rows:
            params = ",".join(f"{k}={v}" for k, v in row.parameters.items())
            lines.append(
                f"  {row.key}/{row.version} lifecycle={row.lifecycle} "
                f"schema={row.payload_schema_version} "
                f"generated={row.generated_count} executed={row.executed_count} "
                f"params={params}"
            )
        return "\n".join(lines)

    def _apply_strategy_lifecycle(
        self, *, key: str, version: str, new_text: str, action: str
    ) -> str:
        from trader.config import load_config_from_text

        # Validate before writing so a bad edit never lands on disk.
        new_config = load_config_from_text(new_text)
        self.config_path.write_text(new_text, encoding="utf-8")
        self.config = new_config
        self.storage.initialize(self.config.strategies)
        self.storage.record_audit(
            "strategy_lifecycle_change",
            {"action": action, "key": key, "version": version},
            datetime.now(UTC),
        )
        return (
            f"{action} {key}/{version}; config updated and re-registered "
            f"({self.config_path})"
        )

    def strategy_promote(self, *, key: str, version: str) -> str:
        from trader.strategy_management import promote_strategy

        new_text = promote_strategy(
            self.config_path.read_text(encoding="utf-8"), key, version
        )
        return self._apply_strategy_lifecycle(
            key=key, version=version, new_text=new_text, action="promoted"
        )

    def strategy_retire(self, *, key: str, version: str) -> str:
        from trader.strategy_management import retire_strategy

        new_text = retire_strategy(
            self.config_path.read_text(encoding="utf-8"), key, version
        )
        result = self._apply_strategy_lifecycle(
            key=key, version=version, new_text=new_text, action="retired"
        )
        # Issue #359: retiring a candidate must also close any active
        # tracker experiment for this strategy key, otherwise evolution
        # review keeps evaluating a retired candidate and crashes.
        from trader.experiment_tracker import close_stale_active_experiments

        report = close_stale_active_experiments(self.db_path)
        if report["closed"] or report["promoted"] or report["unverifiable"]:
            result += (
                f"; experiments closed: {report['closed'] or 'none'},"
                f" promoted: {report['promoted'] or 'none'},"
                f" unverifiable: {report['unverifiable'] or 'none'}"
            )
        return result

    def notify(self) -> str:
        from trader.notifications import build_digest, build_notifier_from_env

        now = datetime.now(UTC)
        row = self.storage.conn.execute(
            "SELECT payload_json FROM audit_events WHERE kind = 'notification_sent' "
            "ORDER BY created_at DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            since = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
        else:
            since = datetime.fromisoformat(
                json.loads(row["payload_json"])["sent_up_to"]
            )
        message = build_digest(self.storage, since=since, now=now)
        notifier = build_notifier_from_env()
        sink_name = notifier.sink.__class__.__name__
        if message is None:
            return (
                f"notify: no new events since {since.isoformat()} "
                f"(sink={sink_name})"
            )
        notifier.send(message)
        self.storage.record_audit(
            "notification_sent",
            {
                "sent_up_to": now.isoformat(),
                "level": message.level,
                "title": message.title,
            },
            now,
        )
        return f"notify: sent {message.level} digest via {sink_name}"


class _CodexWorkflowActions:
    def __init__(
        self,
        app: CodexTraderApp,
        *,
        background_hardened: bool = False,
    ):
        self.app = app
        self.background_hardened = background_hardened

    def for_background(self) -> "_CodexWorkflowActions":
        return _CodexWorkflowActions(
            self.app,
            background_hardened=True,
        )

    def _execution(self) -> ExecutionService:
        return ExecutionService(
            self.app.config,
            self.app.storage,
            self.app.public,
            _ReadOnlyLiveGateway(self.app.live),
        )

    def sync_and_settle(self, now: datetime) -> dict[str, Any]:
        try:
            sync: Any = self._execution().sync(now)
        except _BACKGROUND_READ_ERRORS as exc:
            if not self.background_hardened:
                raise
            sync = _background_unavailable(exc)
        try:
            settlement: Any = SettlementService(
                self.app.storage, self.app.public
            ).settle(
                now,
                None,
                strategy_v2_settlement=self.app._strategy_v2_settlement_hook(),
            )
        except _BACKGROUND_READ_ERRORS as exc:
            if not self.background_hardened:
                raise
            settlement = _background_unavailable(exc)
        cash_reconciliation = CashReconciliationService(
            self.app.storage
        ).reconcile(now)
        return {
            "sync": _json_value(sync),
            "settlement": _json_value(settlement),
            "cash_reconciliation": _json_value(cash_reconciliation),
        }

    def health(self, now: datetime) -> dict[str, Any]:
        try:
            return _json_value(self._execution().preflight_live(now))
        except _BACKGROUND_READ_ERRORS as exc:
            if not self.background_hardened:
                raise
            unavailable = _background_unavailable(exc)
            return {
                "ready": False,
                "blockers": ["background account state is unavailable"],
                **unavailable,
            }

    def prepare_t24(
        self,
        hours: int,
        now: datetime,
        *,
        excluded_market_ids: tuple[str, ...] = (),
    ):
        return prepare_daily_run(
            storage=self.app.storage,
            public=self.app.public,
            competition_codes=self.app.config.competitions.codes,
            runs_dir=self.app.runs_dir,
            hours=hours,
            now=now,
            excluded_market_ids=excluded_market_ids,
        )

    def finalize_t24(self, run_id: str, now: datetime):
        # #415: same lifecycle-aware gate as daily_finalize — a
        # retired V2 with strategy_v2.enabled=true must finalize via
        # the live preflight, not the paper-baseline one.
        if v2_sampling_enabled(self.app.config):
            # R8 (PR #118 P0-2): paper-only A/B baseline context.
            # R9 (PR #118 P0-2): the paper baseline path never
            # dereferences/builds the live gateway — a live_builder
            # that fails (missing credentials) cannot block the
            # dual-paper finalize.
            service = ExecutionService(
                self.app.config, self.app.storage, self.app.public, None
            )
            preflight = service.paper_baseline_preflight_strategy
        else:
            preflight = self._execution().preflight_strategy
        return finalize_daily_run(
            storage=self.app.storage,
            config=self.app.config,
            runs_dir=self.app.runs_dir,
            run_id=run_id,
            now=now,
            preflight_strategy=preflight,
        )

    def prepare_t2(
        self,
        run_id: str,
        now: datetime,
        candidate_key: str | None = None,
        lineage: str | None = None,
    ):
        return prepare_t2_run(
            self.app.storage,
            self.app.public,
            self.app.runs_dir,
            run_id,
            self.app.config.trading.t2_hours,
            now,
            candidate_key=candidate_key,
            lineage=lineage,
        )

    def finalize_t2(
        self,
        run_id: str,
        now: datetime,
        candidate_key: str | None = None,
        lineage: str | None = None,
    ):
        return finalize_t2_run(
            self.app.storage,
            self.app.config,
            self.app.runs_dir,
            run_id,
            now,
            self._execution().preflight_strategy,
            candidate_key=candidate_key,
            lineage=lineage,
        )

    def preflight(self, strategy_id: str, now: datetime):
        return self._execution().preflight_strategy(strategy_id, now)

    def report(self, now: datetime) -> dict[str, str]:
        from trader.reporting import write_report

        _ = now
        paths = write_report(
            self.app.storage, self.app.reports_dir, 30, None, None
        )
        return {
            "performance_csv": str(paths.csv),
            "strategy_versions_csv": str(paths.strategy_versions_csv),
        }


def _build_operations_service(
    app: CodexTraderApp, horizon_hours: int
) -> DailyOperationsService:
    return DailyOperationsService(
        OperationsStorage(app.storage),
        _CodexWorkflowActions(app),
        horizon_hours=horizon_hours,
        auto_execute=(
            app.config.auto_trading.enabled
            and app.config.trading.mode is ExecutionMode.AUTO
        ),
        # Issue #63 P1-1 (R2 review P0-1): fused leagues derived from the
        # authoritative AUTO_TUNING_RULES fuse table (with expiry).
        no_trade_competitions=load_fused_competitions(
            app.config.competitions.fuse_rules_path
        ),
    )


def _build_approval_service(app: CodexTraderApp) -> ApprovalService:
    return ApprovalService(
        ExecutionService(app.config, app.storage, app.public, app.live),
        OperationsStorage(app.storage),
    )


class _ReadOnlyLiveGateway:
    _ALLOWED_READS = frozenset(
        {
            "open_orders",
            "order",
            "trades",
            "positions",
            "account_state",
            "platform_fee_descriptor",
            "configured_funder",
            "configured_signature_type",
        }
    )

    def __init__(self, delegate: Any):
        self._delegate = delegate

    def __getattr__(self, name: str) -> Any:
        if name not in self._ALLOWED_READS:
            raise PermissionError("operations remote mutation is not allowed")
        return getattr(self._delegate, name)


class _ArgumentParseError(RuntimeError):
    pass


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, _message: str) -> None:
        raise _ArgumentParseError


def main(argv: list[str] | None = None, *, app: Any | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except _ArgumentParseError:
        print("argument_parse_error: invalid arguments", file=sys.stderr)
        return 2
    except SystemExit as exc:
        return int(exc.code)

    if args.command == "dashboard":
        try:
            from .dbpaths import resolve_db_path

            db_path = args.db if args.db is not None else resolve_db_path(None)
            serve_dashboard(Path(db_path), host=args.host, port=args.port)
        except (ValueError, LookupError):
            print("dashboard_start_rejected: request rejected", file=sys.stderr)
            return 2
        except Exception as exc:  # pragma: no cover - final local-server safety net
            print(f"{type(exc).__name__}: dashboard failed", file=sys.stderr)
            return 1
        return 0

    if args.command == "lessons":
        from trader.lessons.cli import run_lessons_command

        try:
            result = run_lessons_command(
                action=args.action,
                registry_root=args.registry,
                football_db=args.football_db,
                ledgers_db=args.ledgers_db,
                all_lessons=args.all,
                now=args.now,
                file=getattr(args, "file", None),
                audit=getattr(args, "audit", False),
                attributions_dir=getattr(args, "attributions_dir", None),
                trader_db=getattr(args, "trader_db", None),
                reports_dir=getattr(args, "reports_dir", None),
                run_id=getattr(args, "run_id", None),
                sig_dir=getattr(args, "sig_dir", None),
                league=getattr(args, "league", None),
                scene=getattr(args, "scene", None),
            )
        except (ValueError, OSError) as exc:
            print(f"{type(exc).__name__}: lessons command rejected", file=sys.stderr)
            return 2
        print(_canonical_json(result))
        return 0

    if args.command == "four-gates":
        from trader.four_gates import run_cli

        return run_cli(args)

    if args.command == "v1l-eval":
        from trader.dbpaths import repo_root, resolve_db_path
        from trader.v1l_eval import backfill_v1l_eval, v1l_eval_summary

        runs_dir = Path(args.runs_dir) if args.runs_dir else Path("runs")
        if not runs_dir.is_dir():
            print(
                f"v1l_eval_rejected: runs dir not found: {runs_dir}",
                file=sys.stderr,
            )
            return 2
        db_path = (
            Path(args.db) if args.db is not None else resolve_db_path(None)
        )
        if not db_path.is_file():
            print(
                f"v1l_eval_rejected: db not found: {db_path}",
                file=sys.stderr,
            )
            return 2
        import sqlite3

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            if not args.summary_only:
                report = backfill_v1l_eval(
                    runs_dir=runs_dir,
                    conn=conn,
                    repo_root=repo_root(),
                    dry_run=args.dry_run,
                )
            else:
                report = None
            summary = v1l_eval_summary(runs_dir)
        finally:
            conn.close()
        result = {
            "schema": "v1l_eval_cli/1",
            "issue": 420,
            "runs_dir": str(runs_dir),
            "dry_run": bool(args.dry_run),
            "summary_only": bool(args.summary_only),
            "backfill": report.as_dict() if report is not None else None,
            "progress": summary,
        }
        print(_canonical_json(result))
        return 0

    app = app or CodexTraderApp()
    if args.command in {"execute", "daily-execute"}:
        if app.config.trading.mode is ExecutionMode.AUTO:
            print(
                "auto mode forbids generic execution; use the scoped "
                "daily-auto-execute or daily-approve workflow",
                file=sys.stderr,
            )
            return 2
        if not args.approve:
            print("manual mode requires --approve before execute", file=sys.stderr)
            return 2
    if (
        args.command == "daily-approve"
        and app.config.trading.mode is ExecutionMode.MANUAL
        and args.phrase not in EXACT_APPROVAL_PHRASES
    ):
        print("manual mode requires an exact approval phrase", file=sys.stderr)
        return 2

    try:
        result = _dispatch(args, app)
    except SafeOperatorError as exc:
        print(f"{exc.code}: {exc.public_message}", file=sys.stderr)
        return 2
    except (ExecutionRejected, ValueError, LookupError) as exc:
        print(f"{type(exc).__name__}: request rejected", file=sys.stderr)
        return 2
    except Exception as exc:  # pragma: no cover - final safety net for operators
        print(f"{type(exc).__name__}: operation failed", file=sys.stderr)
        traceback.print_tb(exc.__traceback__, file=sys.stderr)
        from trader.diag_log import log_operation_failure

        log_operation_failure(exc)
        return 1
    if isinstance(result, dict) and args.command in {
        "daily-run",
        "daily-status",
        "daily-approve",
        "daily-auto-execute",
        "diagnostics",
    }:
        result = _operations_envelope(args.command, result)
    if isinstance(result, dict) and args.command == "t2-dispatch":
        # The dispatcher Agent consumes this output; it is always canonical
        # JSON regardless of --json for deterministic parsing.
        print(_canonical_json(result))
        return 0
    if isinstance(result, dict) and args.command == "recovery-dispatch":
        # Issue #35: recovery dispatcher output is machine-readable state
        # for the operator layer; always canonical JSON like t2-dispatch.
        print(_canonical_json(result))
        return 0
    if isinstance(result, dict) and args.command == "lifecycle-reconcile":
        # Maintenance output is machine-readable audit material; always
        # canonical JSON regardless of --json, like t2-dispatch.
        print(_canonical_json(result))
        return 0
    if isinstance(result, dict) and args.command == "scan-progress":
        # Issue #54: observability output is machine-readable progress
        # state; always canonical JSON regardless of --json, like
        # t2-dispatch / lifecycle-reconcile.
        print(_canonical_json(result))
        return 0
    if isinstance(result, dict) and args.command == "scan-note":
        # Issue #54 R3: the durable progress marker echo is machine-
        # readable audit material; always canonical JSON like
        # scan-progress.
        print(_canonical_json(result))
        return 0
    if isinstance(result, dict) and (
        (args.command == "daily-run" and args.source == "automation")
        or args.command in {"daily-status", "diagnostics"}
    ):
        result = dict(result)
        result["remote_writes_allowed"] = False
    if result:
        if getattr(args, "json", False):
            print(_canonical_json(result))
        else:
            print(result)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(prog="trader.py")
    subcommands = parser.add_subparsers(dest="command", required=True)

    dashboard = subcommands.add_parser(
        "dashboard", help="serve the local read-only operations dashboard"
    )
    dashboard.add_argument("--db", default=None)
    dashboard.add_argument("--host", default="127.0.0.1")
    dashboard.add_argument("--port", type=int, default=8765)

    scan = subcommands.add_parser("scan", help="scan upcoming football markets")
    scan.add_argument("--hours", type=int, default=24)

    daily_prepare = subcommands.add_parser(
        "daily-prepare",
        help="prepare a public Codex football research run",
    )
    daily_prepare.add_argument("--hours", type=int, default=48)

    daily_finalize = subcommands.add_parser(
        "daily-finalize",
        help="finalize research into a read-only strategy plan",
    )
    daily_finalize.add_argument("--run", required=True)

    daily_recheck_prepare = subcommands.add_parser(
        "daily-recheck-prepare",
        help="refresh public markets and prepare T2 Codex research",
    )
    daily_recheck_prepare.add_argument("--run", required=True)
    daily_recheck_prepare.add_argument("--hours-before", type=int, default=6)

    daily_recheck_finalize = subcommands.add_parser(
        "daily-recheck-finalize",
        help="finalize T2 Codex research into a fresh read-only plan",
    )
    daily_recheck_finalize.add_argument("--run", required=True)

    daily_execute = subcommands.add_parser(
        "daily-execute",
        help="execute only recommended strategies from a finalized T2 plan",
    )
    daily_execute.add_argument("--run", required=True)
    daily_execute.add_argument("--approve", action="store_true")

    daily_run = subcommands.add_parser(
        "daily-run", help="advance or resume the operations workflow"
    )
    daily_run.add_argument("--workflow")
    daily_run.add_argument(
        "--market",
        help="scope a named workflow to one exact T-2 market",
    )
    daily_run.add_argument(
        "--source", choices=("interactive", "automation"), default="interactive"
    )
    daily_run.add_argument("--hours", type=int, default=BASE_SCAN_HORIZON_HOURS)
    daily_run.add_argument("--read-only", action="store_true")
    daily_run.add_argument(
        "--claim-token",
        help=(
            "ownership token (run_id:claimed_at) handed to the worker by "
            "t2-dispatch at claim time; required for the budget-defer CAS"
        ),
    )
    daily_run.add_argument("--json", action="store_true")

    daily_status = subcommands.add_parser(
        "daily-status", help="show the current operations workflow state"
    )
    daily_status.add_argument("--workflow")
    daily_status.add_argument("--json", action="store_true")

    daily_approve = subcommands.add_parser(
        "daily-approve", help="execute one exact prepared approval snapshot"
    )
    daily_approve.add_argument("--workflow", required=True)
    daily_approve.add_argument("--strategy", required=True)
    daily_approve.add_argument("--fingerprint", required=True)
    daily_approve.add_argument("--phrase", required=True)
    daily_approve.add_argument("--json", action="store_true")

    daily_auto_execute = subcommands.add_parser(
        "daily-auto-execute",
        help="apply the bounded automatic policy to one exact T2 candidate",
    )
    daily_auto_execute.add_argument("--workflow", required=True)
    daily_auto_execute.add_argument("--market", required=True)
    daily_auto_execute.add_argument(
        "--claim-token",
        help=(
            "ownership token (run_id:claimed_at) inherited from the original "
            "t2-dispatch claim via the candidate daily-run command; required "
            "whenever a durable T-2 occurrence owns this tail"
        ),
    )
    daily_auto_execute.add_argument("--json", action="store_true")

    t2_dispatch = subcommands.add_parser(
        "t2-dispatch",
        help=(
            "fixed recurring dispatcher tick over durable T-2 work "
            "(SQLite authority; never a remote write)"
        ),
    )
    t2_dispatch.add_argument(
        "--now",
        action="store_true",
        help=(
            "run one dispatcher tick: reconcile then claim due T-2 work "
            "(output session_action says whether this session may keep "
            "looping; a processed candidate's stop signal ends the "
            "session so the next 15-minute tick owns any retry)"
        ),
    )
    t2_dispatch.add_argument(
        "--inspect",
        action="store_true",
        help="read-only listing of durable T-2 scheduler state",
    )
    t2_dispatch.add_argument(
        "--batch-size",
        type=int,
        default=T2_DISPATCH_DEFAULT_BATCH,
        help=(
            "claim N due jobs this tick; default 1 (production claims one "
            "at a time — the lease protects started work only; larger "
            "values are a diagnostics/manual opt-in)"
        ),
    )
    t2_dispatch.add_argument("--json", action="store_true")

    recovery_dispatch = subcommands.add_parser(
        "recovery-dispatch",
        help=(
            "fixed recurring recovery dispatcher tick over durable Base "
            "network retry-later state (issue #35; SQLite authority; "
            "Base-scan only; never a remote write)"
        ),
    )
    recovery_dispatch.add_argument(
        "--now",
        action="store_true",
        help=(
            "run one recovery tick: claim due Base retry rows, resume the "
            "owning Base workflow, finalize (clear/advance) — T-2 sidecars "
            "stay with t2-dispatch"
        ),
    )
    recovery_dispatch.add_argument(
        "--inspect",
        action="store_true",
        help="read-only listing of due durable Base retry-later state",
    )
    recovery_dispatch.add_argument("--json", action="store_true")

    lifecycle_reconcile = subcommands.add_parser(
        "lifecycle-reconcile",
        help=(
            "deterministic workflow lifecycle closure: expire pre-trade "
            "zombies, retire abandoned blocked/failed runs after the TTL "
            "(exactly one of --dry-run/--apply; never a remote write)"
        ),
    )
    lifecycle_reconcile.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "list every deterministic proposal (workflow id, terminal "
            "reason, evidence) without mutating anything"
        ),
    )
    lifecycle_reconcile.add_argument(
        "--apply",
        action="store_true",
        help="perform exactly the proposed transitions (idempotent)",
    )
    lifecycle_reconcile.add_argument(
        "--stale-with-evidence",
        action="store_true",
        help=(
            "issue #589: bulk-retire mode — close non-terminal workflows "
            "past the TTL whose execution_approvals carry consumed/"
            "invalidated evidence (skips rows active within 7 days; "
            "reason carries a bulk marker; never a remote write)"
        ),
    )
    lifecycle_reconcile.add_argument("--json", action="store_true")

    scan_progress = subcommands.add_parser(
        "scan-progress",
        help=(
            "read-only base-scan research batch progress: completed / "
            "remaining / bounded next batch / blocker (issue #54; never "
            "a remote write)"
        ),
    )
    scan_progress.add_argument(
        "--workflow",
        help="inspect one workflow (default: latest active)",
    )
    scan_progress.add_argument("--json", action="store_true")

    scan_note = subcommands.add_parser(
        "scan-note",
        help=(
            "record one durable research-progress marker "
            "(--candidate --stage started|completed) at the Agent/repo "
            "boundary so a hard-killed scan surfaces its in-flight "
            "candidate/stage in scan-progress (issue #54 R3; local write "
            "only, never a remote write, never a scheduler)"
        ),
    )
    scan_note.add_argument(
        "--workflow",
        required=True,
        help="the workflow whose T-24 research is in progress",
    )
    scan_note.add_argument(
        "--candidate",
        required=True,
        help="the candidate key being researched",
    )
    scan_note.add_argument(
        "--stage",
        required=True,
        choices=("started", "completed"),
        help="marker stage: started before web research, completed after "
        "the research JSON lands",
    )
    scan_note.add_argument("--json", action="store_true")

    k3_dispatch_parser = subcommands.add_parser(
        "k3-dispatch",
        help=(
            "issue #96: deterministically run the k3-on T-24 "
            "specialist delegation batch for one workflow (envelope "
            "→ spawn → validate → promote → ledger, fail-closed)"
        ),
    )
    k3_dispatch_parser.add_argument(
        "--workflow",
        help="the workflow whose T-24 batch to dispatch (default: latest active)",
    )
    k3_dispatch_parser.add_argument(
        "--budget-seconds",
        type=int,
        default=1200,
        help=(
            "per-candidate specialist time budget in seconds (default 1200; "
            "Issue #534: deterministic-drain receipts land at scan-cycle "
            "granularity, end-to-end p95 is ~661s plus drain lag, so the "
            "old 600s floor misjudged successful spawns as timed_out)"
        ),
    )
    k3_dispatch_parser.add_argument(
        "--run-started-at-epoch",
        type=float,
        default=None,
        help=(
            "Issue #116 whole-run budget anchor: epoch seconds recorded "
            "at cron-session start; remaining < 360s (the shared "
            "grace+finalize+min-timeout floor) stops NEW "
            "delegations (fail-closed when omitted)"
        ),
    )
    k3_dispatch_parser.add_argument(
        "--whole-run-budget-seconds",
        type=int,
        default=3600,
        help=(
            "Issue #116 whole-run budget in seconds (default 3600, in "
            "lockstep with the #506 production scan cron timeoutSeconds "
            "3600; the stale 1800 default clamped late-batch spawns "
            "(e.g. 2026-12-10 m006/m012) into false timed_out while the "
            "specialist was still productively running)"
        ),
    )
    k3_dispatch_parser.add_argument(
        "--candidate-key",
        default=None,
        help=(
            "issue #121: single-candidate catch-up mode — dispatch ONLY "
            "this manifest candidate through the sanctioned "
            "envelope/staging/validate/promote producer (the T-2 "
            "dispatcher research_t24 path); never a direct authoritative "
            "write"
        ),
    )
    k3_dispatch_parser.add_argument(
        "--v1s-only",
        action="store_true",
        default=False,
        help=(
            "Issue #548: standalone v1s shadow slot — skip the main-arm "
            "batch and give the v1s phase this invocation's full budget "
            "window (separate cron slot, same guards)"
        ),
    )
    k3_dispatch_parser.add_argument("--json", action="store_true")

    k3_bridge_parser = subcommands.add_parser(
        "k3-bridge",
        help=(
            "issue #487: list pending attributed spawn-bridge requests "
            "for the orchestrating session's drain loop"
        ),
    )
    k3_bridge_parser.add_argument(
        "--run",
        default=None,
        help="manifest run id whose spawn-bridge queue to list",
    )
    k3_bridge_parser.add_argument("--json", action="store_true")

    diagnostics = subcommands.add_parser(
        "diagnostics", help="show structured operations diagnostics"
    )
    diagnostics.add_argument("--open-only", action="store_true")
    diagnostics.add_argument("--json", action="store_true")

    diag_reconcile = subcommands.add_parser(
        "diag-reconcile",
        help=(
            "idempotent t2_recheck_missing diagnostic lifecycle: "
            "resolve terminal evidence, fail-closed ambiguous (exactly "
            "one of --dry-run/--apply; never a remote write)"
        ),
    )
    diag_reconcile.add_argument(
        "--dry-run",
        action="store_true",
        help="list proposals without mutating anything",
    )
    diag_reconcile.add_argument(
        "--apply",
        action="store_true",
        help="perform exactly the proposed transitions (idempotent)",
    )
    diag_reconcile.add_argument("--json", action="store_true")

    quote = subcommands.add_parser("quote", help="refresh one market")
    quote.add_argument("--market", required=True)

    calculate = subcommands.add_parser("calculate", help="build strategy candidates")
    calculate.add_argument("--research", required=True)
    calculate.add_argument("--mode", choices=[mode.value for mode in StrategyMode])

    execute = subcommands.add_parser("execute", help="submit an approved strategy")
    execute.add_argument("--strategy", required=True)
    execute.add_argument("--approve", action="store_true")

    subcommands.add_parser("sync", help="sync remote orders and positions")
    settle = subcommands.add_parser(
        "settle", help="check public resolutions and settle saved strategies"
    )
    settle.add_argument("--market-id")
    subcommands.add_parser(
        "reconcile", help="reconcile project token payouts with wallet activity"
    )
    subcommands.add_parser(
        "preflight-live",
        help="run read-only live account and risk checks",
    )
    preflight_strategy = subcommands.add_parser(
        "preflight-strategy",
        help="preview one strategy with all live gates and no order",
    )
    preflight_strategy.add_argument("--strategy", required=True)

    report = subcommands.add_parser("report", help="write performance report")
    report.add_argument("--days", type=int, default=30)
    report.add_argument("--strategy-key")
    report.add_argument("--strategy-version")

    four_gates = subcommands.add_parser(
        "four-gates",
        help=(
            "KPI four-gate evaluation scorecard (issue #231); READ-ONLY "
            "— evaluates settled canonical samples, writes report "
            "artifacts only"
        ),
    )
    four_gates.add_argument("--db", default=None)
    four_gates.add_argument("--ledgers-db", default=None)
    four_gates.add_argument("--runs-dir", default=None)
    four_gates.add_argument("--bundles-root", default=None)
    four_gates.add_argument("--report", action="store_true")
    four_gates.add_argument("--report-dir", default=None)
    four_gates.add_argument("--json", action="store_true")

    v1l_eval = subcommands.add_parser(
        "v1l-eval",
        help=(
            "#420 V1L: backfill pre-registered G1/G2/G3 eval rows for "
            "settled markets + experiment progress summary; idempotent, "
            "fail-soft, read-only on the DB"
        ),
    )
    v1l_eval.add_argument("--runs-dir", default=None)
    v1l_eval.add_argument("--db", default=None)
    v1l_eval.add_argument("--dry-run", action="store_true")
    v1l_eval.add_argument("--summary-only", action="store_true")
    v1l_eval.add_argument(
        "--json",
        action="store_true",
        help=(
            "compat no-op: v1l-eval ALWAYS emits canonical JSON on "
            "stdout (kept so the cron invocation stays stable)"
        ),
    )

    performance_summary = subcommands.add_parser(
        "performance-summary",
        help=(
            "canonical performance statistics (issue #82); the single "
            "quantitative entry point for daily-review / lessons-learned"
        ),
    )
    performance_summary.add_argument("--json", action="store_true")

    subcommands.add_parser("cancel-all", help="cancel all open remote orders")

    diagnose = subcommands.add_parser(
        "diagnose-leagues",
        help="diagnose public sports discovery and market parsing",
    )
    diagnose.add_argument("--days", type=int, default=30)
    subcommands.add_parser("health", help="check database and operations health")
    db_backup = subcommands.add_parser(
        "db-backup", help="copy the database to a timestamped backup file"
    )
    db_backup.add_argument("--dir", default="backups")
    db_backup.add_argument("--keep", type=int, default=10)
    subcommands.add_parser(
        "strategy-versions", help="list configured strategy definitions"
    )
    promote = subcommands.add_parser(
        "strategy-promote",
        help="promote a strategy version to live in config.toml",
    )
    promote.add_argument("--key", required=True)
    promote.add_argument("--version", required=True)
    retire = subcommands.add_parser(
        "strategy-retire",
        help="retire a strategy version in config.toml",
    )
    retire.add_argument("--key", required=True)
    retire.add_argument("--version", required=True)
    lessons = subcommands.add_parser(
        "lessons",
        help=(
            "lesson confidence registry (issue #215; register is the "
            "only machine ingest)"
        ),
    )
    lessons.add_argument(
        "action",
        nargs="?",
        choices=[
            "validate", "status", "render", "funnel", "scan-drift",
            "register", "emit-domain-insight", "slice-analyze",
            "slice-distill", "injection-audit",
        ],
        default="status",
    )
    lessons.add_argument(
        "--registry",
        default=str(Path("data/lesson-registry")),
    )
    lessons.add_argument("--football-db", default=None)
    lessons.add_argument("--ledgers-db", default=None)
    lessons.add_argument("--all", action="store_true")
    lessons.add_argument(
        "--now",
        default=None,
        help=(
            "#551 slice-analyze: analysis-time as_of (report timestamp, "
            "freeze-window anchor); Elo/xG PIT cutoff is per-market "
            "min(kickoff, decision_ts) and independent of --now"
        ),
    )
    lessons.add_argument(
        "--file",
        default=None,
        help="candidate JSON for 'lessons register' (P1-A, #215)",
    )
    lessons.add_argument("--json", action="store_true")
    lessons.add_argument(
        "--audit",
        action="store_true",
        help="#302 PR-D2: emit-domain-insight dry run (report only, "
             "no registry writes)",
    )
    lessons.add_argument(
        "--attributions-dir",
        default=None,
        help="#302 PR-D2: hindsight attribution zone for "
             "emit-domain-insight",
    )
    lessons.add_argument(
        "--trader-db",
        default=None,
        help="#302 PR-D2: trader.db path (market league metadata); "
             "default = AUTO_POLYMARKET_DB_PATH override or "
             "data/trader.db (P2-1, review)",
    )
    lessons.add_argument(
        "--reports-dir",
        default=None,
        help=(
            "#551 PR-1: slice-analyze report output directory; "
            "default = data/lesson-registry/slice-reports"
        ),
    )
    lessons.add_argument(
        "--run-id",
        default=None,
        help=(
            "#551 PR-1: slice-analyze report filename stem "
            "(<run-id>.json); default = as_of timestamp"
        ),
    )
    lessons.add_argument(
        "--sig-dir",
        default=None,
        help=(
            "#551 PR-2: slice-distill significance report output "
            "directory; default = data/lesson-registry/slice-reports"
        ),
    )
    lessons.add_argument(
        "--league",
        default=None,
        help=(
            "#551 injection-audit: league query for the dry-run lesson "
            "wiring (e.g. eng.1 / ger.1); the candidate competition "
            "league"
        ),
    )
    lessons.add_argument(
        "--scene",
        default=None,
        help=(
            "#551 injection-audit: optional scene filter for domain "
            "lesson matching"
        ),
    )
    subcommands.add_parser(
        "notify",
        help="send a digest of new fills, settlements, and diagnostics",
    )
    return parser


def _dispatch(args: argparse.Namespace, app: Any) -> Any:
    if args.command == "scan":
        return app.scan(hours=args.hours)
    if args.command == "daily-prepare":
        return app.daily_prepare(hours=args.hours)
    if args.command == "daily-finalize":
        return app.daily_finalize(run_id=args.run)
    if args.command == "daily-recheck-prepare":
        return app.daily_recheck_prepare(
            run_id=args.run, hours_before=args.hours_before
        )
    if args.command == "daily-recheck-finalize":
        return app.daily_recheck_finalize(run_id=args.run)
    if args.command == "daily-execute":
        return app.daily_execute(run_id=args.run, approved=args.approve)
    if args.command == "daily-run":
        remote_writes_allowed = (
            args.source != "automation" and not args.read_only
        )
        return app.daily_run(
            workflow_id=args.workflow,
            market_id=args.market,
            source=args.source,
            hours=args.hours,
            remote_writes_allowed=remote_writes_allowed,
            claim_token=getattr(args, "claim_token", None),
        )
    if args.command == "daily-status":
        return app.daily_status(workflow_id=args.workflow)
    if args.command == "daily-approve":
        return app.daily_approve(
            workflow_id=args.workflow,
            strategy_id=args.strategy,
            fingerprint=args.fingerprint,
            phrase=args.phrase,
        )
    if args.command == "daily-auto-execute":
        return app.daily_auto_execute(
            workflow_id=args.workflow,
            market_id=args.market,
            claim_token=getattr(args, "claim_token", None),
        )
    if args.command == "t2-dispatch":
        if args.inspect == args.now:
            raise ValueError("t2-dispatch requires exactly one of --now/--inspect")
        return app.t2_dispatch(
            now_tick=args.now,
            inspect_only=args.inspect,
            batch_size=args.batch_size,
        )
    if args.command == "recovery-dispatch":
        if args.inspect == args.now:
            raise ValueError(
                "recovery-dispatch requires exactly one of --now/--inspect"
            )
        return app.recovery_dispatch(
            now_tick=args.now,
            inspect_only=args.inspect,
        )
    if args.command == "lifecycle-reconcile":
        if args.dry_run == args.apply:
            raise ValueError(
                "lifecycle-reconcile requires exactly one of --dry-run/--apply"
            )
        return app.lifecycle_reconcile(
            dry_run=args.dry_run,
            apply=args.apply,
            stale_with_evidence=args.stale_with_evidence,
        )
    if args.command == "scan-progress":
        return app.scan_progress(workflow_id=args.workflow)
    if args.command == "k3-bridge":
        return app.k3_bridge(run_id=args.run)
    if args.command == "k3-dispatch":
        return app.k3_dispatch(
            workflow_id=args.workflow,
            budget_seconds=args.budget_seconds,
            run_started_at_epoch=args.run_started_at_epoch,
            whole_run_budget_seconds=args.whole_run_budget_seconds,
            candidate_key=args.candidate_key,
            v1s_only=getattr(args, "v1s_only", False),
        )
    if args.command == "scan-note":
        return app.scan_note(
            workflow_id=args.workflow,
            candidate_key=args.candidate,
            stage=args.stage,
        )
    if args.command == "diagnostics":
        return app.diagnostics(open_only=args.open_only)
    if args.command == "diag-reconcile":
        if args.dry_run == args.apply:
            raise ValueError(
                "diag-reconcile requires exactly one of --dry-run/--apply"
            )
        return app.diag_reconcile(dry_run=args.dry_run, apply=args.apply)
    if args.command == "quote":
        return app.quote(market_id=args.market)
    if args.command == "calculate":
        return app.calculate(research_path=args.research, mode=args.mode)
    if args.command == "execute":
        return app.execute(strategy_id=args.strategy, approved=args.approve)
    if args.command == "sync":
        return app.sync()
    if args.command == "settle":
        return app.settle(market_id=args.market_id)
    if args.command == "reconcile":
        return app.reconcile()
    if args.command == "preflight-live":
        return app.preflight_live()
    if args.command == "preflight-strategy":
        return app.preflight_strategy(strategy_id=args.strategy)
    if args.command == "report":
        return app.report(
            days=args.days,
            strategy_key=args.strategy_key,
            strategy_version=args.strategy_version,
        )
    if args.command == "cancel-all":
        return app.cancel_all()
    if args.command == "performance-summary":
        return app.performance_summary()
    if args.command == "diagnose-leagues":
        return app.diagnose_leagues(days=args.days)
    if args.command == "health":
        return app.health()
    if args.command == "db-backup":
        return app.db_backup(backup_dir=args.dir, keep=args.keep)
    if args.command == "strategy-versions":
        return app.strategy_versions()
    if args.command == "strategy-promote":
        return app.strategy_promote(key=args.key, version=args.version)
    if args.command == "strategy-retire":
        return app.strategy_retire(key=args.key, version=args.version)
    if args.command == "notify":
        return app.notify()
    raise ValueError(f"unknown command: {args.command}")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _json_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _background_unavailable(exc: Exception) -> dict[str, Any]:
    return {
        "available": False,
        "error_type": type(exc).__name__,
        "remote_writes_allowed": False,
    }


def _operations_envelope(command: str, value: dict[str, Any]) -> dict[str, Any]:
    payload = dict(value)
    artifact_paths = payload.pop("artifact_paths", payload.pop("artifacts", {}))
    fingerprint = payload.pop(
        "fingerprint", payload.pop("approval_fingerprint", None)
    )
    envelope = {
        "command": command,
        "workflow_id": payload.pop("workflow_id", None),
        "stage": payload.pop("stage", None),
        "status": payload.pop("status", "ok"),
        "required_action": payload.pop("required_action", "none"),
        "artifact_paths": artifact_paths or {},
        "blockers": payload.pop("blockers", []) or [],
        "approval_snapshot": payload.pop("approval_snapshot", None),
        "fingerprint": fingerprint,
        "automation_directives": payload.pop("automation_directives", []) or [],
        "remote_writes_allowed": bool(
            payload.pop("remote_writes_allowed", command == "daily-approve")
        ),
    }
    envelope.update(payload)
    return envelope


def _t2_tail_directive(service, workflow_id: str, candidate_key: str):
    """Issue #127 review P0-3: best-effort T-2 directive for the
    auto-execute tail. Returns ``None`` when the operations service
    cannot resolve one (manual / non-T-2 flow, missing T-24 prep) —
    without a durable T-2 occurrence there is no tail row to finalize."""
    builder = getattr(service, "_t2_directive", None)
    if builder is None:
        return None
    try:
        return builder(workflow_id, candidate_key)
    except LookupError:
        return None


def _validated_approval_context(
    result: AdvanceResult,
) -> tuple[str, datetime] | None:
    if result.required_action != "approve_trade":
        return None
    context = result.approval_context
    if not isinstance(context, dict):
        return None
    strategy_id = context.get("strategy_id")
    candidate_key = context.get("candidate_key")
    lineage = context.get("t24_fingerprint")
    preflight_attempt_id = context.get("preflight_attempt_id")
    preflight_at = context.get("preflight_at")
    if (
        not isinstance(strategy_id, str)
        or not strategy_id
        or not isinstance(candidate_key, str)
        or not candidate_key
        or not isinstance(lineage, str)
        or not lineage.startswith("sha256:")
        or not isinstance(preflight_attempt_id, int)
        or isinstance(preflight_attempt_id, bool)
        or preflight_attempt_id <= 0
        or not isinstance(preflight_at, datetime)
        or preflight_at.tzinfo is None
        or preflight_at.utcoffset() is None
    ):
        return None
    if result.candidate_key is not None and result.candidate_key != candidate_key:
        return None
    preflight = result.preflight
    if isinstance(preflight, dict):
        if preflight.get("strategy_id") != strategy_id:
            return None
        preflight_lineage = preflight.get("t24_fingerprint")
        if preflight_lineage is not None and preflight_lineage != lineage:
            return None
    return strategy_id, preflight_at.astimezone(UTC)


def _json_value(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if callable(getattr(value, "model_dump", None)):
        return _json_value(value.model_dump(mode="json"))
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _json_value(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("JSON timestamps must be timezone-aware")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, str) or value is None or isinstance(value, (bool, int, float)):
        return value
    if hasattr(value, "value"):
        return _json_value(value.value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _latest_market(storage: Storage, market_id: str) -> FootballMarket:
    row = storage.conn.execute(
        """
        SELECT payload_json FROM market_snapshots
        WHERE market_id = ?
        ORDER BY captured_at DESC, id DESC
        LIMIT 1
        """,
        (market_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"market {market_id!r} has no snapshot")
    return FootballMarket.model_validate(json.loads(row["payload_json"]))


def _strategy_id(
    market_id: str, mode: StrategyMode, version: str = "1.0.0"
) -> str:
    version_id = version.replace(".", "_")
    return f"{market_id}-{version_id}-{mode.value}"


def _research_id(research: ResearchAssessment) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    return f"cli-{research.market_id}-{stamp}"


def _format_diagnosis(rows: list[dict[str, Any]]) -> str:
    lines = ["league | discovery | events | eligible | top_rejections"]
    for row in rows:
        rejections = row.get("rejections", {})
        top_rejections = ", ".join(
            f"{reason}:{count}"
            for reason, count in sorted(
                rejections.items(), key=lambda item: (-item[1], item[0])
            )[:3]
        )
        lines.append(
            f"{row['league']} | {row['discovery']} | "
            f"{row['events']} | {row['eligible']} | {top_rejections}"
        )
    return "\n".join(lines)


def _format_live_preflight(report: Any) -> str:
    geo = "blocked" if report.geo_blocked else "allowed"
    account_config = "matched" if report.account_config_matches else "mismatch"
    allowance = report.collateral_allowance
    if allowance is None:
        allowance_text = "unavailable"
    elif allowance >= Decimal("1e18"):
        allowance_text = "unlimited"
    else:
        allowance_text = str(allowance)
    lines = [
        f"live preflight: {'READY' if report.ready else 'BLOCKED'}",
        (
            f"mode={report.execution_mode} geo={geo} "
            f"account_config={account_config}"
        ),
        (
            f"cash={report.cash} position_value={report.position_value} "
            f"equity={report.equity}"
        ),
        (
            f"collateral_allowance={allowance_text} "
            f"open_orders={report.open_orders} positions={report.positions}"
        ),
        (
            f"daily_remaining={report.daily_remaining} "
            f"open_remaining={report.open_remaining} "
            f"next_trade_budget={report.next_trade_budget}"
        ),
        "side_effects=none (no order or cancellation was sent)",
        (
            "note=strategy market, price, tick size, and minimum size "
            "are checked later by execute"
        ),
    ]
    lines.extend(f"blocker={blocker}" for blocker in report.blockers)
    return "\n".join(lines)


def _format_strategy_preflight(report: Any) -> str:
    geo = "blocked" if report.geo_blocked else "allowed"
    account_config = "matched" if report.account_config_matches else "mismatch"
    covered = "+".join(report.covered_outcomes) or "unavailable"
    allowance = report.collateral_allowance
    if allowance is None:
        allowance_text = "unavailable"
    elif allowance >= Decimal("1e18"):
        allowance_text = "unlimited"
    else:
        allowance_text = str(allowance)
    lines = [
        f"strategy preflight: {'READY' if report.ready else 'NO TRADE'}",
        (
            f"strategy={report.strategy_id} mode={report.mode} "
            f"covered={covered}"
        ),
        (
            f"execution_mode={report.execution_mode} geo={geo} "
            f"account_config={account_config}"
        ),
        (
            f"cash={report.cash} equity={report.equity} "
            f"collateral_allowance={allowance_text} "
            f"open_orders={report.open_orders} positions={report.positions}"
        ),
        (
            f"limit_price={report.limit_price} current_ask={report.current_ask} "
            f"tick_size={report.tick_size} min_order_size={report.min_order_size}"
        ),
        (
            f"risk_budget={report.risk_budget} target_size={report.target_size} "
            f"max_loss={report.max_loss} profit_if_hit={report.profit_if_hit}"
        ),
        (
            f"max_loss_fraction={getattr(report, 'max_loss_fraction', None)} "
            f"reference_capital={getattr(report, 'reference_capital', None)} "
            f"cash_reserve={getattr(report, 'cash_reserve', None)}"
        ),
        (
            f"principal={report.principal} "
            f"worst_case_fee={report.worst_case_fee} "
            f"maximum_cost={report.maximum_cost}"
        ),
        (
            f"fee_rate={report.fee_rate} fee_exponent={report.fee_exponent} "
            f"fee_source={report.fee_source}"
        ),
        (
            f"minimum_required_cost={report.minimum_required_cost} "
            f"share_shortfall={report.share_shortfall} "
            f"budget_shortfall={report.budget_shortfall}"
        ),
        "side_effects=none (no order or cancellation was sent)",
    ]
    lines.extend(f"blocker={blocker}" for blocker in report.blockers)
    return "\n".join(lines)
