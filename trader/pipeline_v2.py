"""Issue #110 R1 (PR #118 P0-2): the REAL strategy-v2 forward pipeline.

Before this module the v2 components (ResearchV2 / Market Join / edge
engine / calibration / sizing / ledgers / risk_v2) were a skeleton
with no production caller. This module is the end-to-end caller used
by the daily finalize path when ``config.strategy_v2.enabled`` is on
(default OFF — v1.1.1 behavior is unchanged unless explicitly
enabled):

    market-blind v2 research artifact (fail-closed load)
      -> Market Join (strict snapshot_ts <= decision_ts, P0-3)
      -> freeze forecast ledger row: q_mid/bid/ask/spread +
         selected_outcome at JOIN time (P0-4), lineage-idempotent
      -> counterfactual ledger rows for every priceable outcome
      -> calibration (identity-v0) + conservative blend p_trade
      -> edge engine: net_edge = p_trade - entry_cost, best positive
      -> fractional-Kelly sizing (net_edge <= 0 -> no order)
      -> risk_v2 hard gate (cumulative daily-originated risk,
         per-market aggregate, unresolved cap)
      -> paper fill recorded in the executed ledger (paper only;
         this pipeline can NEVER submit a live order)

Settlement (``settle_v2_market``) backfills ONLY outcomes/scores via
the ledger settlement functions — q fields are structurally frozen at
join time (P0-4).

Scope guards: no scheduler/cron changes, no live execution, no new
abstraction layers — this is wiring, not architecture.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.calibration import ForecastProvenance, IdentityCalibrator, blend_p_trade
from trader.edge_engine import (
    EdgeConfig,
    MarketJoinError,
    compute_edge_records,
    join_market_snapshot,
    select_outcome,
)
from trader.fees import PlatformFeeDescriptor, platform_fee
from trader.ledgers import LedgerStore
from trader.models import FootballMarket, Outcome
from trader.research_v2 import (
    ResearchAssessmentV2,
    current_research_v2_json_schema,
    load_research_v2,
    load_research_v2_payload,
)
from trader.risk_v2 import (
    RiskCapsV2,
    RiskDecisionV2,
    evaluate_risk_v2,
)
from trader.sizing_v2 import SizingConfigV2, size_order_v2
from trader.strategy_versions import ImplementationGeneration

_CALIBRATOR = IdentityCalibrator()

_ZERO = Decimal("0")


@dataclass(frozen=True)
class V2Decision:
    """Outcome of one v2 pipeline run for one market."""

    market_id: str
    status: str  # "paper_order" | "no_edge" | "risk_blocked" | "size_zero"
    selected_outcome: str | None
    reasons: tuple[str, ...]
    net_edge: Decimal | None = None
    size: Decimal | None = None
    max_loss: Decimal | None = None
    forecast_id: int | None = None
    executed_id: int | None = None
    decision_ts: datetime | None = None


class V2PipelineError(Exception):
    """Fail-closed v2 pipeline violation (research/join/authority)."""


def _probs_decimal(research: ResearchAssessmentV2) -> dict[Outcome, Decimal]:
    fp = research.forecast_probabilities
    return {
        Outcome.HOME: fp.home,
        Outcome.DRAW: fp.draw,
        Outcome.AWAY: fp.away,
    }


def _as_str(mapping: dict[Outcome, Decimal]) -> dict[str, Decimal]:
    return {outcome.value: value for outcome, value in mapping.items()}


def run_v2_decision(
    *,
    config: Any,
    storage: Any,
    ledgers: LedgerStore,
    market: FootballMarket,
    research_artifact: Path | ResearchAssessmentV2,
    research_run_id: str,
    provenance: ForecastProvenance,
    decision_ts: datetime,
    snapshot_ts: datetime,
    equity: Decimal,
    snapshot_id: int | None = None,
    research_lineage_id: str | None = None,
    candidate_key: str | None = None,
    min_size: Decimal = Decimal("5"),
    tick_size: Decimal = Decimal("0.01"),
) -> V2Decision:
    """Run the full v2 decision chain for one market (paper only)."""
    v2 = config.strategy_v2

    # R2 (PR #118 P0-1): the pipeline has authority ONLY when the v2
    # strategy generation is explicitly enabled. Default OFF means
    # this entry point is never used — a disabled call fails closed
    # instead of producing a paper_order.
    if not v2.enabled:
        raise V2PipelineError(
            "strategy_v2 is disabled: the v2 decision pipeline has no "
            "authority when config.strategy_v2.enabled is False "
            "(R2 P0-1, fail-closed)"
        )

    # 1. market-blind research artifact (fail-closed)
    if isinstance(research_artifact, Path):
        research = load_research_v2(research_artifact, market.market_id)
    elif isinstance(research_artifact, ResearchAssessmentV2):
        research = research_artifact
    elif isinstance(research_artifact, dict):
        # raw payload: same fail-closed validation as the on-disk path
        research = load_research_v2_payload(research_artifact)
    else:
        raise V2PipelineError(
            "research_artifact must be a path, dict payload, or "
            "ResearchAssessmentV2"
        )
    if research.market_id != market.market_id:
        raise V2PipelineError(
            f"research market_id mismatch: {research.market_id}"
        )

    # 2. Market Join — strict snapshot_ts <= decision_ts (P0-3).
    #    R2 (PR #118 P1-2): the config-driven fee/slippage buffer is
    #    threaded through the WHOLE chain — the same EdgeConfig is
    #    used by the join freshness gate AND compute_edge_records so
    #    a non-default buffer can never silently fall back to 0.01.
    edge_config = EdgeConfig(
        max_snapshot_age_seconds=v2.max_market_snapshot_age_seconds,
        fee_slippage_buffer=v2.fee_slippage_buffer,
    )
    try:
        join = join_market_snapshot(
            research,
            market,
            decision_ts=decision_ts,
            snapshot_ts=snapshot_ts,
            config=edge_config,
        )
    except MarketJoinError as exc:
        raise V2PipelineError(f"market join fail-closed: {exc}") from exc

    # 3. calibration (identity-v0) + conservative blend
    p_raw = _probs_decimal(research)
    p_cal = {
        outcome: _CALIBRATOR.calibrate({o.value: p_raw[o] for o in Outcome})[
            outcome.value
        ]
        for outcome in Outcome
    }
    p_trade = {
        outcome: blend_p_trade(
            p_cal[outcome], join.q_mid[outcome], v2.blend_lambda
        )
        for outcome in Outcome
    }

    # 4. edge engine over ALL of H/D/A (same config-driven buffer)
    records = compute_edge_records(
        research=research,
        join=join,
        p_raw=p_raw,
        p_calibrated=p_cal,
        p_trade=p_trade,
        calibration_version=_CALIBRATOR.version,
        config=edge_config,
    )

    # selection is pre-registered at decision time (P0-5): the
    # best-positive-net-edge outcome, or ranking[0] when none is
    # tradeable — frozen into the forecast ledger BEFORE any result.
    best = select_outcome(records, min_net_edge=v2.min_net_edge)
    if best is not None:
        selected = best.outcome
    else:
        selected = research.derived_ranking()[0]

    # 5. freeze forecast ledger row at join time (P0-4): q/bid/ask/
    # spread/selected_outcome are immutable from here on. R4: the
    # provenance payload carries the EXACT persisted snapshot row id
    # (snapshot identity: quotes + ts + id from ONE row).
    forecast_id = ledgers.record_forecast(
        market_id=market.market_id,
        decision_ts=decision_ts,
        snapshot_ts=join.snapshot_ts,
        snapshot_id=snapshot_id,
        lineage_key=f"{research_run_id}:{market.market_id}",
        p_raw=_as_str(p_raw),
        p_calibrated=_as_str(p_cal),
        calibration_version=_CALIBRATOR.version,
        provenance=provenance.to_payload(),
        q_mid=_as_str(join.q_mid),
        best_bid=_as_str(join.best_bid),
        best_ask=_as_str(join.best_ask),
        spread=_as_str(join.spread),
        selected_outcome=selected.value,
    )

    # 6. counterfactual ledger: every priceable outcome (the full
    #    H/D/A opportunity layer — kept regardless of what either
    #    paper book decides, so min_edge/Kelly/blend-λ can be
    #    replayed without selection bias)
    sizing_config = SizingConfigV2(
        kelly_discount=v2.kelly_discount,
        min_net_edge=v2.min_net_edge,
        max_loss_fraction=v2.max_loss_fraction,
    )
    cf_capture_rows: list[dict[str, str]] = []
    for record in records:
        counterfactual = size_order_v2(
            p_trade=record.p_trade,
            entry_cost=record.entry_cost,
            equity=equity,
            config=sizing_config,
            min_size=min_size,
            tick_size=tick_size,
        )
        cf_capture_rows.append(
            {
                "outcome": record.outcome.value,
                "q_mid": str(join.q_mid[record.outcome]),
                "best_bid": str(join.best_bid[record.outcome]),
                "best_ask": str(join.best_ask[record.outcome]),
                "entry_cost": str(record.entry_cost),
                "spread": str(join.spread[record.outcome]),
                "fees": "0",
                "fees_basis": (
                    "pre_fee_counterfactual_placeholder: execution "
                    "fees are NOT modeled per-row here; the config "
                    f"fee_slippage_buffer={v2.fee_slippage_buffer} "
                    "already debits the edge upstream"
                ),
                "p_raw": str(p_raw[record.outcome]),
                "p_trade": str(record.p_trade),
                "forecast_edge": str(record.forecast_edge),
                "net_edge": str(record.net_edge),
                "size": str(counterfactual.size if counterfactual else 0),
                "stake": str(counterfactual.max_loss if counterfactual else 0),
            }
        )
        ledgers.record_counterfactual(
            market_id=market.market_id,
            decision_ts=decision_ts,
            snapshot_ts=join.snapshot_ts,
            snapshot_id=snapshot_id,
            lineage_key=f"{research_run_id}:{market.market_id}:{record.outcome.value}",
            outcome=record.outcome.value,
            q_mid=_as_str(join.q_mid),
            best_bid=_as_str(join.best_bid),
            best_ask=_as_str(join.best_ask),
            entry_cost=record.entry_cost,
            p_raw=_as_str(p_raw),
            p_trade=_as_str(p_trade),
            forecast_edge=record.forecast_edge,
            net_edge=record.net_edge,
            counterfactual_size=(
                counterfactual.size if counterfactual else _ZERO
            ),
            counterfactual_stake=(
                counterfactual.max_loss if counterfactual else _ZERO
            ),
        )

    # PR-C (#236): passive replay-bundle capture at decision-freeze
    # time (fail-open — capture NEVER blocks the trading path).
    cap = None  # #236 PR-C3: begun capture; None until/unless assembly succeeds
    try:
        from trader.replay.pipeline_hooks import begin_v2_decision_capture

        def _m(mapping: dict) -> dict[str, str]:
            return {
                k.value if hasattr(k, "value") else k: str(v)
                for k, v in mapping.items()
            }

        _dec_iso = decision_ts.isoformat()
        _kick = getattr(market, "kickoff_utc", None)
        _snap_id = (
            snapshot_id
            if snapshot_id is not None
            else (provenance.market_snapshot_id or 0)
        )
        _lineage = f"{research_run_id}:{market.market_id}"
        _zero = {"home": "0", "draw": "0", "away": "0"}
        cap = begin_v2_decision_capture(
            research_run_id=research_run_id,
            market_id=market.market_id,
            lineage_key=_lineage,
            decision_at=_dec_iso,
            decision_cutoff=(
                _kick.isoformat() if _kick is not None else _dec_iso
            ),
            research_regime=(
                # #236 review P2-3: TRUTHFUL regime from the delegation
                # receipt lineage (never a hardcoded "B"); unknown
                # lineage is recorded as "unknown", not guessed.
                getattr(provenance, "research_regime", None)
                or "unknown"
            ),
            repo_sha=(provenance.code_revision or "0" * 40),
            workflow_id=None,
            candidate_key=candidate_key,
            # #249 R1 P0-1: bind the sidecar of the WINNING physical
            # occurrence (final delegation receipt lineage), never a
            # stale dispatch/attempt's sidecar.
            dispatch_id=provenance.dispatch_id,
            attempt=provenance.attempt,
            # #249 R1 P0-2 (option b, honest downgrade): the
            # strategy-identity roles below are hand-assembled at
            # decision-freeze time; #236 PR-C3 defers the finalize to
            # the decision-path exit so the post-gate exact upgrade
            # can bind the gate-consumed state when the gates ran.
            # Without that evidence the bundle honestly stays
            # capture_level=assembled_partial.
            research_json=research.model_dump_json().encode(),
            forecast_payload=__import__("json").dumps(
                {
                    "market_id": market.market_id,
                    "snapshot_id": _snap_id,
                    "decision_at": _dec_iso,
                    "lineage_key": _lineage,
                    "p_raw": _m(p_raw),
                    "p_calibrated": _m(p_cal),
                    "q_mid": _m(join.q_mid),
                    "best_bid": _m(join.best_bid),
                    "best_ask": _m(join.best_ask),
                    "spread": _m(join.spread),
                    "fees": _zero,
                    "fees_basis": (
                        "pre_fee_placeholder: paper execution fees "
                        "are charged by the shared platform_fee model "
                        "at fill time, not at forecast time"
                    ),
                }
            ).encode(),
            counterfactual_rows=cf_capture_rows,
            market_snapshot={
                "market_id": market.market_id,
                "snapshot_id": _snap_id,
                "quotes": [
                    {
                        "outcome": o.value,
                        "q_mid": str(join.q_mid[o]),
                        "best_bid": str(join.best_bid[o]),
                        "best_ask": str(join.best_ask[o]),
                    }
                    for o in (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)
                ],
            },
            snapshot_id=_snap_id,
            config_bytes=__import__("json").dumps(
                {
                    "config_revision": provenance.config_revision,
                    "kelly_discount": str(v2.kelly_discount),
                    "blend_lambda": str(v2.blend_lambda),
                    "min_net_edge": str(v2.min_net_edge),
                    "max_loss_fraction": str(v2.max_loss_fraction),
                    "max_market_snapshot_age_seconds": (
                        v2.max_market_snapshot_age_seconds
                    ),
                    "fee_slippage_buffer": str(v2.fee_slippage_buffer),
                    "paper_fee_rate": str(v2.paper_fee_rate),
                    "paper_fee_exponent": str(v2.paper_fee_exponent),
                    "paper_fee_taker_only": v2.paper_fee_taker_only,
                }
            ).encode(),
            strategy_bytes=__import__("json").dumps(
                {
                    "strategy": "football_1x2_bounded_loss",
                    "research_schema_version": (
                        provenance.research_schema_version
                    ),
                }
            ).encode(),
            sizing_bytes=__import__("json").dumps(
                {
                    "min_size": str(min_size),
                    "tick_size": str(tick_size),
                    "kelly_discount": str(v2.kelly_discount),
                }
            ).encode(),
            risk_snapshot_bytes=__import__("json").dumps(
                {"equity": str(equity), "max_loss_fraction": str(v2.max_loss_fraction)}
            ).encode(),
            # #249 R1 P0-2: REAL research schema bytes (the exact
            # v2 contract schema the validated research was checked
            # against), not a handwritten placeholder.
            calibration_version=provenance.calibration_version,
            research_schema_bytes=__import__("json").dumps(
                current_research_v2_json_schema(), sort_keys=True
            ).encode(),
            # #236 PR-C2: the remaining Gate-0 roles are resolved
            # INSIDE the hook from durable evidence (delegation
            # receipt, raw producer response sidecar, feature
            # snapshot evidence chain, envelope context manifest,
            # producer-session retrieval bytes) — no further payload
            # threading needed here. #236 PR-C3: the finalize is
            # deferred to the decision-path exit (exact upgrade on
            # gate-consumed paths).
        )
    except Exception:  # noqa: BLE001 — capture must never block trades
        import logging

        logging.getLogger(__name__).exception(
            "replay bundle capture failed (fail-open)"
        )
        # #249 R1 P1-5: even an unexpected hook crash is journaled
        # durably (best-effort; the journal write itself must never
        # raise into the trading path).
        try:
            from trader.replay.pipeline_hooks import record_capture_failure

            record_capture_failure(
                runs_dir=Path(__file__).resolve().parent.parent / "runs",
                run_id=research_run_id,
                bundle_id="unknown",
                lineage_key=f"{research_run_id}:{market.market_id}",
                market_id=market.market_id,
                reason_code="capture_hook_exception",
                detail="run_v2_decision capture hook raised unexpectedly",
            )
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception(
                "capture failure journal write failed (fail-open)"
            )

    # #236 PR-C3: deferred finalize at the decision-path exit.
    # fail-open like the begin hook; the exact upgrade happens only
    # on gate-consumed paths (see _gate_state below).
    # once-guard (#236 PR-C3 review P1-2): a breaker fail-closed
    # finalizes its OWN honest gate-state before raising — this flag
    # keeps the generic except handler from double-finalizing.
    _capture_finalized_once: bool = False

    def _finalize_capture(gate_state: dict | None = None) -> None:
        # #236 PR-C3 review P1-2: a breaker fail-closed now finalizes
        # its OWN honest gate-state before raising — guard so the
        # generic except below can never double-finalize the capture.
        nonlocal _capture_finalized_once
        if _capture_finalized_once:
            return
        _capture_finalized_once = True
        if cap is None:
            return
        try:
            from trader.replay.pipeline_hooks import (
                finalize_v2_decision_capture,
            )

            finalize_v2_decision_capture(
                cap,
                runs_dir=Path(__file__).resolve().parent.parent / "runs",
                research_run_id=research_run_id,
                lineage_key=f"{research_run_id}:{market.market_id}",
                market_id=market.market_id,
                gate_state=gate_state,
            )
        except Exception:  # noqa: BLE001 — capture never blocks trades
            import logging

            logging.getLogger(__name__).exception(
                "replay capture finalize failed (fail-open)"
            )

    # 7. executable gate: no positive net edge -> no order, data kept
    if best is None:
        _finalize_capture()
        return V2Decision(
            market_id=market.market_id,
            status="no_edge",
            selected_outcome=selected.value,
            reasons=("no outcome has positive net edge",),
            forecast_id=forecast_id,
            decision_ts=decision_ts,
        )

    # 8. fractional-Kelly sizing
    sized = size_order_v2(
        p_trade=best.p_trade,
        entry_cost=best.entry_cost,
        equity=equity,
        config=sizing_config,
        min_size=min_size,
        tick_size=tick_size,
    )
    if sized is None:
        _finalize_capture()
        return V2Decision(
            market_id=market.market_id,
            status="size_zero",
            selected_outcome=selected.value,
            reasons=("sizing produced no valid order (edge/minimums)",),
            net_edge=best.net_edge,
            forecast_id=forecast_id,
            decision_ts=decision_ts,
        )

    # #236 PR-C3 (P0-2): the exact gate-consumed state, serialized at
    # the consumption point inside THIS synchronous decision call —
    # only when this occurrence actually walked the gates (a
    # commitment-recovery retry did NOT; its bundle honestly stays
    # assembled_partial with the ORIGINAL lineage's bundle carrying
    # the exact state).
    # #236 PR-C3 review P3-1: holder for the REAL breaker values
    # observed at the consumption point (late-bound by _gate_state);
    # pre-gate default is the fail-open ok triple.
    breaker_ok: bool = True
    breaker_reason: str | None = None
    breaker_generation: str | None = None
    # #236 PR-C3 review P1-2: the risk-gate verdict (with the three
    # used exposures it actually consumed) is late-bound too — None
    # until the gate really ran (a breaker block honestly serializes
    # risk_not_run_due_to_breaker instead of a fabricated verdict).
    risk_decision: RiskDecisionV2 | None = None

    def _gate_state(execution: dict | None = None) -> dict | None:
        if _commitment_recovery:
            return None
        risk_not_run = risk_decision is None
        state: dict = {
            "schema_version": 1,
            "stage": (
                "breaker_blocked" if risk_not_run else "post_gate"
            ),
            "gate_consumed": True,
            "commitment_recovery": False,
            "orders_today": orders_today,
            "circuit_breaker": {
                "ok": bool(breaker_ok),
                "reason": breaker_reason,
                "generation": (
                    breaker_generation
                    if breaker_generation is not None
                    else ImplementationGeneration.EDGE_SIZED_V2.value
                ),
            },
            "risk_caps": {
                "per_market_cap_usd": str(v2.per_market_cap_usd),
                "daily_originated_cap_usd": str(
                    v2.daily_originated_cap_usd
                ),
                "unresolved_cap_usd": str(v2.unresolved_cap_usd),
            },
            "selected_outcome": selected.value,
            "net_edge": str(best.net_edge),
            "equity": str(equity),
            "sized_order": {
                "size": str(sized.size),
                "max_loss": str(sized.max_loss),
                "p_trade": str(best.p_trade),
                "entry_cost": str(best.entry_cost),
            },
        }
        if risk_not_run:
            # #236 PR-C3 review P1-2: a breaker fail-closed is a REAL,
            # deterministic gate outcome — serialize it honestly
            # (no fabricated risk verdict; the contract accepts this
            # shape instead of treating the block as a gate crash).
            state["risk_not_run_due_to_breaker"] = True
        else:
            state["risk_decision"] = {
                "ok": bool(risk_decision.ok),
                "reasons": list(risk_decision.reasons),
            }
            # #236 PR-C3 review P1-2: the three used exposures the
            # risk gate really aggregated at the consumption point
            # (returned by evaluate_risk_v2 on the SAME verdict —
            # never re-queried/rebuilt after the gate). A state
            # without these cannot honestly claim FULL.
            state["risk_exposure"] = {
                "market_used": str(risk_decision.market_used),
                "daily_used": str(risk_decision.daily_used),
                "unresolved_used": str(risk_decision.unresolved_used),
            }
        if execution is not None:
            state["execution"] = execution
        return state

    # #236 PR-C3: the gates below consume real risk state — any
    # crash still finalizes the capture (honest assembled_partial)
    # before re-raising; no decision loses its bundle to a gate
    # exception, and capture never blocks the trading path.
    try:
        # R10 (final review blocker): recovery-first retry. A retry of
        # the SAME deterministic lineage whose canonical commitment is
        # ALREADY on the books (commitment landed, Executed projection
        # crashed) must NOT re-run the risk/count gates against itself —
        # the existing commitment already consumed them, and re-evaluating
        # would double-count the max_loss (amount-cap false block) and
        # trip the 200/day breaker at the high-water mark. Existence +
        # canonical paper identity are verified here; the FULL immutable
        # content verification (and fail-closed drift rejection) stays in
        # record_v2_paper_commitment. Only a DISTINCT new lineage walks
        # the gates below.
        from trader.paper_execution import existing_paper_order
        from trader.strategy_versions import EDGE_SIZED_V2_ID_PREFIX

        lineage_key = f"{research_run_id}:{market.market_id}:{selected.value}"
        _existing_order = existing_paper_order(
            storage,
            idempotency_key=f"{EDGE_SIZED_V2_ID_PREFIX}{lineage_key}",
        )
        if _existing_order is not None and (
            _existing_order["status"] != "PAPER"
            or not str(_existing_order["remote_order_id"] or "").startswith(
                "paper-"
            )
        ):
            raise V2PipelineError(
                f"existing order for v2 lineage {lineage_key!r} is not a "
                "canonical paper commitment (recovery verify failed)"
            )
        _commitment_recovery = _existing_order is not None
        if not _commitment_recovery:
            # R5 (PR #118 P1-3): the generation-scoped operational breaker
            # REALLY guards the v2 paper book — order count is not an economic
            # gate (risk_v2 below owns that), it is the runaway kill switch:
            # duplicate submissions / scheduler loops / strategy explosion
            # fail CLOSED with a durable diagnostic.
            from trader.risk_v2 import (
                check_order_circuit_breaker,
                generation_order_count,
            )

            orders_today = generation_order_count(
                storage,
                decision_ts.date(),
                generation=ImplementationGeneration.EDGE_SIZED_V2.value,
            )
            breaker_ok, breaker_reason = check_order_circuit_breaker(
                "paper", orders_today=orders_today
            )
            breaker_generation = ImplementationGeneration.EDGE_SIZED_V2.value
            if not breaker_ok:
                try:
                    storage.record_audit(
                        "order_circuit_breaker",
                        {
                            "book": "edge_sized_v2_paper",
                            "orders_today": orders_today,
                            "reason": breaker_reason,
                        },
                        decision_ts,
                    )
                except Exception:  # noqa: BLE001 — diagnostic best-effort
                    pass
                # #236 PR-C3 review P1-2: a breaker fail-closed is a
                # REAL deterministic gate outcome — finalize the honest
                # breaker-blocked gate-state (risk_not_run_due_to_breaker)
                # BEFORE raising, so the block is exactly replayable
                # instead of degrading to an opaque "gate crashed"
                # partial. The once-guard keeps the generic except
                # below from double-finalizing.
                _finalize_capture(_gate_state())
                raise V2PipelineError(
                    "v2 paper book operational circuit breaker fail-closed: "
                    f"{breaker_reason}"
                )

            # 9. risk v2 hard gate (fail-closed, pre-submit authority).
            #    R4: the evaluation is GENERATION-SCOPED — only EDGE_SIZED_V2
            #    commitments consume the v2 challenger book, so the v1/v2
            #    head-to-head can never depend on execution order.
            caps = RiskCapsV2(
                per_market_cap_usd=v2.per_market_cap_usd,
                daily_originated_cap_usd=v2.daily_originated_cap_usd,
                unresolved_cap_usd=v2.unresolved_cap_usd,
            )
            risk_decision = evaluate_risk_v2(
                storage,
                market_id=market.market_id,
                proposed_max_loss=sized.max_loss,
                day=decision_ts.date(),
                caps=caps,
                generation=ImplementationGeneration.EDGE_SIZED_V2.value,
            )
            if not risk_decision.ok:
                _finalize_capture(_gate_state())
                return V2Decision(
                    market_id=market.market_id,
                    status="risk_blocked",
                    selected_outcome=selected.value,
                    reasons=risk_decision.reasons,
                    net_edge=best.net_edge,
                    size=sized.size,
                    max_loss=sized.max_loss,
                    forecast_id=forecast_id,
                    decision_ts=decision_ts,
                )

        # 10. v2 paper execution — SAME-CALIBER semantics as the v1
        # paper path (R4): the fill is the executable best ask observed
        # at decision time and the fee is computed by the SHARED
        # platform-fee model (``trader.fees.platform_fee``) from the
        # config-declared descriptor — never a hand-assumed fee=0. The
        # paper fill is projected into the executed ledger ONLY AFTER the
        # canonical commitment lands: an authority write failure must
        # never leave an "executed" analysis row without its order.
        fill_price = best.best_ask
        paper_fee = platform_fee(
            PlatformFeeDescriptor(
                rate=v2.paper_fee_rate,
                exponent=v2.paper_fee_exponent,
                taker_only=v2.paper_fee_taker_only,
            ),
            price=fill_price,
            shares=sized.size,
            liquidity_role="taker",
        )
        # R2 (PR #118 P0-3): single risk SSOT — the paper execution ALSO
        # lands a canonical strategy/order/risk commitment (with the
        # REGISTERED EDGE_SIZED_V2 generation) in trader.db, which is
        # exactly what the generation-scoped risk_v2 authority reads.
        # Without this, consecutive v2 orders would be invisible to each
        # other and the caps could be pierced. The ledgers.db rows stay
        # as an analysis projection.
        storage.record_v2_paper_commitment(
            market=market,
            research_payload_json=research.model_dump_json(),
            market_id=market.market_id,
            research_run_id=research_run_id,
            lineage_key=lineage_key,
            decision_ts=decision_ts,
            snapshot_ts=join.snapshot_ts,
            outcome=selected.value,
            size=sized.size,
            entry_cost=best.entry_cost,
            net_edge=best.net_edge,
            max_loss=sized.max_loss,
            fill_price=fill_price,
            fee=paper_fee,
            snapshot_id=snapshot_id,
            research_lineage_id=research_lineage_id,
        )
        executed_id = ledgers.record_executed(
            market_id=market.market_id,
            decision_ts=decision_ts,
            snapshot_ts=join.snapshot_ts,
            snapshot_id=snapshot_id,
            lineage_key=lineage_key,
            outcome=selected.value,
            planned_entry_cost=best.entry_cost,
            net_edge=best.net_edge,
            size=sized.size,
            fill_price=fill_price,
            fee=paper_fee,
        )
        _finalize_capture(
            _gate_state(
                {
                    "fill_price": str(fill_price),
                    "fee": str(paper_fee),
                    "size": str(sized.size),
                    "max_loss": str(sized.max_loss),
                    "executed_id": executed_id,
                    "lineage_key": lineage_key,
                }
            )
        )
        return V2Decision(
            market_id=market.market_id,
            status="paper_order",
            selected_outcome=selected.value,
            reasons=(),
            net_edge=best.net_edge,
            size=sized.size,
            max_loss=sized.max_loss,
            forecast_id=forecast_id,
            executed_id=executed_id,
            decision_ts=decision_ts,
        )
    except Exception:
        # honest degrade: the gates crashed mid-consumption — the
        # bundle is finalized assembled_partial (never a fake exact)
        # and the original exception propagates untouched.
        _finalize_capture()
        raise



def settle_v2_market(
    ledgers: LedgerStore,
    *,
    market_id: str,
    winning_outcome: str,
    bundle_store_root: str | Path | None = None,
    lesson_registry_root: str | Path | None = None,
) -> dict[str, list[int]]:
    """Settle every unsettled v2 ledger row for a resolved market.

    Settlement writes ONLY outcome/score/P&L fields: the frozen
    decision-time q fields can never change here (P0-4).
    """
    settled = {
        "forecast": ledgers.unsettled_forecast_ids(market_id),
        "counterfactual": ledgers.unsettled_counterfactual_ids(market_id),
        "executed": ledgers.unsettled_executed_ids(market_id),
    }
    # #249 R1 P1-4: settlement labels are appended ONLY AFTER every
    # settle call below has committed — a mid-settlement failure or
    # crash leaves ZERO labels (the chain never claims unsettled
    # ids), and the append is idempotent per exact settled-id set
    # (retried settlement of the same ids appends no duplicate).
    for forecast_id in settled["forecast"]:
        ledgers.settle_forecast(
            forecast_id=forecast_id, winning_outcome=winning_outcome
        )
    for counterfactual_id in settled["counterfactual"]:
        ledgers.settle_counterfactual(
            counterfactual_id=counterfactual_id,
            winning_outcome=winning_outcome,
        )
    for executed_id in settled["executed"]:
        row = ledgers.executed_records(id=executed_id)[0]
        hit = row["outcome"] == winning_outcome
        size = Decimal(row["size"])
        fill = Decimal(row["fill_price"] or row["planned_entry_cost"])
        fee = Decimal(row["fee"] or "0")
        cost = fill * size
        pnl = (size - cost - fee) if hit else -(cost + fee)
        ledgers.settle_executed(
            executed_id=executed_id,
            winning_outcome=winning_outcome,
            realized_pnl=pnl,
        )
    try:  # PR-C (#236): post-game label append (fail-open, isolated)
        # — but strictly AFTER the ledgers committed (#249 R1 P1-4).
        #
        # #249 R2 P1-2 / R3 P1-2: the label's ``settled_ids`` is the
        # COMPLETE settled set DERIVED FROM LEDGER STATE — not the
        # pre-settle "unsettled" diff — and (#249 R3 P1-2) filtered
        # to the bundle's EXACT manifest lineage. The three settle
        # calls above each commit independently (not one
        # transaction), so a diff-based label would (a) permanently
        # omit ids committed by an earlier partially-failed round and
        # (b) append a SECOND, empty label when a fully-settled
        # market is settled again. State-derived, lineage-scoped
        # labels fix both: the idempotency key is the sorted,
        # complete settled set of THIS lineage; a lineage with no
        # settled rows (or no rows ever) appends NOTHING.
        import json as _json
        import logging as _logging
        from pathlib import Path as _P

        from trader.replay.pipeline_hooks import capture_settlement_label

        _root = (
            _P(bundle_store_root)
            if bundle_store_root is not None
            else _P(__file__).resolve().parent.parent / "data"
        )
        _bundles = _root / "replay-bundles"
        if _bundles.is_dir():
            for _bd in sorted(_bundles.iterdir()):
                _mf = _bd / "manifest.json"
                if not (_bd.is_dir() and _mf.is_file()):
                    continue
                try:
                    _man = _json.loads(_mf.read_bytes())
                except (OSError, ValueError):
                    continue
                if _man.get("market_id") != market_id:
                    continue
                # #249 R3 P1-2: EXACT-LINEAGE label attribution. The
                # market-wide settled set is broadcast to EVERY bundle
                # of the market here — with T24/T2 lineages, multiple
                # runs or multiple candidates on one market each label
                # would claim other lineages' decision ids. Instead each
                # bundle is labeled ONLY with the settled ids whose
                # ledger rows belong to the MANIFEST's lineage
                # (forecast: exact lineage_key; counterfactual/executed:
                # the outcome-suffixed extension of it, never a bare prefix).
                _lk = _man.get("lineage_key")
                if not _lk:
                    _logging.getLogger(__name__).warning(
                        "bundle %s carries no lineage_key — cannot "
                        "attribute settled ids precisely; NO label "
                        "appended (#249 R3 P1-2)",
                        _bd.name,
                    )
                    continue
                _lineage_settled = {
                    "forecast": ledgers.settled_forecast_ids(
                        market_id, lineage_key=_lk
                    ),
                    "counterfactual": ledgers.settled_counterfactual_ids(
                        market_id, lineage_key=_lk
                    ),
                    "executed": ledgers.settled_executed_ids(
                        market_id, lineage_key=_lk
                    ),
                }
                if not any(_lineage_settled.values()):
                    continue  # this lineage has zero settled rows
                capture_settlement_label(
                    store_root=_root,
                    bundle_id=_bd.name,
                    label={
                        "winning_outcome": winning_outcome,
                        "settled_ids": _lineage_settled,
                    },
                    idempotent=True,
                )
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception(
            "settlement label capture failed (fail-open)"
        )
    # #253: V2 shadow retrospective — after the ledgers committed,
    # the settled samples feed the hindsight lesson emission into the
    # #215 registry (register is the only machine ingest; the emitted
    # lessons are RAW hypotheses for later validation). Fail-open and
    # strictly AFTER settlement: a registry problem can never block
    # or roll back settlement.
    try:
        from trader.lessons.hindsight_v2 import emit_v2_hindsight_lessons
        from trader.lessons.registry import DEFAULT_REGISTRY_ROOT

        emit_v2_hindsight_lessons(
            lesson_registry_root
            if lesson_registry_root is not None
            else DEFAULT_REGISTRY_ROOT,
            ledgers.path,
        )
    except Exception:  # noqa: BLE001 — fail-open, never block
        import logging

        logging.getLogger(__name__).exception(
            "v2 hindsight lesson emission failed (fail-open)"
        )
    return settled


class StrategyV2SettlementHook:
    """Bridge the v1 SettlementService to the v2 ledgers + commitments.

    Wired in ``SettlementService.settle(..., strategy_v2_settlement=...)``
    — invoked only when ``config.strategy_v2.enabled``; default None
    keeps the v1.1.1 settlement path byte-for-byte unchanged.
    """

    def __init__(self, config: Any, ledgers: LedgerStore, storage: Any = None) -> None:
        self.config = config
        self.ledgers = ledgers
        self.storage = storage

    def on_market_resolved(self, market_id: str, winning_outcome: str) -> None:
        if not self.config.strategy_v2.enabled:
            return
        settle_v2_market(
            self.ledgers, market_id=market_id, winning_outcome=winning_outcome
        )
        if self.storage is not None:
            # release the v2 paper exposure from the generation's
            # UNRESOLVED book; the daily-originated budget is never
            # released (#110 §8.2)
            self.storage.resolve_v2_commitments(
                market_id,
                winning_outcome=winning_outcome,
                resolved_at=datetime.now(UTC),
            )
        # R4 (PR #118 P1-3): regenerate the v1-vs-v2 head-to-head
        # report from the REAL forward data after every resolution —
        # the promotion loop reads this artifact, not unit tests.
        if self.storage is not None:
            from trader.promotion_metrics_v2 import head_to_head_report

            # #126 Phase D (review P3-2 fix): the regime boundary is
            # 固化 in config (research_regime_b_effective) — the
            # report segments regime-A legacy vs regime-B cohorts at
            # that instant instead of defaulting everything to A.
            boundary_raw = getattr(
                self.config.strategy_v2,
                "research_regime_b_effective",
                None,
            )
            regime_boundary = (
                datetime.fromisoformat(boundary_raw)
                if boundary_raw
                else None
            )
            report = head_to_head_report(
                self.storage,
                self.ledgers,
                regime_boundary=regime_boundary,
            )
            path = self.ledgers.path.with_name("head-to-head.json")
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            tmp.replace(path)
