import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError, model_validator

from trader import quote_freshness
from trader.models import (
    FootballMarket,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.research import ResearchError, load_research
from trader.research_guidance import competition_research_guidance
from trader.risk import strategy_expiry
from trader.ledgers import DEFAULT_LEDGERS_PATH, LedgerStore
from trader.risk_v2 import (
    check_idempotency_skip_circuit_breaker,
    idempotency_skip_count,
)
from trader.strategy_versions import (
    EDGE_SIZED_V2_DEFINITION,
    STRATEGY_KEY,
    build_versioned_candidate,
    research_blockers_for_definition,
    strategy_code_revision,
)


logger = logging.getLogger(__name__)


def v2_sampling_enabled(config: Any) -> bool:
    """Resolve the dual-paper generation flag for a finalize pass.

    R2/R7 (PR #118): resolved BEFORE any fast path can return — an
    existing plan alone is NOT the completion marker when the v2 pass
    has not landed its artifact yet.

    #415 (per #110 final adjudication 2026-10-16): a RETIRED V2
    challenger must never sample new paper decisions — fail-closed on
    the definition lifecycle SSOT regardless of ``strategy_v2.enabled``.
    """
    return bool(
        getattr(config, "strategy_v2", None) and config.strategy_v2.enabled
    ) and (EDGE_SIZED_V2_DEFINITION.lifecycle is not StrategyLifecycle.RETIRED)

BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")
RUN_ID_FORMAT = "%Y%m%dT%H%M%SZ"
RUN_ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z$")

#: Issue #54: maximum unfinished T-24 candidates one base scan occurrence
#: is handed for research (the bounded occurrence batch). The 8/15
#: incident showed a full 23-candidate manifest physically cannot fit in
#: one 600–900s gateway occurrence (the lone success ran 898s/900s), so
#: an occurrence must be bounded and the remainder must survive as
#: durable work for later occurrences. Eight candidates keeps the
#: research phase around ~350–450s at the observed ~39s/candidate pace,
#: leaving headroom in the shortest (600s) occurrence for sync, health,
#: finalize, and reporting; 23 candidates then converge in three base
#: occurrences (t₀ → t₀+12h → t₀+24h on the cadence below), well inside
#: the 48-hour scan horizon. Consumed by ``scan_batch_view`` and mirrored
#: in the research brief / scan prompt contract.
SCAN_RESEARCH_BATCH_LIMIT = 8

#: Issue #54 R2 (review 4943983201 blocker 2): the single authoritative
#: production base-scan cadence — one fixed base occurrence every twelve
#: hours at Beijing 08:00/20:00. Exactly ONE cadence contract exists:
#: this constant drives the deadline tier of ``rank_research_candidates``
#: (a candidate whose usable cutoff falls before the NEXT occurrence is
#: served ahead of stronger-leadership later-kickoff siblings), and it
#: must match ``BASE_AUTOMATION_RRULE`` (trader/automation.py), the
#: production cron job (openclaw/cron/cron-manifest.yaml, ``0 8,20 * * *``
#: Asia/Shanghai), and docs/scheduling.md. The gateway job update is an
#: operator-side deployment step, same as the #55 dispatcher
#: registration. Do not solve deadline pressure by raising the 600/900s
#: timeout or reintroducing dynamic T-2 cron/one-shots.
BASE_SCAN_SLOT_INTERVAL = timedelta(hours=12)

#: Issue #35 R5 (review 4959356522 P0-1): the canonical production Base
#: scan horizon. The fixed 12h base scan occurrence runs
#: ``daily-run --source automation --hours 48 --read-only --json``
#: (openclaw/prompts/scan-12h.md step 3), so this constant owns the CLI
#: ``--hours`` default AND the Base recovery-dispatch resume fallback.
#: Base recovery must NEVER derive its horizon from ``trading.t2_hours``
#: (the T-2 horizon, normally 2): resuming a Base workflow with 2h would
#: shrink prepare_t24's candidate universe from 48h to 2h and silently
#: defeat #54's Base checkpoint semantics.
BASE_SCAN_HORIZON_HOURS = 48


class DailyQuote(BaseModel):
    outcome: Outcome
    yes_token_id: str
    no_token_id: str | None
    best_bid: Decimal | None
    best_ask: Decimal | None
    no_bid: Decimal | None
    no_ask: Decimal | None
    yes_spread: Decimal | None
    no_spread: Decimal | None
    min_order_size: Decimal | None
    tick_size: Decimal | None


class DailyCandidate(BaseModel):
    candidate_key: str
    market_id: str
    event_id: str
    question: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    kickoff_beijing: datetime
    rules: str
    rules_verified: bool
    quotes: tuple[DailyQuote, ...]


class DailyManifest(BaseModel):
    run_id: str
    created_at: datetime
    horizon_hours: int
    candidates: tuple[DailyCandidate, ...]


class DailyStrategyComparison(BaseModel):
    strategy_id: str
    strategy_key: str = "football_1x2_coverage"
    strategy_version: str = "1.0.0"
    lifecycle: StrategyLifecycle = StrategyLifecycle.LIVE
    mode: StrategyMode
    ready: bool
    covered_outcomes: tuple[Outcome, ...]
    excluded_outcome: Outcome | None
    token_id: str | None
    limit_price: Decimal | None
    current_ask: Decimal | None
    min_order_size: Decimal | None
    minimum_required_cost: Decimal | None
    risk_budget: Decimal | None
    target_size: Decimal | None
    max_loss: Decimal | None
    profit_if_hit: Decimal | None
    blockers: tuple[str, ...]
    max_loss_fraction: Decimal | None = None
    risk_budget_multiplier: Decimal | None = None
    reference_capital: Decimal | None = None
    cash_reserve: Decimal | None = None


#: Issue #658 first slice: the closed set of observable evidence lanes
#: a T-24 confirmation condition may reference. The T-40~T-30 live gate
#: (``trader/football/live_gate.py``) re-checks contingent conditions
#: against exactly these warehouse observation lanes; an unknown key
#: fails contract validation (never silently re-targeted).
CONFIRMATION_EVIDENCE_KEYS = frozenset({"lineups", "injuries", "weather"})


class ConfirmationCondition(BaseModel):
    """#658: one researcher-declared live confirmation condition.

    A T-24 contingent decision may attach explicit conditions the
    T-40~T-30 live gate re-checks against point-in-time warehouse
    observations (confirmed starters, an injuries addition/removal vs
    the T-24 baseline, venue weather). ``severity`` is the preset
    action when the condition is VIOLATED on observable evidence; a
    condition whose evidence lane is MISSING at decision time can
    never abstain — the live gate's iron rule downgrades instead
    (#658: 数据缺口只降级不弃权).
    """

    condition_id: str
    description: str
    severity: str = "downgrade"
    evidence_key: str

    @model_validator(mode="after")
    def _validate_contract(self) -> "ConfirmationCondition":
        if self.severity not in ("downgrade", "abstain"):
            raise ValueError(
                "confirmation condition severity must be 'downgrade' or "
                f"'abstain', got {self.severity!r}"
            )
        if self.evidence_key not in CONFIRMATION_EVIDENCE_KEYS:
            raise ValueError(
                "confirmation condition evidence_key must be one of "
                f"{sorted(CONFIRMATION_EVIDENCE_KEYS)}, got "
                f"{self.evidence_key!r}"
            )
        if not self.condition_id.strip() or not self.description.strip():
            raise ValueError(
                "confirmation condition requires non-empty condition_id "
                "and description (the live gate re-checks concrete, "
                "observable claims)"
            )
        return self


class DailyCandidateDecision(BaseModel):
    candidate_key: str
    market_id: str
    match: str
    research_status: str
    research: ResearchAssessment | None
    decision: str
    blockers: tuple[str, ...]
    strategies: tuple[DailyStrategyComparison, ...]
    recommended_strategy_id: str | None
    #: #658 contingent-decision contract: optional T-24 confirmation
    #: conditions threaded from the research artifact into the plan.
    #: Default empty = no confirmation conditions (backward compatible;
    #: the field never gates or re-sizes the T-24 decision itself — it
    #: is consumed only by the shadow live gate).
    confirmation_conditions: tuple[ConfirmationCondition, ...] = ()


class DailyStrategyPlan(BaseModel):
    run_id: str
    created_at: datetime
    preferred_mode: StrategyMode
    candidates: tuple[DailyCandidateDecision, ...]
    phase: str = "T24"


@dataclass(frozen=True)
class DailyPrepareResult:
    run_id: str
    run_dir: Path
    candidates_json: Path
    candidates_markdown: Path
    research_brief: Path
    research_dir: Path


@dataclass(frozen=True)
class DailyFinalizeResult:
    run_id: str
    run_dir: Path
    plan_json: Path
    plan_markdown: Path
    plan: DailyStrategyPlan


@dataclass(frozen=True)
class T2PrepareResult:
    run_id: str
    run_dir: Path
    candidates_json: Path
    research_brief: Path
    research_dir: Path


@dataclass(frozen=True)
class T2FinalizeResult:
    run_id: str
    run_dir: Path
    plan_json: Path
    plan_markdown: Path
    plan: DailyStrategyPlan


def prepare_daily_run(
    storage,
    public,
    competition_codes: tuple[str, ...],
    runs_dir: Path,
    hours: int,
    now: datetime,
    excluded_market_ids: tuple[str, ...] = (),
) -> DailyPrepareResult:
    if hours <= 0:
        raise ValueError("hours must be positive")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    run_id = now.astimezone(UTC).strftime(RUN_ID_FORMAT)
    run_dir = Path(runs_dir) / run_id
    if run_dir.exists():
        raise FileExistsError(f"daily run already exists: {run_id}")

    markets = public.scan(
        competition_codes,
        starts_after=now,
        starts_before=now + timedelta(hours=hours),
    )
    ordered_markets = sorted(
        markets,
        key=lambda market: (
            market.kickoff_at,
            market.competition,
            market.home_team,
            market.away_team,
        ),
    )
    for market in ordered_markets:
        storage.save_market_snapshot(market, now)

    excluded = frozenset(excluded_market_ids)
    ordered = tuple(
        market for market in ordered_markets if market.market_id not in excluded
    )

    candidates = tuple(
        _candidate(f"m{index:03d}", market)
        for index, market in enumerate(ordered, start=1)
    )
    manifest = DailyManifest(
        run_id=run_id,
        created_at=now.astimezone(UTC),
        horizon_hours=hours,
        candidates=candidates,
    )

    research_dir = run_dir / "research"
    research_dir.mkdir(parents=True)
    candidates_json = run_dir / "candidates.json"
    candidates_markdown = run_dir / "candidates.md"
    research_brief = run_dir / "research-brief.md"
    _atomic_write(candidates_json, manifest.model_dump_json(indent=2) + "\n")
    _atomic_write(candidates_markdown, _candidate_markdown(manifest))
    _atomic_write(research_brief, _research_brief(manifest, now=now))
    return DailyPrepareResult(
        run_id=run_id,
        run_dir=run_dir,
        candidates_json=candidates_json,
        candidates_markdown=candidates_markdown,
        research_brief=research_brief,
        research_dir=research_dir,
    )


def prepare_t2_run(
    storage,
    public,
    runs_dir: Path,
    run_id: str,
    hours_before: int,
    now: datetime,
    candidate_key: str | None = None,
    lineage: str | None = None,
) -> T2PrepareResult:
    if hours_before <= 0:
        raise ValueError("hours_before must be positive")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    daily_run_dir = _validated_run_dir(Path(runs_dir), run_id)
    manifest_path = daily_run_dir / "candidates.json"
    if not manifest_path.exists():
        raise LookupError(f"daily run does not exist: {run_id}")
    original = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if original.run_id != run_id:
        raise ValueError("daily manifest run ID does not match directory")
    selected = _t2_scope(original, candidate_key)
    run_dir = _scoped_t2_run_dir(
        daily_run_dir,
        candidate_key=candidate_key,
        lineage=lineage,
    )
    candidates_json = run_dir / (
        "t2-candidates.json" if candidate_key is None else "candidates.json"
    )
    research_brief = run_dir / (
        "t2-research-brief.md" if candidate_key is None else "research-brief.md"
    )
    research_dir = run_dir / ("research-t2" if candidate_key is None else "research")
    if candidates_json.exists() or research_brief.exists() or research_dir.exists():
        scope = run_id if candidate_key is None else f"{run_id}/{candidate_key}"
        raise FileExistsError(f"T2 research run already exists: {scope}")

    refreshed_candidates = []
    for candidate in selected:
        remaining = candidate.kickoff_utc - now.astimezone(UTC)
        if remaining <= timedelta(0):
            continue
        market = public.refresh_market(
            candidate.market_id,
            event_id=candidate.event_id,
            league=candidate.competition,
        )
        if (
            market.market_id != candidate.market_id
            or market.event_id != candidate.event_id
            or market.home_team != candidate.home_team
            or market.away_team != candidate.away_team
        ):
            raise ValueError(f"candidate {candidate.candidate_key} identity changed")
        refreshed_remaining = market.kickoff_at.astimezone(UTC) - now.astimezone(UTC)
        if refreshed_remaining <= timedelta(0) or refreshed_remaining > timedelta(
            hours=hours_before
        ):
            continue
        storage.save_market_snapshot(market, now)
        refreshed_candidates.append(_candidate(candidate.candidate_key, market))

    manifest = DailyManifest(
        run_id=run_id,
        created_at=now.astimezone(UTC),
        horizon_hours=hours_before,
        candidates=tuple(refreshed_candidates),
    )
    research_dir.mkdir(parents=True)
    _atomic_write(candidates_json, manifest.model_dump_json(indent=2) + "\n")
    _atomic_write(research_brief, _t2_research_brief(manifest))
    for candidate in manifest.candidates:
        template = {
            "template_only": True,
            "market_id": candidate.market_id,
            "required_focus": [
                "late injuries and suspensions",
                "confirmed or likely starting lineups",
                "weather, travel, and material late news",
            ],
            "output_file": f"{candidate.candidate_key}.json",
        }
        _atomic_write(
            research_dir / f"{candidate.candidate_key}.template.json",
            json.dumps(template, indent=2) + "\n",
        )
    if candidate_key is not None:
        _atomic_write(
            run_dir / "prepared-manifest.sha256",
            sha256(candidates_json.read_bytes()).hexdigest() + "\n",
        )
    return T2PrepareResult(
        run_id=run_id,
        run_dir=run_dir,
        candidates_json=candidates_json,
        research_brief=research_brief,
        research_dir=research_dir,
    )


def _quote_freshness_thresholds(conn) -> tuple | None:
    """Baseline (V1.1.1) min_top/min_gap for verdict-difference metrics."""
    try:
        import json as _json
        from decimal import Decimal as _D
        row = conn.execute(
            "SELECT parameters_json FROM strategy_definitions "
            "WHERE strategy_key='football_1x2_bounded_loss' AND version='1.1.1'"
        ).fetchone()
        if row is None:
            return None
        params = _json.loads(row["parameters_json"])
        return (_D(params["minimum_top_probability"]),
                _D(params["minimum_top_gap"]))
    except Exception:  # noqa: BLE001
        return None


def finalize_daily_run(
    storage,
    config,
    runs_dir: Path,
    run_id: str,
    now: datetime,
    preflight_strategy: Callable[[str, datetime], Any],
    global_blocker: str | None = None,
) -> DailyFinalizeResult:
    daily_run_dir = _validated_run_dir(Path(runs_dir), run_id)
    manifest_path = daily_run_dir / "candidates.json"
    if not manifest_path.exists():
        raise LookupError(f"daily run does not exist: {run_id}")
    manifest = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if manifest.run_id != run_id:
        raise ValueError("daily manifest run ID does not match directory")
    # R2 (PR #118 P0-2) / R7 (finalize crash recovery): the dual-paper
    # generation flag is resolved BEFORE any fast path can return —
    # an existing plan alone is NOT the completion marker when the
    # v2 pass has not landed its artifact yet.
    # #415 (per #110 final adjudication 2026-10-16): the V2 challenger
    # is RETIRED — a retired challenger must never sample new paper
    # decisions, regardless of the strategy_v2.enabled flag (fail-closed
    # SSOT gate on the definition lifecycle).
    v2_enabled = v2_sampling_enabled(config)

    input_fingerprint = _t24_input_fingerprint(daily_run_dir, manifest)
    run_dir = daily_run_dir
    plan_json = run_dir / "strategy-plan.json"
    plan_markdown = run_dir / "strategy-plan.md"
    fingerprint_path = run_dir / "strategy-plan.inputs.sha256"
    strategy_infix = ""
    if plan_json.exists() != plan_markdown.exists():
        raise FileExistsError(f"incomplete T24 strategy plan exists: {run_id}")
    if plan_json.exists():
        existing = DailyStrategyPlan.model_validate_json(
            plan_json.read_text(encoding="utf-8")
        )
        recorded_fingerprint = (
            fingerprint_path.read_text(encoding="utf-8").strip()
            if fingerprint_path.is_file()
            else None
        )
        if recorded_fingerprint == input_fingerprint or (
            recorded_fingerprint is None
            and _plan_matches_t24_inputs(existing, manifest, daily_run_dir)
        ):
            if recorded_fingerprint is None:
                _atomic_write(fingerprint_path, input_fingerprint + "\n")
            _recover_v2_pass(
                storage, config, Path(runs_dir), run_dir, now, v2_enabled
            )
            return DailyFinalizeResult(
                run_id=run_id,
                run_dir=run_dir,
                plan_json=plan_json,
                plan_markdown=plan_markdown,
                plan=existing,
            )

        run_dir = daily_run_dir / "t24-attempts" / input_fingerprint
        plan_json = run_dir / "strategy-plan.json"
        plan_markdown = run_dir / "strategy-plan.md"
        fingerprint_path = run_dir / "strategy-plan.inputs.sha256"
        if plan_json.exists() and plan_markdown.exists():
            plan = DailyStrategyPlan.model_validate_json(
                plan_json.read_text(encoding="utf-8")
            )
            _recover_v2_pass(
                storage, config, Path(runs_dir), run_dir, now, v2_enabled
            )
            return DailyFinalizeResult(
                run_id=run_id,
                run_dir=run_dir,
                plan_json=plan_json,
                plan_markdown=plan_markdown,
                plan=plan,
            )
        if run_dir.exists():
            # Incomplete attempt directory — clean up and retry (idempotent)
            import shutil
            shutil.rmtree(run_dir, ignore_errors=True)
        _snapshot_t24_inputs(daily_run_dir, run_dir, manifest)
        manifest = DailyManifest.model_validate_json(
            (run_dir / "candidates.json").read_text(encoding="utf-8")
        )
        strategy_infix = f"-t24-{input_fingerprint[:12]}"

    # R2 (PR #118 P0-2): with the v2 generation enabled, a T-24
    # research artifact produced under the v2 (market-blind) contract
    # is routed to the v2 pipeline instead of the v1 strategy plan.
    # R5 (PR #118 P0-4): snapshot identity is resolved ONCE per
    # candidate at finalize start and the SAME frozen
    # (snapshot_id, captured_at, market) object is threaded into the
    # v1 derive+persist AND the v2 pipeline. No path below may
    # re-resolve "latest" — a concurrent/mid-run snapshot write can
    # never fork the two books onto different prices.
    # R7 (PR #118, finalize crash recovery): the frozen identities are
    # CHECKPOINTED (``frozen-snapshots.json``) BEFORE the v1 pass so a
    # crash at ANY later stage recovers the SAME identities by id —
    # exactly-once across the whole finalize flow.
    frozen_context: _FrozenDecisionContext | None = None
    if v2_enabled:
        frozen_context = _resolve_frozen_snapshots(
            storage, run_dir, manifest, config=config, now=now
        )
        _verify_frozen_config_revision(frozen_context, config)
    frozen_snapshots = (
        frozen_context.snapshots if frozen_context is not None else {}
    )
    # R9 (PR #118 P0-1): the WHOLE dual-paper finalize consumes the
    # SAME frozen decision context — the v1 pass too. A crash INSIDE
    # the v1 pass (e.g. v1 paper order landed, plan not yet written)
    # recovers with the ORIGINALLY frozen decision_ts, so the v1
    # born-expired judgment, save_research time, paper preflight,
    # risk/breaker day, paper order decision_ts and the plan itself
    # are byte-identical to the first attempt — never retry-now.
    decision_now = now
    if (
        frozen_context is not None
        and frozen_context.decision_ts is not None
    ):
        decision_now = frozen_context.decision_ts
    # Issue #394 PR-Q1 (round 2): finalize only ENQUEUES observation
    # requests in one short write transaction — ZERO network I/O in the
    # production finalize path (review P0-4). The bypass sampling itself
    # runs in a separate sidecar job:
    #   python -m trader.quote_freshness observe --db <trader.db>
    # Frozen snapshot ids come from the R5 context TUPLES (id, ts, market)
    # (review P0-1); research ids are resolved against the real production
    # naming contract by the enqueue helper (review P0-2).
    try:
        quote_freshness.enqueue_observations(
            storage.conn,
            storage.transaction,
            run_id=run_id,
            candidates=[
                quote_freshness.CandidateRef(
                    candidate_key=c.candidate_key,
                    market_id=c.market_id,
                    kickoff=c.kickoff_utc,
                )
                for c in manifest.candidates
            ],
            decision_ts=decision_now,
            attempt_key=input_fingerprint,
            frozen_snapshot_ids=(
                quote_freshness.frozen_snapshot_ids_from_context(frozen_snapshots)
            ),
            research_infix=strategy_infix,
        )
    except Exception:  # noqa: BLE001 — observation must never block
        pass
    # R9 (PR #118 P0-1): the v1 paper preflight's reference equity is
    # explicitly the CHECKPOINT value — the retry-time
    # latest_account_snapshot() can never re-size the baseline. The
    # sentinel keeps legacy (non-frozen) direct callers unbound.
    frozen_equity = (
        frozen_context.equity
        if (frozen_context is not None and frozen_context.equity_known)
        else _EQUITY_UNBOUND
    )
    decisions = tuple(
        _finalize_candidate(
            storage=storage,
            config=config,
            run_id=run_id,
            run_dir=run_dir,
            candidate=candidate,
            now=decision_now,
            preflight_strategy=preflight_strategy,
            global_blocker=global_blocker,
            phase="T24",
            research_folder="research",
            strategy_infix=strategy_infix,
            v2_enabled=v2_enabled,
            frozen_snapshot=frozen_snapshots.get(candidate.candidate_key),
            frozen_equity=frozen_equity,
        )
        for candidate in manifest.candidates
    )
    plan = DailyStrategyPlan(
        run_id=run_id,
        created_at=decision_now.astimezone(UTC),
        preferred_mode=StrategyMode.CONSERVATIVE,
        candidates=decisions,
    )
    _atomic_write(plan_json, plan.model_dump_json(indent=2) + "\n")
    _atomic_write(plan_markdown, _strategy_plan_markdown(plan))
    _atomic_write(fingerprint_path, input_fingerprint + "\n")
    # #236 PR-C2 (strategy-plan mount point): fail-open write-once
    # sidecar of the exact T-24 plan bytes at the real production
    # write point (capture NEVER blocks the finalize path).
    try:
        from trader.replay.pipeline_hooks import persist_strategy_plan_capture

        persist_strategy_plan_capture(
            runs_dir=Path(runs_dir),
            phase="T24",
            plan_path=plan_json,
        )
    except Exception:  # noqa: BLE001 — capture must never block finalize
        import logging

        logging.getLogger(__name__).exception(
            "T24 strategy-plan capture sidecar failed (fail-open)"
        )
    if v2_enabled and not (run_dir / "v2-decisions.json").is_file():
        # R2 (PR #118 P0-2): the v2 pass runs the REAL v2 pipeline
        # (run_v2_decision) over the SAME frozen research artifacts
        # using the SAVED market snapshot from storage — the daily
        # finalize is the production entrypoint; results are
        # persisted next to the plan as ``v2-decisions.json``.
        # R8 (P0-1): the pass runs under the ORIGINALLY frozen
        # decision context (decision_ts + reference equity) even on
        # the first attempt — the checkpoint is the single source of
        # truth for the immutable A/B decision context.
        _atomic_write(
            run_dir / "v2-decisions.json",
            json.dumps(
                _run_v2_decisions(
                    storage=storage,
                    config=config,
                    runs_dir=Path(runs_dir),
                    run_dir=run_dir,
                    manifest=manifest,
                    now=(
                        frozen_context.decision_ts
                        if frozen_context is not None
                        and frozen_context.decision_ts is not None
                        else now
                    ),
                    equity=(
                        frozen_context.equity
                        if frozen_context is not None
                        else None
                    ),
                    _equity_frozen=(
                        frozen_context is not None
                        and frozen_context.equity_known
                    ),
                    frozen_snapshots=frozen_snapshots,
                ),
                indent=2,
                sort_keys=True,
            )
            + "\n",
        )
    return DailyFinalizeResult(
        run_id=run_id,
        run_dir=run_dir,
        plan_json=plan_json,
        plan_markdown=plan_markdown,
        plan=plan,
    )


def _research_lineage_id(research_path: Path) -> str:
    """R7 (PR #118, item 5): the SHARED research lineage identity of a
    dual-paper cohort — a content hash of the ONE frozen research
    artifact file both books derive from. Both the v1.1.1 paper
    baseline and the EDGE_SIZED_V2 challenger persist it in their
    canonical records, so head-to-head pairing / replay can
    reverse-lookup the full lineage chain from ANY paper order."""
    import hashlib

    return hashlib.sha256(
        Path(research_path).read_bytes()
    ).hexdigest()[:16]


def _resolve_frozen_snapshots(
    storage,
    run_dir: Path,
    manifest: "DailyManifest",
    *,
    config: Any = None,
    now: datetime | None = None,
) -> "_FrozenDecisionContext":
    """R7 + R8-P0-1 (PR #118, finalize crash recovery): resolve the
    frozen snapshot identity per candidate ONCE and CHECKPOINT the
    COMPLETE immutable decision context on disk before the v1 pass
    runs: decision_ts + frozen snapshot ids + reference equity +
    strategy_v2 config revision.

    If a checkpoint already exists (an earlier attempt crashed at any
    stage), the identities are recovered BY ID and the ORIGINAL
    decision_ts/equity/config revision are reused — a newer snapshot,
    a changed account equity, or a delayed retry time can never fork
    the books or shift the lineage; a drifted config revision fails
    closed (see ``_verify_frozen_config_revision``), never silently
    recomputed.
    """
    checkpoint = run_dir / "frozen-snapshots.json"
    if checkpoint.is_file():
        data = json.loads(checkpoint.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "snapshots" in data:
            # R8 P0-1 checkpoint: the full immutable decision context
            decision_ts = (
                datetime.fromisoformat(data["decision_ts"])
                if data.get("decision_ts")
                else None
            )
            equity = (
                Decimal(str(data["equity"]))
                if data.get("equity") is not None
                else None
            )
            config_revision = data.get("config_revision")
            entries = data["snapshots"]
            equity_known = True
        else:
            # legacy R7 checkpoint: snapshot ids only — the decision
            # context was not frozen; callers fall back conservatively
            decision_ts = None
            equity = None
            config_revision = None
            entries = data
            equity_known = False
        frozen: dict[str, tuple[int, datetime, FootballMarket] | None] = {}
        for candidate in manifest.candidates:
            entry = entries.get(candidate.candidate_key)
            frozen[candidate.candidate_key] = (
                None
                if entry is None
                else storage.market_snapshot_by_id(int(entry["snapshot_id"]))
            )
        return _FrozenDecisionContext(
            decision_ts=decision_ts,
            equity=equity,
            equity_known=equity_known,
            config_revision=config_revision,
            snapshots=frozen,
        )
    account = storage.latest_account_snapshot()
    equity = (
        Decimal(str(account["equity"]))
        if account is not None and account["equity"] is not None
        else None
    )
    config_revision = None
    if config is not None and getattr(config, "strategy_v2", None) is not None:
        from trader.config import ab_decision_config_revision

        # R9 (PR #118 P0-1): the frozen revision covers ALL
        # decision-affecting config of the dual-paper finalize —
        # strategy_v2 AND config.risk AND the active v1 strategy
        # definition/parameters (the v1 baseline's sizing identity).
        config_revision = ab_decision_config_revision(config)
    frozen = {}
    payload: dict[str, Any] = {
        "decision_ts": now.isoformat() if now is not None else None,
        "equity": None if equity is None else str(equity),
        "config_revision": config_revision,
        "snapshots": {},
    }
    for candidate in manifest.candidates:
        try:
            snapshot = storage.latest_market_snapshot(candidate.market_id)
            payload["snapshots"][candidate.candidate_key] = {
                "snapshot_id": snapshot[0]
            }
        except LookupError:
            snapshot = None
            payload["snapshots"][candidate.candidate_key] = None
        frozen[candidate.candidate_key] = snapshot
    _atomic_write(checkpoint, json.dumps(payload, sort_keys=True) + "\n")
    return _FrozenDecisionContext(
        decision_ts=now,
        equity=equity,
        equity_known=True,
        config_revision=config_revision,
        snapshots=frozen,
    )


def _verify_frozen_config_revision(
    context: "_FrozenDecisionContext", config: Any
) -> None:
    """R8 (PR #118, P0-1) + R9: fail closed when the decision-affecting
    configuration drifted between the frozen decision context and this
    attempt — a silent recomputation would produce a DIFFERENT A/B
    decision under a new revision. R9 broadens the identity beyond
    strategy_v2 to config.risk + the active v1 definition/parameters."""
    if context.config_revision is None:
        return
    from trader.config import ab_decision_config_revision

    current = ab_decision_config_revision(config)
    if current != context.config_revision:
        raise ValueError(
            "strategy_v2 config revision drifted since the frozen "
            f"decision context (checkpoint={context.config_revision[:12]}, "
            f"current={current[:12]}): fail-closed — recovery refused; "
            "re-freeze requires a fresh finalize run (R8 P0-1 / R9 P0-1)"
        )


#: R9 (PR #118, P0-1): sentinel for "the reference equity is not bound
#: to a frozen checkpoint" — legacy direct callers only; every v2-enabled
#: finalize binds the checkpoint equity explicitly.
_EQUITY_UNBOUND = object()


@dataclass(frozen=True)
class _FrozenDecisionContext:
    """R8 (PR #118, P0-1): the COMPLETE immutable decision context
    checkpointed before the v1 pass — recovery of a partially-written
    v2 pass reuses exactly these values, never retry-now / re-latest."""

    decision_ts: datetime | None
    equity: Decimal | None
    equity_known: bool
    config_revision: str | None
    snapshots: dict[str, tuple[int, datetime, FootballMarket] | None]


def _recover_v2_pass(
    storage, config, runs_dir: Path, run_dir: Path, now: datetime, v2_enabled: bool
) -> None:
    """R7 + R8-P0-1 (PR #118, finalize crash recovery): an existing
    plan is NOT the completion marker of a dual-paper finalize.

    When the v2 generation is enabled and the v2 artifact is missing
    (a hard crash between the plan write and the v2 pass, or INSIDE
    it — after Forecast/Counterfactual/order/executed writes), the v2
    pass is re-run from the SAME frozen research + the ORIGINALLY
    frozen decision context (snapshot identities BY ID + the ORIGINAL
    decision_ts + reference equity + config revision) recovered from
    the ``frozen-snapshots.json`` checkpoint — never a re-resolved
    "latest", never retry-now, never a re-read equity. Every write
    below is insert-or-verify idempotent under the SAME decision_ts,
    so the retry lands exactly-once.
    """
    if not v2_enabled or (run_dir / "v2-decisions.json").is_file():
        return
    manifest = DailyManifest.model_validate_json(
        (run_dir / "candidates.json").read_text(encoding="utf-8")
    )
    context = _resolve_frozen_snapshots(
        storage, run_dir, manifest, config=config
    )
    _verify_frozen_config_revision(context, config)
    decision_ts = context.decision_ts
    if decision_ts is None:
        # legacy R7 checkpoint (decision context not frozen): the
        # persisted plan's created_at is the original finalize clock
        plan = DailyStrategyPlan.model_validate_json(
            (run_dir / "strategy-plan.json").read_text(encoding="utf-8")
        )
        decision_ts = plan.created_at
    equity = context.equity
    if not context.equity_known:
        account = storage.latest_account_snapshot()
        equity = (
            Decimal(str(account["equity"]))
            if account is not None and account["equity"] is not None
            else None
        )
    _atomic_write(
        run_dir / "v2-decisions.json",
        json.dumps(
            _run_v2_decisions(
                storage=storage,
                config=config,
                runs_dir=runs_dir,
                run_dir=run_dir,
                manifest=manifest,
                now=decision_ts,
                equity=equity,
                _equity_frozen=context.equity_known,
                frozen_snapshots=context.snapshots,
            ),
            indent=2,
            sort_keys=True,
        )
        + "\n",
    )


def finalize_t2_run(
    storage,
    config,
    runs_dir: Path,
    run_id: str,
    now: datetime,
    preflight_strategy: Callable[[str, datetime], Any],
    global_blocker: str | None = None,
    candidate_key: str | None = None,
    lineage: str | None = None,
) -> T2FinalizeResult:
    daily_run_dir = _validated_run_dir(Path(runs_dir), run_id)
    manifest_path = daily_run_dir / "candidates.json"
    if not manifest_path.exists():
        raise LookupError(f"daily run does not exist: {run_id}")
    original = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if original.run_id != run_id:
        raise ValueError("daily manifest run ID does not match directory")
    authoritative_scope = _t2_scope(original, candidate_key)
    scoped_run_dir = _scoped_t2_run_dir(
        daily_run_dir,
        candidate_key=candidate_key,
        lineage=lineage,
    )
    manifest_path = scoped_run_dir / (
        "t2-candidates.json" if candidate_key is None else "candidates.json"
    )
    if not manifest_path.exists():
        raise LookupError(f"T2 research run does not exist: {run_id}")
    if candidate_key is not None:
        _verify_prepared_t2_manifest(scoped_run_dir, manifest_path)
    manifest = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if manifest.run_id != run_id:
        raise ValueError("T2 manifest run ID does not match directory")
    if candidate_key is not None and (
        len(manifest.candidates) > 1
        or any(
            candidate.candidate_key != candidate_key
            for candidate in manifest.candidates
        )
    ):
        raise ValueError("scoped T2 manifest does not match candidate key")
    if (
        candidate_key is not None
        and manifest.candidates
        and _candidate_identity(manifest.candidates[0])
        != _candidate_identity(authoritative_scope[0])
    ):
        raise ValueError(
            "scoped T2 manifest does not match authoritative T24 candidate"
        )

    strategy_infix = "-t2"
    research_folder = "research-t2"
    run_dir = scoped_run_dir
    if candidate_key is not None:
        fingerprint = _scoped_t2_input_fingerprint(scoped_run_dir)
        run_dir = scoped_run_dir / "attempts" / fingerprint
        plan_json = run_dir / "strategy-plan.json"
        plan_markdown = run_dir / "strategy-plan.md"
        if plan_json.exists() and plan_markdown.exists():
            plan = DailyStrategyPlan.model_validate_json(
                plan_json.read_text(encoding="utf-8")
            )
            # #284 review P2-1: the idempotent early-exit must still
            # attempt the decision-bundle capture ONCE — a crash after
            # the plan write but before capture would otherwise
            # silently lose the bundle on retry. Reusing the plan's
            # own created_at keeps the retry byte-identical (the
            # write-once store republishes idempotently); every
            # failure mode stays fail-open (journal only).
            try:
                _capture_t2_decision_bundles(
                    storage=storage,
                    runs_dir=Path(runs_dir),
                    daily_run_dir=daily_run_dir,
                    run_dir=run_dir,
                    research_folder="research",
                    manifest=manifest,
                    decisions=plan.candidates,
                    now=plan.created_at,
                    plan_path=plan_json,
                )
            except Exception:  # noqa: BLE001 — capture never blocks
                import logging

                logging.getLogger(__name__).exception(
                    "T-2 decision bundle retry-capture failed "
                    "(idempotent early-exit; fail-open)"
                )
            return T2FinalizeResult(
                run_id=run_id,
                run_dir=run_dir,
                plan_json=plan_json,
                plan_markdown=plan_markdown,
                plan=plan,
            )
        if run_dir.exists():
            raise FileExistsError(
                f"incomplete T2 strategy attempt exists: {run_id}/{candidate_key}"
            )
        research_folder = "research"
        _snapshot_scoped_t2_inputs(scoped_run_dir, run_dir)
        manifest_path = run_dir / "candidates.json"
        strategy_infix = f"-t2-{fingerprint[:12]}"
    else:
        plan_json = run_dir / "t2-strategy-plan.json"
        plan_markdown = run_dir / "t2-strategy-plan.md"
        if plan_json.exists() or plan_markdown.exists():
            raise FileExistsError(f"T2 strategy plan already exists: {run_id}")

    decisions = tuple(
        _finalize_candidate(
            storage=storage,
            config=config,
            run_id=run_id,
            run_dir=run_dir,
            candidate=candidate,
            now=now,
            preflight_strategy=preflight_strategy,
            global_blocker=global_blocker,
            phase="T2",
            research_folder=research_folder,
            strategy_infix=strategy_infix,
        )
        for candidate in manifest.candidates
    )
    plan = DailyStrategyPlan(
        run_id=run_id,
        created_at=now.astimezone(UTC),
        preferred_mode=StrategyMode.CONSERVATIVE,
        candidates=decisions,
        phase="T2",
    )
    _atomic_write(plan_json, plan.model_dump_json(indent=2) + "\n")
    markdown = _strategy_plan_markdown(plan).replace(
        "Manual execution after operator approval:",
        "Guarded batch execution after operator approval:",
    ).replace(
        "python trader.py execute --strategy ",
        f"python trader.py daily-execute --run {run_id} # strategy ",
    )
    _atomic_write(plan_markdown, markdown)
    # #236 PR-C2 (strategy-plan mount point, T-2 phase): fail-open
    # write-once sidecar of the exact T-2 plan bytes.
    try:
        from trader.replay.pipeline_hooks import persist_strategy_plan_capture

        persist_strategy_plan_capture(
            runs_dir=Path(runs_dir),
            phase="T2",
            plan_path=plan_json,
        )
    except Exception:  # noqa: BLE001 — capture must never block finalize
        import logging

        logging.getLogger(__name__).exception(
            "T2 strategy-plan capture sidecar failed (fail-open)"
        )
    # #281 PR-B (G1): T-2 phase decision-side bundle assembly — the
    # T-2 escalation's V2 probability revision now produces a
    # per-market decision-side bundle attempt (phase="T2"). Fail-open
    # at EVERY level (import included, PR#259 R3 precedent): assembly
    # failure only journals, it never blocks the T-2 finalize path.
    try:
        _capture_t2_decision_bundles(
            storage=storage,
            runs_dir=Path(runs_dir),
            daily_run_dir=daily_run_dir,
            run_dir=run_dir,
            research_folder=research_folder,
            manifest=manifest,
            decisions=decisions,
            now=now,
            plan_path=plan_json,
        )
    except Exception:  # noqa: BLE001 — capture never blocks finalize
        import logging

        logging.getLogger(__name__).exception(
            "T-2 decision bundle capture failed (fail-open)"
        )
    return T2FinalizeResult(
        run_id=run_id,
        run_dir=run_dir,
        plan_json=plan_json,
        plan_markdown=plan_markdown,
        plan=plan,
    )


def _capture_t2_decision_bundles(
    *,
    storage,
    runs_dir: Path,
    daily_run_dir: Path,
    run_dir: Path,
    research_folder: str,
    manifest: "DailyManifest",
    decisions: tuple[DailyCandidateDecision, ...],
    now: datetime,
    plan_path: Path,
) -> None:
    """#281 PR-B (G1): assemble one decision-side bundle per candidate
    at the T-2 decision point (phase="T2").

    Import-level fail-open (PR#259 R3 precedent): a broken capture
    module never blocks the T-2 finalize path. Per-candidate
    fail-open: a candidate without honest evidence (no v2 research
    artifact / no persisted market snapshot / incomplete quotes) is
    SKIPPED — the wiring never guesses quotes or probabilities.
    Assembly failures inside the hook journal precise readiness
    reasons (visible to the Gate-0 audit); nothing here raises.
    """
    import logging

    log = logging.getLogger(__name__)
    try:
        from trader.replay.pipeline_hooks import (
            capture_v2_t2_decision_bundle,
            next_t2_bundle_attempt,
        )
        from trader.research_v2 import (
            current_research_v2_json_schema,
            load_research_v2,
        )
    except Exception:  # noqa: BLE001 — import-level fail-open (#281)
        log.exception("T-2 bundle capture import failed (fail-open)")
        return
    try:
        from trader.provenance import git_head_revision

        repo_sha = git_head_revision()
    except Exception:  # noqa: BLE001
        log.exception("git revision unavailable (fail-open)")
        return
    if len(repo_sha or "") != 40:
        # an honest bundle requires a real repo sha (an invalid one is
        # fatal at finalize); skip rather than journal per candidate
        log.warning("T-2 bundle capture skipped: no valid repo sha")
        return
    decision_at = now.isoformat()
    plan_bytes = plan_path.read_bytes() if plan_path.is_file() else None
    # the T24 dispatch sidecar + journal live under the DAILY run
    # id (capture/<daily_run_id>/...) — resolve against that id, not
    # the scoped T-2 attempt dir name (a fingerprint).
    research_run_id = manifest.run_id
    for candidate, decision in zip(manifest.candidates, decisions):
        try:
            research_path = (
                run_dir / research_folder / f"{candidate.candidate_key}.json"
            )
            if not research_path.is_file():
                continue  # no revision evidence to bundle
            try:
                research = load_research_v2(
                    research_path, candidate.market_id
                )
            except Exception:  # noqa: BLE001 — not a v2 artifact
                continue
            try:
                (
                    snapshot_id,
                    _snapshot_ts,
                    market,
                ) = storage.latest_market_snapshot(candidate.market_id)
            except LookupError:
                continue  # no quotes evidence; nothing honest to freeze
            quotes = {q.outcome.value: q for q in market.quotes}
            if any(
                quotes.get(o) is None
                or quotes[o].best_bid is None
                or quotes[o].best_ask is None
                for o in ("home", "draw", "away")
            ):
                continue  # incomplete quotes; never guessed
            probs = research.forecast_probabilities
            p_raw = {
                "home": str(probs.home),
                "draw": str(probs.draw),
                "away": str(probs.away),
            }
            q_mid: dict[str, str] = {}
            best_bid: dict[str, str] = {}
            best_ask: dict[str, str] = {}
            spread: dict[str, str] = {}
            for o in ("home", "draw", "away"):
                bid = quotes[o].best_bid
                ask = quotes[o].best_ask
                assert bid is not None and ask is not None
                best_bid[o] = str(bid)
                best_ask[o] = str(ask)
                q_mid[o] = str((bid + ask) / Decimal(2))
                spread[o] = str(ask - bid)
            zero = {"home": "0", "draw": "0", "away": "0"}
            lineage_key = f"{manifest.run_id}:{candidate.market_id}:t2"
            # #284 review P2-3: a second T-2 recheck of the same
            # run+market must leave its OWN bundle (the lineage stays
            # the stable T24-compatible key; the attempt ordinal
            # separates occurrences, and an idempotent retry of the
            # same occurrence reuses its attempt → identical bytes).
            bundle_attempt = next_t2_bundle_attempt(
                market_id=candidate.market_id,
                lineage_key=lineage_key,
                decision_at=decision_at,
            )
            cf_rows = [
                {
                    "outcome": o,
                    "q_mid": q_mid[o],
                    "best_bid": best_bid[o],
                    "best_ask": best_ask[o],
                    "entry_cost": best_ask[o],
                    "spread": spread[o],
                    "fees": "0",
                    "p_raw": p_raw[o],
                    "p_trade": p_raw[o],
                    "forecast_edge": str(
                        Decimal(p_raw[o]) - Decimal(best_ask[o])
                    ),
                    "net_edge": str(
                        Decimal(p_raw[o]) - Decimal(best_ask[o])
                    ),
                    "size": "0",
                    "stake": "0",
                    "lineage_key": lineage_key,
                }
                for o in ("home", "draw", "away")
            ]
            t24_probs: dict[str, Any] | None = None
            t24_path = (
                daily_run_dir / "research" / f"{candidate.candidate_key}.json"
            )
            if t24_path.is_file():
                try:
                    t24_payload = json.loads(t24_path.read_bytes())
                    t24_probs = t24_payload.get("forecast_probabilities")
                except (OSError, ValueError):
                    t24_probs = None
            revision = json.dumps(
                {
                    "kind": "t2_probability_revision",
                    "run_id": manifest.run_id,
                    "candidate_key": candidate.candidate_key,
                    "market_id": candidate.market_id,
                    "t2_probabilities": p_raw,
                    "t24_probabilities": t24_probs,
                    "decision": decision.decision,
                    "blockers": list(decision.blockers),
                    "produced_at": decision_at,
                },
                sort_keys=True,
            ).encode()
            capture_v2_t2_decision_bundle(
                runs_dir=runs_dir,
                research_run_id=research_run_id,
                market_id=candidate.market_id,
                lineage_key=lineage_key,
                attempt=bundle_attempt,
                decision_at=decision_at,
                decision_cutoff=(
                    candidate.kickoff_utc.isoformat()
                    if getattr(candidate, "kickoff_utc", None) is not None
                    else decision_at
                ),
                research_regime="unknown",
                repo_sha=repo_sha,
                candidate_key=candidate.candidate_key,
                research_json=research_path.read_bytes(),
                forecast_payload=json.dumps(
                    {
                        "market_id": candidate.market_id,
                        "snapshot_id": snapshot_id,
                        "decision_at": decision_at,
                        "lineage_key": lineage_key,
                        "p_raw": p_raw,
                        "p_calibrated": dict(p_raw),
                        "calibration_note": (
                            "no recalibration applied on the T-2 "
                            "revision path; p_calibrated mirrors p_raw"
                        ),
                        "q_mid": q_mid,
                        "best_bid": best_bid,
                        "best_ask": best_ask,
                        "spread": spread,
                        "fees": zero,
                        "fees_basis": (
                            "t2_plan_path: no fee model at T-2 plan time"
                        ),
                    },
                    sort_keys=True,
                ).encode(),
                counterfactual_rows=cf_rows,
                market_snapshot={
                    "market_id": candidate.market_id,
                    "snapshot_id": snapshot_id,
                    "quotes": [
                        {
                            "outcome": o,
                            "q_mid": q_mid[o],
                            "best_bid": best_bid[o],
                            "best_ask": best_ask[o],
                        }
                        for o in ("home", "draw", "away")
                    ],
                },
                snapshot_id=snapshot_id,
                config_bytes=json.dumps(
                    {
                        "phase": "T2",
                        "wiring": "t2_finalize_v1_plan",
                        "run_id": manifest.run_id,
                    },
                    sort_keys=True,
                ).encode(),
                strategy_bytes=json.dumps(
                    {
                        "strategy": "football_1x2_bounded_loss",
                        "phase": "T2",
                        "plan_kind": "t2-revision-evidence",
                    },
                    sort_keys=True,
                ).encode(),
                sizing_bytes=json.dumps(
                    {
                        "size": "0",
                        "stake": "0",
                        "note": (
                            "T-2 revision path performs no sizing; "
                            "counterfactual rows carry zero size/stake"
                        ),
                    },
                    sort_keys=True,
                ).encode(),
                risk_snapshot_bytes=json.dumps(
                    {
                        "equity": None,
                        "note": (
                            "T-2 revision wiring binds no sizing "
                            "context (no order at plan time)"
                        ),
                    },
                    sort_keys=True,
                ).encode(),
                calibration_version="none:t2-revision",
                research_schema_bytes=json.dumps(
                    current_research_v2_json_schema(), sort_keys=True
                ).encode(),
                t2_revision_evidence=revision,
                t2_strategy_plan_bytes=plan_bytes,
            )
        except Exception:  # noqa: BLE001 — per-candidate fail-open
            log.exception(
                "T-2 bundle capture failed for %s (fail-open)",
                candidate.candidate_key,
            )


def _v2_effective_provenance(
    runs_dir: Path,
    run_id: str,
    candidate_key: str,
    *,
    snapshot_id: int | None,
    config: Any = None,
) -> Any:
    """R4 (PR #118 P0-3): TRUTHFUL research provenance from lineage.

    Threads the real delegation receipt (``runs/<id>/delegations.jsonl``)
    into the forecast provenance: ``model`` is the EFFECTIVE producer
    (a K3→GLM fallback is recorded as GLM — never relabeled K3),
    ``prompt_hash`` is the real versioned prompt template hash, and
    ``config_revision`` is the real repo git revision. Schema
    hash/version never stand in for any of these. Returns None when
    no fully-valid receipt exists — the caller fails closed (no
    sample without truthful provenance).
    """
    from trader.calibration import ForecastProvenance
    from trader.delegation import (
        DelegationStatus,
        default_ledger_path,
        parse_ledger,
    )
    from trader.k3_dispatch import (
        T24_DELEGATION_PHASE,
        prompt_template_hash,
        t24_task_id,
    )
    from trader.provenance import REPO_ROOT, git_head_revision

    ledger = default_ledger_path(runs_dir, run_id)
    if not ledger.is_file():
        return None
    task_id = t24_task_id(run_id, candidate_key)
    for record in parse_ledger(ledger):
        if (
            record.task_id == task_id
            and record.phase == T24_DELEGATION_PHASE
            and record.status is DelegationStatus.COMPLETED_VALID
            and record.validation_result == "valid"
        ):
            # R5 (PR #118 P1-4): config identity is the canonical
            # hash of the decision-affecting strategy_v2 config; the
            # repo code revision is recorded as its own field.
            if config is not None:
                from trader.config import strategy_v2_config_revision

                config_revision = strategy_v2_config_revision(
                    config.strategy_v2
                )
            else:  # pragma: no cover — legacy direct calls
                config_revision = git_head_revision(REPO_ROOT)
            return ForecastProvenance(
                model=record.effective_model,
                prompt_hash=prompt_template_hash(),
                config_revision=config_revision,
                research_schema_version=2,
                calibration_version="identity-v0",
                requested_model=record.requested_model,
                dispatch_id=record.dispatch_id,
                attempt=record.attempt,
                fallback_used=record.fallback_used,
                research_regime=(
                    getattr(record, "research_regime", None) or None
                ),
                market_snapshot_id=snapshot_id,
                code_revision=git_head_revision(REPO_ROOT),
            )
    return None


def _run_v2_decisions(
    *,
    storage,
    config,
    runs_dir: Path,
    run_dir: Path,
    manifest: "DailyManifest",
    now: datetime,
    equity: Decimal | None = None,
    frozen_snapshots: dict[str, tuple[int, datetime, FootballMarket] | None]
    | None = None,
    _equity_frozen: bool = False,
) -> list[dict[str, Any]]:
    """R2 (PR #118 P0-2) + R4: run the REAL v2 challenger pipeline from
    the daily finalize entrypoint for every candidate whose frozen
    T-24 research artifact carries the v2 market-blind contract.

    R4 dual-paper contract: the SAME frozen research file and the SAME
    EXACT persisted market snapshot (``latest_market_snapshot`` —
    quotes + timestamp + durable row id from ONE row) that feed the
    v1.1.1 Paper baseline also feed this v2 Paper challenger. The
    provenance is the truthful delegation lineage (effective model
    incl. K3→GLM fallback, real prompt hash, real git revision);
    without a valid receipt the candidate fails closed. Failures fail
    closed per candidate (recorded with the error class); they never
    affect the v1 plan.
    """
    from trader.pipeline_v2 import V2PipelineError, run_v2_decision
    from trader.research_v2 import load_research_v2

    results: list[dict[str, Any]] = []
    if not _equity_frozen:
        # legacy direct-call path: equity not supplied by a frozen
        # checkpoint — read the latest snapshot (finalize paths always
        # pass the FROZEN reference equity, R8 P0-1)
        account = storage.latest_account_snapshot()
        equity = (
            Decimal(str(account["equity"]))
            if account is not None and account["equity"] is not None
            else None
        )
    for candidate in manifest.candidates:
        research_path = run_dir / "research" / f"{candidate.candidate_key}.json"
        entry: dict[str, Any] = {
            "candidate_key": candidate.candidate_key,
            "market_id": candidate.market_id,
        }
        results.append(entry)
        try:
            research = load_research_v2(research_path, candidate.market_id)
        except Exception as exc:  # noqa: BLE001 — not a v2 artifact / invalid
            entry["status"] = "skipped"
            entry["reason"] = f"not-a-v2-artifact: {type(exc).__name__}"
            continue
        try:
            # R5 (PR #118 P0-4): the market (quotes) AND the recorded
            # snapshot_ts/snapshot_id come from the SAME persisted row
            # — the snapshot FROZEN once at finalize start and shared
            # with the v1 baseline. Never re-resolved here.
            frozen = (frozen_snapshots or {}).get(candidate.candidate_key)
            if frozen is None:
                raise LookupError("frozen snapshot unavailable")
            snapshot_id, snapshot_ts, market = frozen
        except LookupError:
            entry["status"] = "skipped"
            entry["reason"] = "no-saved-market-snapshot"
            continue
        if equity is None:
            entry["status"] = "skipped"
            entry["reason"] = "equity-unavailable"
            continue
        provenance = _v2_effective_provenance(
            runs_dir,
            manifest.run_id,
            candidate.candidate_key,
            snapshot_id=snapshot_id,
            config=config,
        )
        if provenance is None:
            # no truthful lineage -> no sample (fail-closed, R4 P0-3)
            entry["status"] = "skipped"
            entry["reason"] = (
                "no-valid-delegation-receipt: truthful provenance "
                "(effective model / prompt hash / config revision) "
                "unavailable"
            )
            # #281 PR-C (G2): the skip stays fail-closed, but the
            # gap is now ALSO journaled durably (fail-open — a
            # journaling failure must never block the decision
            # loop) so the Gate-0 audit can enumerate "decision "
            # point reached, capture impossible" lineages instead
            # of them being invisible outside v2-decisions.json.
            try:
                from trader.replay.pipeline_hooks import (
                    default_runs_dir,
                    read_capture_failures,
                    record_capture_failure,
                )
                from trader.replay.readiness import PROVENANCE_MISSING_SKIPPED

                journal_runs_dir = runs_dir or default_runs_dir()
                lineage_key = f"{manifest.run_id}:{candidate.market_id}"
                # #281 review P3-1: a same-run crash-rerun must not
                # APPEND duplicate provenance_missing_skipped records
                # for the same lineage — same lineage_key + market +
                # reason code already journaled → skip (read is also
                # fail-open: inside this same try block, a read
                # failure falls through to a write attempt, never
                # blocks the decision loop).
                already = read_capture_failures(
                    journal_runs_dir, manifest.run_id
                )
                if not any(
                    rec.get("reason_code") == PROVENANCE_MISSING_SKIPPED
                    and rec.get("lineage_key") == lineage_key
                    and rec.get("market_id") == candidate.market_id
                    for rec in already
                ):
                    record_capture_failure(
                        runs_dir=journal_runs_dir,
                        run_id=manifest.run_id,
                        bundle_id="unknown",
                        lineage_key=lineage_key,
                        market_id=candidate.market_id,
                        reason_code=PROVENANCE_MISSING_SKIPPED,
                        detail=(
                            "daily V2 decision skip: no truthful provenance "
                            f"(candidate {candidate.candidate_key}, no "
                            "COMPLETED_VALID delegation receipt) — no "
                            "sample persisted; journaled for Gate-0 "
                            "visibility (#281 G2)"
                        ),
                    )
            except Exception:  # noqa: BLE001 — journal write is fail-open
                logging.getLogger(__name__).exception(
                    "provenance-missing skip journal failed (fail-open) "
                    "for run %s market %s",
                    manifest.run_id,
                    candidate.market_id,
                )
            continue
        try:
            decision = run_v2_decision(
                config=config,
                storage=storage,
                ledgers=LedgerStore(DEFAULT_LEDGERS_PATH),
                market=market,
                research_artifact=research,
                # Issue #304: the capture run key is the CANONICAL
                # manifest run id (the key persist_dispatch_capture
                # writes under: capture/<manifest_run_id>/…), never
                # the attempt-dir name — on the T-24 re-finalize
                # (t24-attempts/<input-fingerprint>) and scoped T-2
                # attempt paths run_dir.name is the input
                # fingerprint, which made every dispatch-capture
                # sidecar lookup miss (dispatch_capture_dir_not_found
                # + missing_envelope ×4, journal_gap for all four
                # settled markets of run 8e27b68b…).
                research_run_id=manifest.run_id,
                # R7 (item 5): the SAME frozen research artifact hash
                # the v1 baseline persists — one shared lineage id.
                research_lineage_id=_research_lineage_id(research_path),
                provenance=provenance,
                decision_ts=now,
                snapshot_ts=snapshot_ts,
                snapshot_id=snapshot_id,
                equity=equity,
                candidate_key=candidate.candidate_key,
            )
        except V2PipelineError as exc:
            entry["status"] = "pipeline_error"
            entry["reason"] = str(exc)
            continue
        except Exception as exc:  # noqa: BLE001 — fail closed per candidate
            # an internal failure (e.g. risk authority unavailable)
            # must never silently pass: no sample without full lineage
            entry["status"] = "internal_error"
            entry["reason"] = f"{type(exc).__name__}: {exc}"
            continue
        entry.update(
            {
                "status": decision.status,
                "selected_outcome": decision.selected_outcome,
                "reasons": list(decision.reasons),
                "net_edge": (
                    str(decision.net_edge)
                    if decision.net_edge is not None
                    else None
                ),
                "size": (
                    str(decision.size) if decision.size is not None else None
                ),
                "max_loss": (
                    str(decision.max_loss)
                    if decision.max_loss is not None
                    else None
                ),
                "snapshot_id": snapshot_id,
                "provenance": provenance.to_payload(),
            }
        )
    return results


def _finalize_candidate(
    *,
    storage,
    config,
    run_id: str,
    run_dir: Path,
    candidate: DailyCandidate,
    now: datetime,
    preflight_strategy: Callable[[str, datetime], Any],
    global_blocker: str | None,
    phase: str,
    research_folder: str,
    strategy_infix: str,
    v2_enabled: bool = False,
    frozen_snapshot: tuple[int, datetime, FootballMarket] | None = None,
    frozen_equity: Any = _EQUITY_UNBOUND,
) -> DailyCandidateDecision:
    """#658 first slice: thin contingent-decision attachment wrapper.

    The optional ``confirmation_conditions`` parsed from the research
    artifact are attached to the returned decision WITHOUT touching any
    existing decision semantics: the core pass below is byte-identical
    to the pre-#658 finalize, and a missing/malformed conditions field
    fails open to the empty default (never a trade gate).
    """
    decision = _finalize_candidate_core(
        storage=storage,
        config=config,
        run_id=run_id,
        run_dir=run_dir,
        candidate=candidate,
        now=now,
        preflight_strategy=preflight_strategy,
        global_blocker=global_blocker,
        phase=phase,
        research_folder=research_folder,
        strategy_infix=strategy_infix,
        v2_enabled=v2_enabled,
        frozen_snapshot=frozen_snapshot,
        frozen_equity=frozen_equity,
    )
    conditions = _load_confirmation_conditions(
        run_dir / research_folder / f"{candidate.candidate_key}.json"
    )
    if conditions:
        return decision.model_copy(
            update={"confirmation_conditions": conditions}
        )
    return decision


def _load_confirmation_conditions(
    research_path: Path,
) -> tuple[ConfirmationCondition, ...]:
    """Parse the optional contingent conditions from a research file.

    Fail-open BY DESIGN (the field is an additive shadow-layer input,
    never a trade gate): a missing field is the documented "no
    conditions" state; a malformed field drops ALL conditions with a
    logged warning — erring toward the live gate's data-gap downgrade
    path rather than masquerading malformed researcher intent as a
    deliberate "no conditions" confirm.
    """
    try:
        payload = json.loads(research_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    raw = (
        payload.get("confirmation_conditions")
        if isinstance(payload, dict)
        else None
    )
    if raw is None:
        return ()
    if not isinstance(raw, list):
        logger.warning(
            "confirmation_conditions is not a list in %s; dropping all "
            "conditions (fail-open, live gate will treat as none)",
            research_path,
        )
        return ()
    try:
        return tuple(
            ConfirmationCondition.model_validate(item) for item in raw
        )
    except ValidationError:
        logger.warning(
            "malformed confirmation_conditions in %s; dropping ALL "
            "conditions (fail-open: the live gate treats the candidate "
            "as unconditioned and its data-gap rules downgrade rather "
            "than confirm on missing evidence)",
            research_path,
        )
        return ()


def _finalize_candidate_core(
    *,
    storage,
    config,
    run_id: str,
    run_dir: Path,
    candidate: DailyCandidate,
    now: datetime,
    preflight_strategy: Callable[[str, datetime], Any],
    global_blocker: str | None,
    phase: str,
    research_folder: str,
    strategy_infix: str,
    v2_enabled: bool = False,
    frozen_snapshot: tuple[int, datetime, FootballMarket] | None = None,
    frozen_equity: Any = _EQUITY_UNBOUND,
) -> DailyCandidateDecision:
    match = f"{candidate.home_team} vs {candidate.away_team}"
    research_path = run_dir / research_folder / f"{candidate.candidate_key}.json"
    if not research_path.exists():
        return DailyCandidateDecision(
            candidate_key=candidate.candidate_key,
            market_id=candidate.market_id,
            match=match,
            research_status="awaiting_research",
            research=None,
            decision="no_trade",
            blockers=("research file is missing",),
            strategies=(),
            recommended_strategy_id=None,
        )

    # R4 (PR #118, R3 P0-1): a v2 (market-blind) T-24 artifact IS the
    # shared frozen input of the DUAL-PAPER A/B run. When the v2
    # generation is enabled, the v1.1.1 Paper BASELINE decision is
    # produced from the SAME research artifact + the SAME exact
    # persisted market snapshot: the legacy fields (ranking /
    # market_consistency) are DERIVED deterministically after Market
    # Join (``derive_v1_research``) — a second research/model call for
    # the baseline is structurally impossible here. The v2 challenger
    # decision is produced by ``_run_v2_decisions`` from the same
    # inputs (see ``v2-decisions.json``).
    research: ResearchAssessment | None = None
    market = _market_from_candidate(candidate)
    if v2_enabled:
        try:
            payload = json.loads(
                research_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            payload = None
        if isinstance(payload, dict) and (
            "forecast_probabilities" in payload
            or payload.get("schema_version") == 2
        ):
            from trader.research_v2 import (
                ResearchV2Error,
                derive_v1_research,
                load_research_v2,
            )

            try:
                research_v2 = load_research_v2(
                    research_path, candidate.market_id
                )
            except (OSError, ValueError, ResearchV2Error) as exc:
                return _invalid_research_decision(
                    candidate,
                    match,
                    f"v2 research invalid: {type(exc).__name__}",
                )
            # R5 (PR #118 P0-4): the baseline restores the market from
            # the SAME frozen persisted snapshot row (quotes +
            # timestamp + id together) resolved ONCE at finalize start
            # and shared with the v2 challenger — never a re-resolved
            # "latest".
            if frozen_snapshot is None:
                return _invalid_research_decision(
                    candidate,
                    match,
                    "no saved market snapshot for the dual-paper join",
                )
            _, _, market = frozen_snapshot
            research = derive_v1_research(research_v2, market)

    if research is None:
        try:
            # Issue #220: route through load_research so the published_at
            # write-boundary check applies to legacy v1 re-entry too.
            research = load_research(research_path, candidate.market_id)
        except (OSError, ValueError) as exc:
            # Issue #650: the v2 (market-blind) research contract is the
            # SHARED write-side format of T-24 delegation — it outlived
            # the v2 challenger retirement (#415), so a v2-shaped file
            # on the v1-only finalize path (v2_sampling_enabled=False)
            # is a PERSISTENCE break, not invalid research. Detect the
            # v2 shape (same probe as the v2_enabled branch) and
            # recover via the deterministic Market Join projection
            # (load_research_v2 + derive_v1_research) — read-side
            # compatibility ONLY: no new v2 paper decisions are sampled
            # and the #415 retirement ruling is untouched.
            payload = None
            try:
                payload = json.loads(research_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            if isinstance(payload, dict) and (
                "forecast_probabilities" in payload
                or payload.get("schema_version") == 2
            ):
                from trader.research_v2 import (
                    ResearchV2Error,
                    derive_v1_research,
                    load_research_v2,
                )

                try:
                    research_v2 = load_research_v2(
                        research_path, candidate.market_id
                    )
                except (OSError, ValueError, ResearchV2Error) as v2_exc:
                    return _invalid_research_decision(
                        candidate,
                        match,
                        f"v2 research invalid: {type(v2_exc).__name__}",
                    )
                # Same frozen-snapshot contract as the v2_enabled
                # branch: the v1-compatible projection needs the
                # persisted market snapshot for the deterministic
                # Market Join. On the v2-disabled path no frozen
                # checkpoint exists (it is a dual-paper artifact), so
                # the snapshot is resolved by identity from storage:
                # the run already passed prepare (which persisted its
                # scan snapshot), and market_snapshots is append-only
                # write-once — the id is recorded on the strategy row
                # for lineage, same as the v2 branch.
                snapshot_for_join = frozen_snapshot
                if snapshot_for_join is None:
                    try:
                        snapshot_for_join = (
                            storage.latest_market_snapshot(
                                candidate.market_id
                            )
                        )
                    except LookupError:
                        return _invalid_research_decision(
                            candidate,
                            match,
                            "no saved market snapshot for the market join",
                        )
                _, _, market = snapshot_for_join
                research = derive_v1_research(research_v2, market)
            else:
                return _invalid_research_decision(
                    candidate,
                    match,
                    f"research invalid: {type(exc).__name__}",
                )
    if research.market_id != candidate.market_id:
        return _invalid_research_decision(
            candidate,
            match,
            "research market_id does not match candidate",
            research,
        )

    active_definition = next(
        (
            definition
            for definition in config.strategies
            if definition.key == config.trading.active_strategy_key
            and definition.lifecycle is StrategyLifecycle.LIVE
        ),
        None,
    )
    if active_definition is None:
        return _invalid_research_decision(
            candidate,
            match,
            "No live strategy definition is configured",
            research,
        )
    validation_blockers = _research_blockers(
        market,
        research,
        active_definition,
    )
    if validation_blockers:
        return DailyCandidateDecision(
            candidate_key=candidate.candidate_key,
            market_id=candidate.market_id,
            match=match,
            research_status="invalid",
            research=research,
            decision="no_trade",
            blockers=validation_blockers,
            strategies=(),
            recommended_strategy_id=None,
        )

    # Issue #53: reject born-expired persistence. If the strategy's
    # valid_until for this phase is already in the past, persisting it
    # would only write a row that preflight must immediately block
    # ("strategy expired") and feed the duplicate-data problem
    # (#28/#45). Record the terminal no_trade outcome with an explicit
    # blocker and persist nothing: no research row, no strategy rows,
    # no preflight calls. This also stops post-kickoff finalize churn.
    expiry = strategy_expiry(market.kickoff_at, phase)
    if expiry <= now.astimezone(UTC):
        return DailyCandidateDecision(
            candidate_key=candidate.candidate_key,
            market_id=candidate.market_id,
            match=match,
            research_status="accepted",
            research=research,
            decision="no_trade",
            blockers=(
                "trading window closed at "
                f"{expiry.isoformat().replace('+00:00', 'Z')}; "
                "strategy would be born-expired",
            ),
            strategies=(),
            recommended_strategy_id=None,
        )

    research_id = f"daily-{run_id}-{candidate.candidate_key}{strategy_infix}"
    storage.save_research(research_id, phase, research, now)
    candidate_blocker = global_blocker
    if (
        phase == "T2"
        and candidate_blocker is None
        and storage.has_open_order_for_market(candidate.market_id)
    ):
        candidate_blocker = (
            "stale project order is still open; explicit cancel required"
        )
    comparisons = []
    saved_strategy_ids = []
    conservative_strategy = None
    definitions = tuple(
        definition
        for definition in config.strategies
        if definition.key == config.trading.active_strategy_key
        and definition.lifecycle
        in (StrategyLifecycle.LIVE, StrategyLifecycle.SHADOW)
    )
    for definition in definitions:
        version_id = definition.version.replace(".", "_")
        modes = (
            (StrategyMode.CONSERVATIVE,)
            if definition.key == STRATEGY_KEY
            else tuple(StrategyMode)
        )
        for mode in modes:
            strategy_id = (
                f"daily-{run_id}-{candidate.candidate_key}"
                f"{strategy_infix}-{version_id}-{mode.value}"
            )
            try:
                strategy = build_versioned_candidate(
                    definition,
                    market,
                    research,
                    mode,
                )
                storage.save_strategy(
                    strategy_id,
                    research_id,
                    strategy,
                    strategy_expiry(market.kickoff_at, phase),
                    definition=definition,
                    code_revision=strategy_code_revision(
                        definition,
                    ),
                    market_snapshot_id=(
                        frozen_snapshot[0] if frozen_snapshot else None
                    ),
                )
                saved_strategy_ids.append(strategy_id)
                if (
                    definition.lifecycle is StrategyLifecycle.LIVE
                    and mode is StrategyMode.CONSERVATIVE
                ):
                    conservative_strategy = strategy
                lifecycle_blocker = (
                    None
                    if definition.lifecycle is StrategyLifecycle.LIVE
                    else "strategy definition is not live"
                )
                comparisons.append(
                    _preflight_comparison(
                        strategy_id=strategy_id,
                        strategy=strategy,
                        strategy_key=definition.key,
                        strategy_version=definition.version,
                        lifecycle=definition.lifecycle,
                        now=now,
                        preflight_strategy=preflight_strategy,
                        global_blocker=candidate_blocker or lifecycle_blocker,
                        frozen_market=(
                            frozen_snapshot[2]
                            if (v2_enabled and frozen_snapshot is not None)
                            else None
                        ),
                        frozen_equity=(
                            frozen_equity if v2_enabled else _EQUITY_UNBOUND
                        ),
                    )
                )
            except Exception as exc:
                comparisons.append(
                    DailyStrategyComparison(
                        strategy_id=strategy_id,
                        strategy_key=definition.key,
                        strategy_version=definition.version,
                        lifecycle=definition.lifecycle,
                        mode=mode,
                        ready=False,
                        covered_outcomes=(),
                        excluded_outcome=None,
                        token_id=None,
                        limit_price=None,
                        current_ask=None,
                        min_order_size=None,
                        minimum_required_cost=None,
                        risk_budget=None,
                        target_size=None,
                        max_loss=None,
                        profit_if_hit=None,
                        blockers=(
                            f"strategy unavailable: {type(exc).__name__}",
                        ),
                    )
                )

    if phase == "T2" and saved_strategy_ids:
        storage.supersede_strategies(
            candidate.market_id, tuple(saved_strategy_ids)
        )
    elif phase == "T24" and saved_strategy_ids:
        # Supersede older T24 candidate strategies for the same market
        # to prevent duplicate strategy accumulation across fingerprints
        storage.supersede_strategies(
            candidate.market_id, tuple(saved_strategy_ids)
        )

    comparison_tuple = tuple(comparisons)
    conservative = next(
        (
            row
            for row in comparison_tuple
            if row.mode is StrategyMode.CONSERVATIVE
            and row.lifecycle is StrategyLifecycle.LIVE
        ),
        None,
    )
    if conservative is None:
        return DailyCandidateDecision(
            candidate_key=candidate.candidate_key,
            market_id=candidate.market_id,
            match=match,
            research_status="accepted",
            research=research,
            decision="no_trade",
            blockers=("No live conservative strategy is configured",),
            strategies=comparison_tuple,
            recommended_strategy_id=None,
        )
    if conservative.ready:
        # R5 (PR #118 P0-1): the A/B rollout is FORCED paper-only. The
        # v1.1.1 baseline lands a canonical paper order + confirmed
        # paper fill through the SAME deterministic adapter as the v2
        # challenger (same best-ask taker fill rule, same shared
        # platform-fee model) — never dependent on the global
        # trading.paper_trading flag, and never a decision-only
        # "recommend" row in the dual-paper run.
        if v2_enabled and conservative_strategy is not None:
            from trader.models import Outcome as _Outcome
            from trader.paper_execution import (
                existing_paper_order,
                existing_v1_paper_order_for_market_phase,
                paper_fill_quote,
                paper_order_idempotency_key,
                record_paper_order_and_fill,
                verify_paper_order_recovery,
            )
            from trader.risk_v2 import RiskCapsV2, evaluate_risk_v2
            from trader.strategy_versions import ImplementationGeneration

            _baseline = conservative_strategy
            try:
                _outcome = _Outcome(_baseline.covered_outcomes[0].value)
                # R7 (PR #118, item 3): the paper order's stake/risk is
                # the REAL frozen preflight sizing — the exact
                # target_size / max_loss / limit_price the production
                # eligibility preflight computed for this decision —
                # never a recomputation from the strategy candidate
                # (candidate estimates and preflight sizing may
                # legitimately diverge).
                if (
                    conservative.target_size is None
                    or conservative.max_loss is None
                    or conservative.limit_price is None
                ):
                    raise ValueError(
                        "preflight sizing unavailable: target_size/"
                        "max_loss/limit_price missing from the frozen "
                        "eligibility report"
                    )
                _size = conservative.target_size
                _max_loss = conservative.max_loss
                # R10 (final review blocker): recovery-first retry.
                # If the deterministic paper commitment for THIS
                # lineage is ALREADY on the books (order landed, plan
                # write crashed), the retry is a RECOVERY: verify the
                # immutable content, then land the idempotent write
                # below WITHOUT re-running the risk/count gates —
                # the existing commitment already consumed them, and
                # re-evaluating would count the SAME max_loss/order
                # against itself (wrong cap block near the amount
                # cap / breaker trip at the 200/day high-water
                # mark). Content drift fails closed; only a DISTINCT
                # new commitment walks the gates.
                _existing_paper = existing_paper_order(
                    storage,
                    idempotency_key=paper_order_idempotency_key(
                        conservative.strategy_id
                    ),
                )
                # Issue #296: (market, decision_phase) gate result —
                # set by the NEW-commitment branch below; stays None
                # on a same-lineage recovery retry (unchanged
                # crash-recovery semantics).
                _market_phase_order = None
                if _existing_paper is not None:
                    _recovery_token_id, _ = paper_fill_quote(
                        market, _outcome
                    )
                    verify_paper_order_recovery(
                        _existing_paper,
                        strategy_id=conservative.strategy_id,
                        outcome=_outcome.value,
                        token_id=_recovery_token_id,
                        size=_size,
                        limit_price=conservative.limit_price,
                        max_loss=_max_loss,
                    )
                else:
                    # Issue #296: order-level idempotency keyed on
                    # (market_id, decision_phase), NOT strategy_id.
                    # A research rewrite changes the T-24 fingerprint
                    # suffix in strategy_id, so the lineage key above
                    # misses and a catch-up re-finalize used to land a
                    # DUPLICATE paper order. One v1 baseline commitment
                    # per (market, phase) is the economic identity; a
                    # hit means this market+phase is ALREADY on the
                    # books — skip the placement (auditable journal
                    # below) and skip the risk/count gates (the
                    # existing commitment already consumed them;
                    # re-running would double-count its own max_loss).
                    # Fail-closed: a query error propagates to the
                    # outer handler and blocks the order entirely.
                    # The SAME-lineage crash-recovery branch above is
                    # untouched; T-2's independent channel is keyed by
                    # decision_phase and still lands its own order.
                    _market_phase_order = (
                        existing_v1_paper_order_for_market_phase(
                            storage,
                            market_id=candidate.market_id,
                            decision_phase=phase,
                        )
                    )
                    if _market_phase_order is not None:
                        # P2-1 (issue #296 review): the gate is
                        # SKIP-based, so a fingerprint-drift loop
                        # lands no orders the order-count breaker can
                        # see. The skip journal itself restores
                        # "duplicate submission is detectable": count
                        # today's skips for THIS book and trip a
                        # dedicated breaker on a runaway loop.
                        _skips_today = idempotency_skip_count(
                            storage, now.date()
                        )
                        _skip_breaker_ok, _skip_breaker_reason = (
                            check_idempotency_skip_circuit_breaker(
                                _skips_today
                            )
                        )
                        if not _skip_breaker_ok:
                            try:
                                storage.record_audit(
                                    "idempotency_skip_circuit_breaker",
                                    {
                                        "book": "v1_1_1_paper_baseline",
                                        "skips_today": _skips_today,
                                        "reason": _skip_breaker_reason,
                                    },
                                    now,
                                )
                            except Exception:  # noqa: BLE001 — diagnostic
                                pass
                            return DailyCandidateDecision(
                                candidate_key=candidate.candidate_key,
                                market_id=candidate.market_id,
                                match=match,
                                research_status="accepted",
                                research=research,
                                decision="no_trade",
                                blockers=(
                                    "v1 paper book idempotency skip "
                                    "circuit breaker fail-closed",
                                    _skip_breaker_reason or "",
                                ),
                                strategies=comparison_tuple,
                                recommended_strategy_id=None,
                            )
                        try:
                            storage.record_audit(
                                "paper_order_idempotency_skip",
                                {
                                    "book": "v1_1_1_paper_baseline",
                                    "market_id": candidate.market_id,
                                    "decision_phase": phase,
                                    "existing_order_id": (
                                        _market_phase_order["id"]
                                    ),
                                    "existing_strategy_id": (
                                        _market_phase_order["strategy_id"]
                                    ),
                                    "skipped_strategy_id": (
                                        conservative.strategy_id
                                    ),
                                    "reason": (
                                        "existing v1 paper order for "
                                        "(market, decision_phase); duplicate "
                                        "placement skipped (issue #296)"
                                    ),
                                },
                                now,
                            )
                        except Exception as exc:  # noqa: BLE001 — fail closed
                            # P3-2: WITHOUT the durable skip journal the
                            # duplicate-placement detection property
                            # (P2-1) is gone — downgrade the skip to
                            # no_trade. Distinct blocker text separates
                            # this failure mode from the clean
                            # idempotency-skip no_trade below.
                            return DailyCandidateDecision(
                                candidate_key=candidate.candidate_key,
                                market_id=candidate.market_id,
                                match=match,
                                research_status="accepted",
                                research=research,
                                decision="no_trade",
                                blockers=(
                                    "v1 paper idempotency skip journal "
                                    "write failed (fail-closed downgrade "
                                    "to no_trade): "
                                    f"{type(exc).__name__}",
                                ),
                                strategies=comparison_tuple,
                                recommended_strategy_id=None,
                            )
                        logger.warning(
                            "issue #296 idempotency gate: market %s "
                            "phase %s already has v1 paper order %s "
                            "(strategy %s); skipping duplicate "
                            "placement for strategy %s",
                            candidate.market_id,
                            phase,
                            _market_phase_order["id"],
                            _market_phase_order["strategy_id"],
                            conservative.strategy_id,
                        )
                        # P1-1 (issue #296 review blocker): the skip
                        # must NOT surface as a "recommend" without a
                        # covering order — the new fingerprint
                        # strategy has NO order and NO generation
                        # marker, so the #110 C1/C2 cash-execution
                        # guard (reject_ab_rollout_cash_execution)
                        # cannot see it and an operator following the
                        # recommend guidance with --approve would open
                        # REAL duplicate cash exposure. Return no_trade
                        # (recommended_strategy_id=None): the plan
                        # markdown then emits no manual-execution
                        # guidance at all, and the blocker names the
                        # existing commitment for audit.
                        return DailyCandidateDecision(
                            candidate_key=candidate.candidate_key,
                            market_id=candidate.market_id,
                            match=match,
                            research_status="accepted",
                            research=research,
                            decision="no_trade",
                            blockers=(
                                "issue #296 idempotency gate: v1 paper "
                                f"order {_market_phase_order['id']} "
                                f"(strategy "
                                f"{_market_phase_order['strategy_id']}) "
                                "already committed for this market + "
                                f"{phase} phase; duplicate placement "
                                f"for strategy {conservative.strategy_id} "
                                "skipped",
                            ),
                            strategies=comparison_tuple,
                            recommended_strategy_id=None,
                        )
                    else:
                        # R7 (PR #118, item 2): the v1.1.1 baseline paper book
                        # is an ISOLATED generation-scoped risk book (same
                        # shape as the v2 challenger book): only V1_PAPER_BASELINE
                        # commitments consume it — never the v2 experiment
                        # budget and never the real portfolio authority.
                        _v2cfg = config.strategy_v2
                        _risk = evaluate_risk_v2(
                            storage,
                            market_id=candidate.market_id,
                            proposed_max_loss=_max_loss,
                            day=now.date(),
                            caps=RiskCapsV2(
                                per_market_cap_usd=_v2cfg.per_market_cap_usd,
                                daily_originated_cap_usd=(
                                    _v2cfg.daily_originated_cap_usd
                                ),
                                unresolved_cap_usd=_v2cfg.unresolved_cap_usd,
                            ),
                            generation=(
                                ImplementationGeneration.V1_PAPER_BASELINE.value
                            ),
                        )
                        if not _risk.ok:
                            return DailyCandidateDecision(
                                candidate_key=candidate.candidate_key,
                                market_id=candidate.market_id,
                                match=match,
                                research_status="accepted",
                                research=research,
                                decision="no_trade",
                                blockers=(
                                    "v1 paper risk book blocked",
                                    *_risk.reasons,
                                ),
                                strategies=comparison_tuple,
                                recommended_strategy_id=None,
                            )
                        # R8 (PR #118, P1-2): the SAME generation-scoped
                        # operational runaway breaker as the v2 book (#110
                        # acceptance 7): order count is NOT an economic gate —
                        # it detects duplicate submissions / scheduler loops
                        # — and it fails CLOSED with a durable diagnostic.
                        from trader.risk_v2 import (
                            check_order_circuit_breaker,
                            generation_order_count,
                        )

                        _orders_today = generation_order_count(
                            storage,
                            now.date(),
                            generation=(
                                ImplementationGeneration.V1_PAPER_BASELINE.value
                            ),
                        )
                        _breaker_ok, _breaker_reason = check_order_circuit_breaker(
                            "paper", orders_today=_orders_today
                        )
                        if not _breaker_ok:
                            try:
                                storage.record_audit(
                                    "order_circuit_breaker",
                                    {
                                        "book": "v1_1_1_paper_baseline",
                                        "orders_today": _orders_today,
                                        "reason": _breaker_reason,
                                    },
                                    now,
                                )
                            except Exception:  # noqa: BLE001 — diagnostic
                                pass
                            return DailyCandidateDecision(
                                candidate_key=candidate.candidate_key,
                                market_id=candidate.market_id,
                                match=match,
                                research_status="accepted",
                                research=research,
                                decision="no_trade",
                                blockers=(
                                    "v1 paper book operational circuit breaker "
                                    "fail-closed",
                                    _breaker_reason or "",
                                ),
                                strategies=comparison_tuple,
                                recommended_strategy_id=None,
                            )

                # a #296 gate hit already returned no_trade above;
                # here the market+phase is uncommitted — land the ONE
                # v1 baseline paper order for it
                record_paper_order_and_fill(
                        storage,
                        config=config,
                        strategy_id=conservative.strategy_id,
                        market=market,
                        outcome=_outcome,
                        size=_size,
                        limit_price=conservative.limit_price,
                        max_loss=_max_loss,
                        decision_ts=now,
                        payload_extra={
                            "ab_rollout": "v1.1.1-baseline",
                            "generation": (
                                ImplementationGeneration.V1_PAPER_BASELINE.value
                            ),
                            # R7 (item 5): reverse-lookup lineage — the
                            # SAME frozen research artifact hash + frozen
                            # snapshot id the v2 challenger persists.
                            "research_lineage_id": _research_lineage_id(
                                research_path
                            ),
                            "market_snapshot_id": (
                                frozen_snapshot[0] if frozen_snapshot else None
                            ),
                        },
                    )
            except Exception as exc:  # noqa: BLE001 — fail closed
                return DailyCandidateDecision(
                    candidate_key=candidate.candidate_key,
                    market_id=candidate.market_id,
                    match=match,
                    research_status="accepted",
                    research=research,
                    decision="no_trade",
                    blockers=(
                        "v1 paper execution failed: "
                        f"{type(exc).__name__}",
                    ),
                    strategies=comparison_tuple,
                    recommended_strategy_id=None,
                )
        return DailyCandidateDecision(
            candidate_key=candidate.candidate_key,
            market_id=candidate.market_id,
            match=match,
            research_status="accepted",
            research=research,
            decision="recommend",
            blockers=(),
            strategies=comparison_tuple,
            recommended_strategy_id=conservative.strategy_id,
        )
    return DailyCandidateDecision(
        candidate_key=candidate.candidate_key,
        market_id=candidate.market_id,
        match=match,
        research_status="accepted",
        research=research,
        decision="no_trade",
        blockers=(
            "Preferred conservative strategy is blocked",
            *conservative.blockers,
        ),
        strategies=comparison_tuple,
        recommended_strategy_id=None,
    )


def _invalid_research_decision(
    candidate: DailyCandidate,
    match: str,
    blocker: str,
    research: ResearchAssessment | None = None,
) -> DailyCandidateDecision:
    return DailyCandidateDecision(
        candidate_key=candidate.candidate_key,
        market_id=candidate.market_id,
        match=match,
        research_status="invalid",
        research=research,
        decision="no_trade",
        blockers=(blocker,),
        strategies=(),
        recommended_strategy_id=None,
    )


def _research_blockers(
    market: FootballMarket,
    research: ResearchAssessment,
    definition,
) -> tuple[str, ...]:
    return research_blockers_for_definition(definition, market, research)


def _eligibility_preflight(
    preflight: Callable[[str, datetime], Any],
    strategy_id: str,
    now: datetime,
    *,
    frozen_market: FootballMarket | None,
    frozen_equity: Any = _EQUITY_UNBOUND,
) -> Any:
    """Issue #110 hardening C3 + R9 (PR #118 P0-1): A/B eligibility
    judgments consume ONLY the decision context frozen at finalize
    start.

    When a frozen market is bound, callables that support the
    frozen-market binding (``ExecutionService.preflight_strategy`` /
    ``paper_baseline_preflight_strategy``) receive it so no live
    ``public.refresh_market`` read can influence eligibility. R9 adds
    the frozen reference equity binding: the paper baseline context is
    sized by the CHECKPOINT equity, never a retry-time
    ``latest_account_snapshot``. Legacy two-argument callables are
    invoked unchanged."""
    try:
        import inspect

        parameters = inspect.signature(preflight).parameters
    except (TypeError, ValueError):
        return preflight(strategy_id, now)
    kwargs: dict[str, Any] = {}
    if "market" in parameters and frozen_market is not None:
        kwargs["market"] = frozen_market
    if "frozen_equity" in parameters and frozen_equity is not _EQUITY_UNBOUND:
        kwargs["frozen_equity"] = frozen_equity
    if kwargs:
        return preflight(strategy_id, now, **kwargs)
    return preflight(strategy_id, now)


def _preflight_comparison(
    *,
    strategy_id: str,
    strategy: StrategyCandidate,
    strategy_key: str,
    strategy_version: str,
    lifecycle: StrategyLifecycle,
    now: datetime,
    preflight_strategy: Callable[[str, datetime], Any],
    global_blocker: str | None,
    frozen_market: FootballMarket | None = None,
    frozen_equity: Any = _EQUITY_UNBOUND,
) -> DailyStrategyComparison:
    if global_blocker is not None:
        return _static_comparison(
            strategy_id,
            strategy,
            strategy_key,
            strategy_version,
            lifecycle,
            (global_blocker,),
        )
    import time as _time
    _preflight_delays = (1.0, 2.0)
    report = None
    last_exc: Exception | None = None
    for _attempt in range(3):
        try:
            report = _eligibility_preflight(
                preflight_strategy,
                strategy_id,
                now,
                frozen_market=frozen_market,
                frozen_equity=frozen_equity,
            )
            break
        except Exception as exc:
            last_exc = exc
            if _attempt < 2:
                _time.sleep(_preflight_delays[_attempt])
    if report is None:
        return _static_comparison(
            strategy_id,
            strategy,
            strategy_key,
            strategy_version,
            lifecycle,
            (f"live preflight failed: {type(last_exc).__name__}",),
        )
    return DailyStrategyComparison(
        strategy_id=strategy_id,
        strategy_key=strategy_key,
        strategy_version=strategy_version,
        lifecycle=lifecycle,
        mode=strategy.mode,
        ready=bool(report.ready),
        covered_outcomes=strategy.covered_outcomes,
        excluded_outcome=strategy.excluded_outcome,
        token_id=strategy.instrument_token_id,
        limit_price=report.limit_price,
        current_ask=report.current_ask,
        min_order_size=report.min_order_size,
        minimum_required_cost=report.minimum_required_cost,
        risk_budget=report.risk_budget,
        target_size=report.target_size,
        max_loss=report.max_loss,
        profit_if_hit=report.profit_if_hit,
        blockers=tuple(report.blockers),
        max_loss_fraction=report.max_loss_fraction,
        risk_budget_multiplier=strategy.risk_budget_multiplier,
        reference_capital=report.reference_capital,
        cash_reserve=report.cash_reserve,
    )


def _static_comparison(
    strategy_id: str,
    strategy: StrategyCandidate,
    strategy_key: str,
    strategy_version: str,
    lifecycle: StrategyLifecycle,
    blockers: tuple[str, ...],
) -> DailyStrategyComparison:
    return DailyStrategyComparison(
        strategy_id=strategy_id,
        strategy_key=strategy_key,
        strategy_version=strategy_version,
        lifecycle=lifecycle,
        mode=strategy.mode,
        ready=False,
        covered_outcomes=strategy.covered_outcomes,
        excluded_outcome=strategy.excluded_outcome,
        token_id=strategy.instrument_token_id,
        limit_price=strategy.limit_price,
        current_ask=None,
        min_order_size=None,
        minimum_required_cost=None,
        risk_budget=None,
        target_size=None,
        max_loss=None,
        profit_if_hit=None,
        blockers=blockers,
        max_loss_fraction=strategy.max_loss_fraction,
        risk_budget_multiplier=strategy.risk_budget_multiplier,
    )


def _market_from_candidate(candidate: DailyCandidate) -> FootballMarket:
    return FootballMarket(
        market_id=candidate.market_id,
        event_id=candidate.event_id,
        question=candidate.question,
        competition=candidate.competition,
        home_team=candidate.home_team,
        away_team=candidate.away_team,
        kickoff_at=candidate.kickoff_utc,
        rules=candidate.rules,
        rules_verified=candidate.rules_verified,
        quotes=tuple(
            OutcomeQuote(
                outcome=quote.outcome,
                token_id=quote.yes_token_id,
                no_token_id=quote.no_token_id,
                best_bid=quote.best_bid,
                best_ask=quote.best_ask,
                no_bid=quote.no_bid,
                no_ask=quote.no_ask,
                min_order_size=quote.min_order_size,
                tick_size=quote.tick_size,
            )
            for quote in candidate.quotes
        ),
    )


def _validated_run_dir(runs_dir: Path, run_id: str) -> Path:
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("invalid daily run ID")
    try:
        datetime.strptime(run_id, RUN_ID_FORMAT)
    except ValueError as exc:
        raise ValueError("invalid daily run ID") from exc
    return runs_dir / run_id


def _t2_scope(
    manifest: DailyManifest, candidate_key: str | None
) -> tuple[DailyCandidate, ...]:
    if candidate_key is None:
        return manifest.candidates
    if not re.fullmatch(r"m\d{3}", candidate_key):
        raise ValueError("invalid candidate key")
    selected = tuple(
        candidate
        for candidate in manifest.candidates
        if candidate.candidate_key == candidate_key
    )
    if not selected:
        raise LookupError(f"candidate {candidate_key} does not exist")
    return selected


def _candidate_identity(candidate: DailyCandidate) -> tuple[object, ...]:
    quote_tokens = tuple(
        sorted(
            (
                quote.outcome.value,
                quote.yes_token_id,
                quote.no_token_id,
            )
            for quote in candidate.quotes
        )
    )
    # Three-way markets concatenate the win/draw/loss sub-market rule
    # blocks, and the public API may return those blocks in a different
    # order between the T-24 and T-2 observations. Compare the sorted
    # multiset of non-empty lines so genuine rule edits still fail the
    # identity check while sub-market block reordering does not.
    rule_lines = tuple(
        sorted(
            line.strip()
            for line in candidate.rules.splitlines()
            if line.strip()
        )
    )
    return (
        candidate.candidate_key,
        candidate.market_id,
        candidate.event_id,
        candidate.competition,
        candidate.home_team,
        candidate.away_team,
        rule_lines,
        candidate.rules_verified,
        quote_tokens,
    )


def _scoped_t2_run_dir(
    daily_run_dir: Path,
    *,
    candidate_key: str | None,
    lineage: str | None,
) -> Path:
    if candidate_key is None:
        if lineage is not None:
            raise ValueError("T2 lineage requires a candidate key")
        return daily_run_dir
    candidate_dir = daily_run_dir / "t2" / candidate_key
    if lineage is None:
        return candidate_dir
    if not lineage.strip():
        raise ValueError("T2 lineage must not be empty")
    lineage_key = sha256(lineage.encode("utf-8")).hexdigest()
    return candidate_dir / "lineages" / lineage_key


def _scoped_t2_input_fingerprint(scoped_run_dir: Path) -> str:
    digest = sha256()
    for path in (
        scoped_run_dir / "candidates.json",
        scoped_run_dir / "research-brief.md",
        scoped_run_dir / "prepared-manifest.sha256",
        *sorted((scoped_run_dir / "research").glob("*.json")),
    ):
        digest.update(path.name.encode("utf-8"))
        if path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"<missing>")
    return digest.hexdigest()


def _t24_input_fingerprint(
    daily_run_dir: Path, manifest: DailyManifest
) -> str:
    digest = sha256()
    paths = [daily_run_dir / "candidates.json"]
    paths.extend(
        daily_run_dir / "research" / f"{candidate.candidate_key}.json"
        for candidate in manifest.candidates
    )
    for path in paths:
        digest.update(path.relative_to(daily_run_dir).as_posix().encode("utf-8"))
        if path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"<missing>")
    return digest.hexdigest()


def _plan_matches_t24_inputs(
    plan: DailyStrategyPlan,
    manifest: DailyManifest,
    daily_run_dir: Path,
) -> bool:
    decisions = {decision.candidate_key: decision for decision in plan.candidates}
    if set(decisions) != {
        candidate.candidate_key for candidate in manifest.candidates
    }:
        return False
    for candidate in manifest.candidates:
        path = daily_run_dir / "research" / f"{candidate.candidate_key}.json"
        if not path.is_file():
            return False
        try:
            research = ResearchAssessment.model_validate_json(
                path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return False
        if decisions[candidate.candidate_key].research != research:
            return False
    return True


def _snapshot_t24_inputs(
    source: Path,
    destination: Path,
    manifest: DailyManifest,
) -> None:
    research_destination = destination / "research"
    research_destination.mkdir(parents=True)
    _atomic_write(
        destination / "candidates.json",
        (source / "candidates.json").read_text(encoding="utf-8"),
    )
    brief = source / "research-brief.md"
    if brief.is_file():
        _atomic_write(
            destination / "research-brief.md",
            brief.read_text(encoding="utf-8"),
        )
    for candidate in manifest.candidates:
        path = source / "research" / f"{candidate.candidate_key}.json"
        if path.is_file():
            _atomic_write(
                research_destination / path.name,
                path.read_text(encoding="utf-8"),
            )


def _snapshot_scoped_t2_inputs(source: Path, destination: Path) -> None:
    research_destination = destination / "research"
    research_destination.mkdir(parents=True)
    _atomic_write(
        destination / "candidates.json",
        (source / "candidates.json").read_text(encoding="utf-8"),
    )
    brief = source / "research-brief.md"
    if brief.is_file():
        _atomic_write(
            destination / "research-brief.md",
            brief.read_text(encoding="utf-8"),
        )
    manifest_fingerprint = source / "prepared-manifest.sha256"
    if manifest_fingerprint.is_file():
        _atomic_write(
            destination / "prepared-manifest.sha256",
            manifest_fingerprint.read_text(encoding="utf-8"),
        )
    for path in sorted((source / "research").glob("*.json")):
        _atomic_write(
            research_destination / path.name,
            path.read_text(encoding="utf-8"),
        )


def _verify_prepared_t2_manifest(run_dir: Path, manifest_path: Path) -> None:
    fingerprint_path = run_dir / "prepared-manifest.sha256"
    if not fingerprint_path.is_file():
        raise ValueError("prepared T2 manifest fingerprint is missing")
    expected = fingerprint_path.read_text(encoding="utf-8").strip()
    actual = sha256(manifest_path.read_bytes()).hexdigest()
    if expected != actual:
        raise ValueError("prepared T2 manifest fingerprint does not match")


def _strategy_plan_markdown(plan: DailyStrategyPlan) -> str:
    lines = [
        f"# Daily strategy plan {plan.run_id}",
        "",
        f"Preferred mode: {plan.preferred_mode.value}",
        "",
        "No order or cancellation was sent.",
    ]
    for candidate in plan.candidates:
        lines.extend(
            (
                "",
                f"## {candidate.candidate_key}: {candidate.match}",
                "",
                f"Decision: {candidate.decision.upper()}",
                f"Research: {candidate.research_status}",
            )
        )
        for blocker in candidate.blockers:
            lines.append(f"- Blocker: {blocker}")
        if candidate.strategies:
            lines.extend(
                (
                    "",
                    "| Mode | Status | Covered | Limit | Ask | Minimum | "
                    "Target | Risk scale | Reference capital | Cash reserve | "
                    "Max loss | Profit |",
                    "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
                )
            )
            for strategy in candidate.strategies:
                lines.append(
                    "| "
                    + " | ".join(
                        (
                            strategy.mode.value,
                            "READY" if strategy.ready else "NO TRADE",
                            "+".join(item.value for item in strategy.covered_outcomes)
                            or "N/A",
                            _display(strategy.limit_price),
                            _display(strategy.current_ask),
                            _display(strategy.min_order_size),
                            _display(strategy.target_size),
                            _display(strategy.risk_budget_multiplier),
                            _display(strategy.reference_capital),
                            _display(strategy.cash_reserve),
                            _display(strategy.max_loss),
                            _display(strategy.profit_if_hit),
                        )
                    )
                    + " |"
                )
                for blocker in strategy.blockers:
                    lines.append(
                        f"- {strategy.mode.value} blocker: {blocker}"
                    )
        if candidate.recommended_strategy_id is not None:
            lines.extend(
                (
                    "",
                    "Manual execution after operator approval:",
                    "",
                    "```powershell",
                    "python trader.py execute --strategy "
                    f"{candidate.recommended_strategy_id} --approve",
                    "```",
                )
            )
    return "\n".join(lines) + "\n"


def _candidate(candidate_key: str, market: FootballMarket) -> DailyCandidate:
    return DailyCandidate(
        candidate_key=candidate_key,
        market_id=market.market_id,
        event_id=market.event_id,
        question=market.question,
        competition=market.competition,
        home_team=market.home_team,
        away_team=market.away_team,
        kickoff_utc=market.kickoff_at.astimezone(UTC),
        kickoff_beijing=market.kickoff_at.astimezone(BEIJING),
        rules=market.rules,
        rules_verified=market.rules_verified,
        quotes=tuple(
            DailyQuote(
                outcome=quote.outcome,
                yes_token_id=quote.token_id,
                no_token_id=quote.no_token_id,
                best_bid=quote.best_bid,
                best_ask=quote.best_ask,
                no_bid=quote.no_bid,
                no_ask=quote.no_ask,
                yes_spread=_spread(quote.best_bid, quote.best_ask),
                no_spread=_spread(quote.no_bid, quote.no_ask),
                min_order_size=quote.min_order_size,
                tick_size=quote.tick_size,
            )
            for quote in market.quotes
        ),
    )


def _spread(bid: Decimal | None, ask: Decimal | None) -> Decimal | None:
    if bid is None or ask is None:
        return None
    return ask - bid


def _candidate_markdown(manifest: DailyManifest) -> str:
    lines = [
        f"# Daily candidates {manifest.run_id}",
        "",
        f"Eligible candidates: {len(manifest.candidates)}",
        "",
        (
            "| Key | Competition | Match | Beijing kickoff | Home ask | "
            "Draw ask | Away ask | Minimum shares |"
        ),
        "|---|---|---|---|---:|---:|---:|---:|",
    ]
    for candidate in manifest.candidates:
        quotes = {quote.outcome: quote for quote in candidate.quotes}
        minimums = [
            quote.min_order_size
            for quote in candidate.quotes
            if quote.min_order_size is not None
        ]
        minimum = max(minimums) if minimums else None
        lines.append(
            "| "
            + " | ".join(
                (
                    candidate.candidate_key,
                    candidate.competition,
                    f"{candidate.home_team} vs {candidate.away_team}",
                    candidate.kickoff_beijing.strftime("%Y-%m-%d %H:%M"),
                    _display(quotes[Outcome.HOME].best_ask),
                    _display(quotes[Outcome.DRAW].best_ask),
                    _display(quotes[Outcome.AWAY].best_ask),
                    _display(minimum),
                )
            )
            + " |"
        )
        for quote in candidate.quotes:
            if any(
                value is None
                for value in (
                    quote.best_bid,
                    quote.best_ask,
                    quote.no_bid,
                    quote.no_ask,
                    quote.min_order_size,
                    quote.tick_size,
                )
            ):
                lines.append(
                    f"\n- {candidate.candidate_key}/{quote.outcome.value}: "
                    "N/A field present"
                )
    return "\n".join(lines) + "\n"


def _research_brief(
    manifest: DailyManifest,
    *,
    phase: str = "T-24",
    research_folder: str = "research",
    now: datetime | None = None,
) -> str:
    keys = ", ".join(candidate.candidate_key for candidate in manifest.candidates)
    batch_limit = SCAN_RESEARCH_BATCH_LIMIT
    slot_hours = int(BASE_SCAN_SLOT_INTERVAL.total_seconds() // 3600)
    priority_candidates = _automation_research_priority(
        manifest, limit=batch_limit, now=now
    )
    priority_lines = "\n".join(
        f"- {candidate.candidate_key}: {candidate.home_team} vs "
        f"{candidate.away_team} ({candidate.competition}; kickoff "
        f"{candidate.kickoff_beijing.isoformat()})"
        for candidate in priority_candidates
    )
    local_plans = "\n".join(
        f"- {candidate.candidate_key} ({candidate.competition}; "
        f"{candidate.home_team} vs {candidate.away_team}): "
        f"{competition_research_guidance(candidate.competition).prompt_text()}"
        for candidate in manifest.candidates
    )
    stage_checks = (
        "At T-24, a confirmed lineup is normally unavailable. Do not veto solely "
        "for that reason when current availability, a reliable expected lineup, "
        "and both teams' match-cycle reporting have been checked."
        if phase == "T-24"
        else "At T-2, refresh late injuries, same-day availability, suspensions, "
        "official squad news, the latest reliable or confirmed lineup, venue "
        "weather, and any material late change. Do not reuse stale T-24 claims."
    )
    contingent_guidance = (
        "\n7. Optional `confirmation_conditions` (T-24 only, #658): you may "
        "attach explicit live-confirmation conditions to a candidate as a "
        "list of `{condition_id, description, severity, evidence_key}` "
        "objects. `severity` is the preset action when the condition is "
        "VIOLATED on later observable evidence and must be `downgrade` or "
        "`abstain`; `evidence_key` must be one of `lineups`, `injuries`, "
        "or `weather`. Every condition must reference a concretely "
        "observable pre-kickoff fact — which starters are confirmed "
        "(rotation size / key absences vs your expected XI), an injury or "
        "suspension added or removed relative to this report, or venue "
        "weather worsening to a stated threshold — because the T-40~T-30 "
        "live gate re-checks these against structured warehouse "
        "observations. A condition whose evidence is missing at decision "
        "time downgrades (never abstains). Omit the field entirely when "
        "no condition applies; do not attach vague or unobservable "
        "conditions."
        if phase == "T-24"
        else ""
    )
    return f"""# Codex {phase} research brief {manifest.run_id}

Research these candidates thoroughly: {keys or 'none'}. If one run cannot finish
all candidates, complete a smaller subset well and leave the rest missing for the
next run. Do not create a shallow low-confidence file merely to mark a candidate
complete.

## Automation priority batch

An unattended occurrence must complete only the unfinished candidates
listed in the machine-readable `scan_batch.batch_keys` field of the
`daily-run --source automation --json` output — the bounded occurrence
batch (at most {batch_limit} candidates, derived from the priority order
below). Each written `research/<candidate-key>.json` file is a durable
checkpoint: never redo a candidate whose file already exists; the next
occurrence resumes from the remaining set. The order below places any
candidate whose usable cutoff (kickoff − 60s) falls before the NEXT
scheduled base occurrence (every {slot_hours}h at 08:00/20:00 Beijing) FIRST —
this occurrence is its last serviceable slot — then orders by clearer
current market leadership and an earlier kickoff so bounded-loss
strategy has a realistic chance to pass its deterministic market
strength gate.

{priority_lines or '- none'}

## Required source process

1. Find each team's official local-language name from the league or club site.
2. Search the competition's primary local language before supplementing in
   English. Check the league and both clubs before aggregators.
3. Use this source ladder: official league/club and disciplinary pages; reliable
   local beat or major local sports reporting; independent form/statistics;
   venue weather and the published schedule for travel/rest context.
4. Betting previews and prediction sites may provide a contrary lead, but a
   single prediction site is never sufficient evidence for medium/high confidence.
5. {stage_checks} Weather or travel need not have a dedicated news article:
   verify them from forecast, venue, and schedule data and report only material
   effects.
6. Target at least three material evidence items from at least two independent
   publishers, including a primary/local source when available. A genuine full
   search that remains thin should use low confidence plus `limitations`; a
   time-limited or incomplete search should remain unfinished instead.{contingent_guidance}

## Candidate local-language plans

{local_plans or '- none'}

Use Codex web access; do not invent sources or probabilities. Save each result
as `{research_folder}/<candidate-key>.json` with this contract:

```json
{{
  "market_id": "full market ID from candidates.json",
  "researched_at": "UTC ISO-8601 timestamp",
  "ranking": ["home", "draw", "away"],
  "confidence": "high",
  "market_consistency": "aligned",
  "evidence": [
    {{
      "claim": "evidence claim",
      "source_url": "https://source.example/item",
      "source_name": "source name",
      "published_at": "UTC ISO-8601 timestamp",
      "supports": "home",
      "reliability_note": "why this source is usable"
    }}
  ],
  "veto_reasons": [],
  "limitations": ["non-material uncertainty or source limitation"],
  "contrary_case": "strongest evidence against the preferred result",
  "summary": "concise conclusion",
  "confirmation_conditions": [
    {{
      "condition_id": "no-new-key-absence",
      "description": "no new injury or suspension vs this report for the preferred side's expected XI",
      "severity": "downgrade",
      "evidence_key": "injuries"
    }}
  ]
}}
```

The `confirmation_conditions` field is optional (omit it entirely when no
condition applies; T-2 research never writes it) — see source-process item 7
for the contract.
"""


def rank_research_candidates(
    manifest: DailyManifest,
    *,
    now: datetime | None = None,
) -> tuple[DailyCandidate, ...]:
    """Deterministic research priority order over manifest candidates.

    Issue #54: the single ranking consumed by both the static
    research-brief priority hint and the machine-readable ``scan_batch``
    handed to each base scan occurrence — clearer current market
    leadership first (larger top-quote gap, then higher top quote),
    then earlier kickoff, then candidate key as the total-order
    tiebreaker. Repeated invocations over the same manifest produce
    the identical order, so batch selection is idempotent.

    Issue #54 R2 (review 4943983201, blocker 2): when ``now`` is given
    (every live batch projection passes it), a **deadline tier** is
    the FIRST sort key: a candidate whose usable cutoff (kickoff − 60s,
    the #53 kickoff-relative terminality / #55 scheduler boundary)
    falls before the NEXT scheduled base occurrence — the current
    occurrence is its last serviceable slot — outranks every
    stronger-leadership later-kickoff sibling. A candidate that was
    initially serviceable can therefore no longer expire solely
    because it sat behind the bounded research backlog; the
    ``BASE_SCAN_SLOT_INTERVAL`` cadence lets the queue drain
    (8 candidates per 12h slot) faster than candidates accumulate
    on average, but a burst of more than ``SCAN_RESEARCH_BATCH_LIMIT``
    candidates whose cutoffs all fall inside one final slot is a
    known hard throughput limit — not a guarantee of full coverage
    and not a ranking starvation — documented in
    docs/automation.md.

    Issue #75 (PR #78 R1 review 4989904014, blocker 1): the "NEXT
    scheduled base occurrence" is the TRUE next fixed grid point
    (Beijing 08:00/20:00, via ``trader.automation.next_base_occurrence``
    — ``BASE_SCAN_SLOT_INTERVAL`` is only its 12h length), never a
    rolling ``now + BASE_SCAN_SLOT_INTERVAL`` window. A retry at 19:50
    must see 20:00 ten minutes away, so a candidate kicking off before
    the next morning is served NOW; the old rolling window pushed that
    boundary to next-day 07:50 and wrongly over-admitted candidates.
    """

    # Imported here (not at module load) because trader.automation
    # imports from this module — same pattern as trader/evals.py.
    from trader.automation import next_base_occurrence

    def market_signal(candidate: DailyCandidate) -> tuple[Decimal, Decimal]:
        prices: list[Decimal] = []
        for quote in candidate.quotes:
            if quote.best_bid is not None and quote.best_ask is not None:
                prices.append((quote.best_bid + quote.best_ask) / Decimal("2"))
            elif quote.best_bid is not None:
                prices.append(quote.best_bid)
            elif quote.best_ask is not None:
                prices.append(quote.best_ask)
        ordered = sorted(prices, reverse=True)
        if not ordered:
            return Decimal("0"), Decimal("0")
        top = ordered[0]
        gap = top - ordered[1] if len(ordered) > 1 else Decimal("0")
        return top, gap

    def deadline_tier(candidate: DailyCandidate) -> int:
        if now is None:
            return 0
        return (
            0
            if strategy_expiry(candidate.kickoff_utc, "T2")
            < next_base_occurrence(now)
            else 1
        )

    signals = {
        candidate.candidate_key: market_signal(candidate)
        for candidate in manifest.candidates
    }
    ranked = sorted(
        manifest.candidates,
        key=lambda candidate: (
            deadline_tier(candidate),
            -signals[candidate.candidate_key][1],
            -signals[candidate.candidate_key][0],
            candidate.kickoff_utc,
            candidate.candidate_key,
        ),
    )
    return tuple(ranked)


def _automation_research_priority(
    manifest: DailyManifest,
    *,
    limit: int,
    now: datetime | None = None,
) -> tuple[DailyCandidate, ...]:
    if limit <= 0:
        return ()
    return rank_research_candidates(manifest, now=now)[:limit]


def _t2_research_brief(manifest: DailyManifest) -> str:
    return _research_brief(
        manifest,
        phase="T-2",
        research_folder="research-t2",
    )


def _display(value: object | None) -> str:
    return "N/A" if value is None else str(value)


def _atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
