import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from trader.fuse import DEFAULT_FUSE_RULES_PATH
from trader.models import ExecutionMode, StrategyLifecycle, StrategyMode

UnitFraction = Annotated[Decimal, Field(ge=0, le=1)]
PositiveDecimal = Annotated[Decimal, Field(gt=0)]
PositiveInt = Annotated[int, Field(gt=0)]
NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
CompetitionCodes = Annotated[tuple[NonEmptyString, ...], Field(min_length=1)]


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_match_fraction: UnitFraction = Decimal("0.01")
    per_match_cap_usd: PositiveDecimal = Decimal("8")
    daily_fraction: UnitFraction = Decimal("0.05")
    daily_cap_usd: PositiveDecimal = Decimal("40")
    unresolved_fraction: UnitFraction = Decimal("0.08")
    unresolved_cap_usd: PositiveDecimal = Decimal("62")


class TradingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: ExecutionMode = ExecutionMode.MANUAL
    strategy_mode: StrategyMode = StrategyMode.CONSERVATIVE
    active_strategy_key: NonEmptyString = "football_1x2_bounded_loss"
    balanced_single_threshold: UnitFraction = Decimal("0.60")
    t24_hours: PositiveInt = 24
    t2_hours: PositiveInt = 2
    paper_trading: bool = False  # dry-run mode: run full pipeline but skip actual order placement

    @model_validator(mode="after")
    def require_t24_after_t2(self) -> Self:
        if self.t24_hours <= self.t2_hours:
            raise ValueError("t24_hours must be greater than t2_hours")
        return self


class AutoTradingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    max_trade_fraction: UnitFraction = Decimal("0.01")
    max_trade_cap_usd: PositiveDecimal = Decimal("8")
    hard_trade_fraction: UnitFraction = Decimal("0.02")
    hard_trade_cap_usd: PositiveDecimal = Decimal("16")
    daily_fraction: UnitFraction = Decimal("0.03")
    daily_cap_usd: PositiveDecimal = Decimal("24")
    unresolved_fraction: UnitFraction = Decimal("0.03")
    unresolved_cap_usd: PositiveDecimal = Decimal("24")
    # R5 (PR #118 P0-3): per-market AGGREGATE worst-case loss cap
    # (#110 §8.3-1 — same-market strategies are not independent).
    # Defaults mirror the hard per-trade limits (conservative,
    # additive fail-closed: never looser than the existing budgets).
    per_market_fraction: UnitFraction = Decimal("0.02")
    per_market_cap_usd: PositiveDecimal = Decimal("16")
    # R4 (#110 acceptance 7): demoted — order count is NO LONGER a
    # normal economic eligibility gate. The amount-based budgets above
    # (daily/unresolved/hard limits, plus the cumulative
    # daily-originated-risk authority) are the economic gate; a count
    # far above them is an operational anomaly handled by the order
    # circuit breaker (trader.risk_v2). The field is retained as the
    # conservative lower bound the breaker reads until operators
    # remove it from config.toml.
    max_orders_per_day: PositiveInt = 3
    max_preflight_age_seconds: PositiveInt = 120

    @model_validator(mode="after")
    def require_ordered_trade_limits(self) -> Self:
        if self.max_trade_fraction > self.hard_trade_fraction:
            raise ValueError(
                "auto max_trade_fraction must not exceed hard_trade_fraction"
            )
        if self.max_trade_cap_usd > self.hard_trade_cap_usd:
            raise ValueError(
                "auto max_trade_cap_usd must not exceed hard_trade_cap_usd"
            )
        return self


class K3SpecialistsConfig(BaseModel):
    """Issue #77: K3 specialist delegation routing flags.

    These flags control ONLY cognition routing (which model performs a
    delegated cognitive task). They never bypass or alter risk limits,
    trading mode, scheduler authority, or fail-closed semantics. The
    master switch defaults to OFF; phase-level flags cascade only when
    the master switch is enabled.
    """

    model_config = ConfigDict(extra="forbid")

    # Issue #287: metadata-only model reference stamped into delegation
    # envelopes and ledger rows (requested_model). NEVER passed as a
    # spawn model parameter - the actually executed model is decided
    # by the OpenClaw agent config (spawn passes agentId only).
    # Default matches production since 2026-09-20 (gateway switched
    # polymarket-specialist primary from kimi/k3 to kimi/kimi-for-coding
    # - K2.8 Preview, Coding Plan base tier, 1M context).
    model_ref: NonEmptyString = "kimi/kimi-for-coding"
    enabled: bool = False
    t24_research: bool = True
    # Phase 2 (issue #77): single wrong-market hindsight attribution
    # delegation. Default OFF for phased rollout (T24 and Hindsight
    # rollouts must be independently controllable); cascades only when
    # the master switch is enabled (R1 review P1-1).
    hindsight_attribution: bool = False
    # Phase 3 (issue #77): evolution review pattern-synthesis delegation.
    # K3 = hypothesis generator only; submission still goes through the
    # deterministic submit_proposal firewall (no auto promotion).
    # Default OFF for phased rollout, independent of the other phases.
    evolution_review: bool = False
    # Phase 5 (issue #77): cross-model judge execution. Default OFF;
    # judge is an eval/quality layer only and never enters trading
    # authority. Bounded concurrency is explicit deterministic config
    # (never model-decided).
    cross_model_judge: bool = False
    judge_max_concurrent_cases: PositiveInt = 2
    judge_timeout_seconds: PositiveInt = 240
    judge_overall_run_budget_seconds: PositiveInt = 3600
    # Phase 4 (issue #77 §7.2): T-2 selective K3 escalation. T-2 stays
    # GLM-default; K3 may ONLY be spawned for a material ambiguity after
    # the deterministic deadline gate passes. Default OFF.
    t2_escalation: bool = False
    # Explicit contract (issue §7.2): the minimum remaining time to the
    # trading cutoff, in seconds, required before a K3 escalation spawn
    # is allowed. Pure deterministic config — never model-judged.
    t2_k3_minimum_window_seconds: PositiveInt = 900


class CompetitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codes: CompetitionCodes
    # Issue #63 P1-1 (R2 review P0-1): the SINGLE authoritative fuse
    # policy is the review-cron-maintained AUTO_TUNING_RULES.md fuse
    # table (league / 状态 / 熔断到期). The dispatcher derives its
    # fused-league set from that file via trader.fuse — with expiry
    # semantics — instead of a static non-expiring mirror here.
    fuse_rules_path: NonEmptyString = str(DEFAULT_FUSE_RULES_PATH)


class StrategyDefinitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: NonEmptyString
    version: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^\d+\.\d+\.\d+$"),
    ]
    lifecycle: StrategyLifecycle
    payload_schema_version: PositiveInt = 1
    parameters: dict[NonEmptyString, NonEmptyString]
    implementation_generation: NonEmptyString | None = None


def _default_strategy_definitions() -> tuple[StrategyDefinitionConfig, ...]:
    return (
        StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.0.0",
            lifecycle=StrategyLifecycle.RETIRED,
            payload_schema_version=1,
            parameters={"max_loss_fraction": "0.20"},
        ),
        StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.1.0",
            lifecycle=StrategyLifecycle.RETIRED,
            payload_schema_version=2,
            parameters={
                "max_loss_fraction": "0.20",
                "minimum_top_probability": "0.42",
                "minimum_top_gap": "0.10",
                "strong_top_probability": "0.55",
                "strong_top_gap": "0.15",
                "standard_risk_multiplier": "0.50",
                "strong_risk_multiplier": "1.00",
                "minimum_evidence_sources": "2",
            },
        ),
        StrategyDefinitionConfig(
            key="football_1x2_bounded_loss",
            version="1.1.1",
            lifecycle=StrategyLifecycle.LIVE,
            payload_schema_version=2,
            parameters={
                "max_loss_fraction": "0.20",
                "minimum_top_probability": "0.42",
                "minimum_top_gap": "0.10",
                "strong_top_probability": "0.55",
                "strong_top_gap": "0.15",
                "standard_risk_multiplier": "0.50",
                "strong_risk_multiplier": "1.00",
                "minimum_evidence_sources": "2",
            },
        ),
    )


class StrategyV2Config(BaseModel):
    """Issue #110 strategy-v2 deterministic knobs (config-driven).

    Not model-decided / promotion-tuned: conservative v2 defaults
    until calibration + market-relative-skill evidence justifies
    review (issue §8.5: initial live risk NOT enlarged).
    """

    model_config = ConfigDict(extra="forbid")

    # R1 (PR #118 P0-2): v2 runs as a dual-track counterfactual/paper
    # pipeline NEXT TO the unchanged v1.1.1 paper baseline. Default OFF: enabling it
    # is an explicit operator decision; it never auto-goes-live.
    enabled: bool = False
    research_folder: str = "research-v2"
    # Phase A: research contract
    research_contract_version: int = Field(default=2, ge=2)
    # Phase C: conservative blend p_trade = lambda*p_cal + (1-lambda)*q_mid
    blend_lambda: UnitFraction = Decimal("0.25")
    # Phase C: fractional Kelly sizing
    kelly_discount: UnitFraction = Decimal("0.25")
    min_net_edge: UnitFraction = Decimal("0.02")
    max_loss_fraction: UnitFraction = Decimal("0.01")
    # Phase B: market join
    fee_slippage_buffer: UnitFraction = Decimal("0.01")
    max_market_snapshot_age_seconds: PositiveInt = 3600
    # Phase D: risk v2 caps (USD) — deliberately conservative, and
    # never looser than the legacy v1.1.1 automatic limits so the v2
    # authority is additive fail-closed, not a relaxation
    # (per-market >= hard_trade_cap_usd, daily >= daily_cap_usd,
    # unresolved >= unresolved_cap_usd).
    per_market_cap_usd: PositiveDecimal = Decimal("16")
    daily_originated_cap_usd: PositiveDecimal = Decimal("40")
    unresolved_cap_usd: PositiveDecimal = Decimal("62")
    # R4: same-caliber paper execution semantics for the v2 paper
    # challenger. The paper fill fee is computed by the SHARED
    # platform-fee model (``trader.fees.platform_fee``) from these
    # declared descriptor parameters — exactly the surface the v1
    # fee reconstruction uses — never a hand-assumed ``fee=0``.
    # Defaults mirror the live taker schedule (currently zero-rate,
    # p*(1-p)^3 shape): a zero fee is a MODELED outcome of the
    # descriptor, not an assumption.
    paper_fee_rate: Decimal = Field(default=Decimal("0"), ge=0)
    paper_fee_exponent: int = Field(default=3, ge=0)
    paper_fee_taker_only: bool = True
    # #126 Phase D (second slice): wire FootballFeatureSnapshotV1 into
    # the T-24 research delegation inputs (input_refs + structured
    # feature block) and stamp research_regime="B". DEFAULT OFF: the
    # regime-B production switch is an explicit user ruling — flipping
    # it makes the FIRST post-flip T-24 scan the new-caliber starting
    # point (cohort counts restart from zero; regime A stays archived).
    # Snapshot build failures NEVER block a delegation (fail-closed,
    # recorded as feature_snapshot_status="build_failed:<reason>").
    feature_snapshot_in_research: bool = False
    # #253: market-blind lesson-context injection into the V2 T-24
    # research delegation prompt (default OFF — the envelope stays
    # byte-identical until the flag is explicitly flipped). Lesson
    # retrieval/whitelisting is fail-open: a missing registry degrades
    # the delegation (no lesson block), it never blocks it.
    # R1-P2-2: DEPRECATED dead knob — nothing in the live T-24 dispatch
    # reads it anymore (#551 PR-3 rewired injection to
    # strategy_v2.domain_insight_injection and the v1s arm flag).
    # Kept as a parseable config surface so existing config.toml files
    # and the #272 regime-C readiness tooling keep working; the live
    # ON switch is the PR-3 flags, not this one.
    lesson_context_in_research: bool = False
    # #126 Phase D: the UTC instant research regime B became
    # effective (feature_snapshot_in_research flipped ON at/after
    # this instant). REPORTING-ONLY provenance: the head-to-head
    # report segments cohorts at this boundary and recounts regime-B
    # samples from zero; None keeps every sample in regime A.
    research_regime_b_effective: str | None = None


def strategy_v2_config_revision(v2_config: StrategyV2Config) -> str:
    """R5 (PR #118 P1-4): canonical identity of the DECISION-AFFECTING
    v2 configuration.

    A deterministic sha256 over the sorted canonical serialization of
    every ``strategy_v2`` knob (blend λ, Kelly discount, min edge,
    fee/slippage buffer, risk caps, paper fee descriptor, snapshot
    age, enabled flag...). This is the ``config_revision`` provenance
    field: the same git code revision with different knobs is a
    DIFFERENT decision identity (fitness attribution needs it). The
    repo code revision is recorded separately (``code_revision``).
    """
    import hashlib
    import json as _json

    payload = {
        str(key): str(value)
        for key, value in sorted(v2_config.model_dump().items())
    }
    digest = hashlib.sha256(
        _json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return f"sha256:{digest}"


def ab_decision_config_revision(config: "AppConfig") -> str:
    """R9 (PR #118 P0-1): canonical identity of ALL decision-affecting
    configuration of the dual-paper finalize — not just ``strategy_v2``.

    The v1.1.1 Paper baseline is sized by ``config.risk`` and the ACTIVE
    v1 strategy definition/parameters, so those are part of the same
    immutable A/B decision identity: a drift of ANY of them between the
    frozen decision context (``frozen-snapshots.json``) and a retry fails
    closed (see ``trader.daily._verify_frozen_config_revision``) instead
    of silently recomputing a different A/B decision."""
    import hashlib
    import json as _json

    v2 = getattr(config, "strategy_v2", None)
    payload: dict[str, Any] = {
        "strategy_v2": (
            strategy_v2_config_revision(v2) if v2 is not None else None
        )
    }
    risk = getattr(config, "risk", None)
    if risk is not None:
        payload["risk"] = {
            str(key): str(value)
            for key, value in sorted(risk.model_dump().items())
        }
    active_key = getattr(
        getattr(config, "trading", None), "active_strategy_key", None
    )
    definitions = []
    for definition in getattr(config, "strategies", ()) or ():
        if active_key is not None and definition.key != active_key:
            continue
        definitions.append(
            {
                str(key): str(value)
                for key, value in sorted(definition.model_dump().items())
            }
        )
    payload["active_v1_definitions"] = definitions
    digest = hashlib.sha256(
        _json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return f"sha256:{digest}"


class ResearchRegimeBoundaryConfig(BaseModel):
    """One research-regime boundary (#181 §5/§6, REPORTING-ONLY).

    ``name`` is the regime label for samples whose decision_ts >=
    ``effective`` and before the next boundary ("A" is implicit for
    everything before the first boundary). This registry is the SSOT
    for regime segmentation; ``strategy_v2.research_regime_b_effective``
    remains the pipeline_v2 consumer field and is drift-guarded against
    this registry by test.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    effective: str = Field(min_length=1)
    note: str | None = None


class ResearchRegimesConfig(BaseModel):
    """Ordered registry of research-regime boundaries (reporting-only)."""

    model_config = ConfigDict(extra="forbid")

    boundaries: tuple[ResearchRegimeBoundaryConfig, ...] = Field(default=())


class V1LShadowConfig(BaseModel):
    """#420 V1L shadow-arm configuration (ISOLATED arm identity).

    Deliberately a TOP-LEVEL section — NOT under ``[strategy_v2]`` —
    so ``strategy_v2_config_revision`` (the v1.1.1 live A/B decision
    identity hash) is byte-for-byte unaffected by enabling V1L: the
    baseline cohort's ``config_revision`` must not drift when the
    shadow arm is switched on (frozen-snapshot verification fails
    closed on any drift of that hash).

    The production flag ``strategy_v2.lesson_context_in_research``
    stays OFF; the V1L arm is the ONLY sanctioned lesson-injection
    path while the experiment runs (single-variable shadow per the
    #420 charter).
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    #: lesson-registry IDs allowed to inject into the V1L research
    #: prompt. Must be non-empty when enabled (an empty whitelist
    #: would be a silently-empty treatment arm).
    lesson_whitelist: tuple[str, ...] = ()

    @model_validator(mode="after")
    def require_whitelist_when_enabled(self) -> "V1LShadowConfig":
        # #420 review P2-1: while the experiment runs, the config
        # whitelist MUST equal the SSOT carrier whitelist
        # (trader.lessons.v1l.V1L_HYPOTHESIS_CARRIERS) — otherwise the
        # readiness checklist's carrier exception (which reads the
        # SSOT) would certify a treatment arm that differs from the
        # one actually dispatched (留证口径 vs treatment 漂移).
        from trader.lessons.v1l import V1L_HYPOTHESIS_CARRIERS

        if not self.enabled:
            return self
        if not self.lesson_whitelist:
            raise ValueError(
                "v1l_shadow.enabled=true requires a non-empty "
                "lesson_whitelist (#420: empty treatment arm)"
            )
        if set(self.lesson_whitelist) != set(V1L_HYPOTHESIS_CARRIERS):
            raise ValueError(
                "v1l_shadow.lesson_whitelist must equal the SSOT "
                "carrier whitelist ("
                + "+".join(V1L_HYPOTHESIS_CARRIERS)
                + ") while #420 runs — edit "
                "trader.lessons.v1l.V1L_HYPOTHESIS_CARRIERS to change "
                "the treatment"
            )
        return self


class V1SShadowConfig(BaseModel):
    """#427 V1S shadow-arm configuration (ISOLATED arm identity).

    Top-level — NOT under ``[strategy_v2]`` — for the same reason as
    the #420 V1L section: ``strategy_v2_config_revision`` (the live
    v1.1.1 decision identity hash) must stay byte-for-byte unaffected
    by enabling the shadow arm.

    The arm's single variable is the saturated PIT data block
    (``trader.football.pit_saturated``); the production flag
    ``strategy_v2.feature_snapshot_in_research`` stays OFF and the
    V1S block is injected only through this section. Prediction-only:
    the arm never places orders.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False

    #: #434 P2: V1S producer model override (metadata model_ref +
    #: spawn-level model pin). ``None`` (default) keeps the resolved
    #: K3-family primary and the original three-state quota gate;
    #: setting it to the repo GLM fallback ref pins the arm's producer
    #: to GLM directly, skipping the daily kimi-403 probe while the
    #: gate stays as the fail-closed backstop.
    model_ref: str | None = None

    #: #551 PR-3: inject SUPPORTED domain lessons into this shadow
    #: arm's T-24 research prompt (the BLIND arm stays lesson-free
    #: while the v1.1.1 live arm injects, enabling the same-pitch
    #: dual-arm contrast). Gated on the app-level master switch
    #: ``domain_insight_injection``; the arm stays PIT-saturation
    #: single-variable when either flag is OFF.
    domain_insight_injection: bool = False


class LiveGateConfig(BaseModel):
    """#658/#662: the T-40~T-30 live-gate window (shadow) wiring.

    Config-gated (not a cron flag) so the merged production cron line
    ``--ledger`` activates the LLM micro-decision exactly when this
    code reaches the production checkout — no crontab edit at merge
    time. The LLM hook is a MINUTE-LEVEL single call per fixture, not
    the 17-minute research delegation; the per-window call budget is
    the cost guard (over-budget fixtures fall back to the phase-1
    rule engine — still a decision, never a skip).
    """

    model_config = ConfigDict(extra="forbid")

    llm_enabled: bool = False
    llm_timeout_seconds: PositiveInt = 120
    llm_max_calls_per_window: PositiveInt = 4
    #: OpenClaw agent id routing the call (the deployed specialist
    #: profile carries the configured provider fallback chain).
    llm_agent_id: NonEmptyString = "polymarket-specialist"


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research_regimes: ResearchRegimesConfig = Field(
        default_factory=ResearchRegimesConfig
    )

    #: #420 V1L shadow arm (hypothesis-carrier lesson injection).
    #: Default OFF; absent section = factory default (baseline
    #: configs keep loading unchanged).
    v1l_shadow: V1LShadowConfig = Field(default_factory=V1LShadowConfig)

    #: #427 V1S shadow arm (saturated PIT data block injection).
    #: Default OFF; absent section = factory default (baseline
    #: configs keep loading unchanged).
    v1s_shadow: V1SShadowConfig = Field(default_factory=V1SShadowConfig)

    #: #551 PR-3: master switch for SUPPORTED domain-lesson injection
    #: into the T-24 research prompts of the v1.1.1 LIVE arm and the
    #: V1S shadow arm (the V2 envelope assembly point is retired).
    #: Top-level — NOT under ``[strategy_v2]`` — so
    #: ``strategy_v2_config_revision`` (the live decision identity
    #: hash) stays byte-for-byte unaffected by the injection
    #: experiment. DEFAULT OFF: flipping it is an explicit operator
    #: decision and the live prompt is byte-identical until then.
    domain_insight_injection: bool = False

    #: #662 live-gate window wiring (shadow). Default OFF factory;
    #: the repo ``config.toml`` ships it enabled so the merged cron
    #: line activates the LLM micro-decision at merge.
    live_gate: LiveGateConfig = Field(default_factory=LiveGateConfig)

    risk: RiskConfig
    trading: TradingConfig
    auto_trading: AutoTradingConfig = Field(default_factory=AutoTradingConfig)
    k3_specialists: K3SpecialistsConfig = Field(default_factory=K3SpecialistsConfig)
    strategy_v2: StrategyV2Config = Field(default_factory=StrategyV2Config)
    competitions: CompetitionConfig
    strategies: tuple[StrategyDefinitionConfig, ...] = Field(
        default_factory=_default_strategy_definitions,
        min_length=1,
    )

    @model_validator(mode="after")
    def require_unique_strategy_versions_and_one_live_per_key(self) -> Self:
        identities = [(item.key, item.version) for item in self.strategies]
        if len(identities) != len(set(identities)):
            raise ValueError("strategy key and version must be unique")
        live_keys = [
            item.key
            for item in self.strategies
            if item.lifecycle is StrategyLifecycle.LIVE
        ]
        if len(live_keys) != len(set(live_keys)):
            raise ValueError("strategy key may have only one live version")
        return self


def load_config(path: str | Path = "config.toml") -> AppConfig:
    with Path(path).open("rb") as config_file:
        config_data = tomllib.load(config_file)
    return AppConfig.model_validate(config_data)


def load_config_from_text(text: str) -> AppConfig:
    """Validate a config document without writing it to disk."""
    return AppConfig.model_validate(tomllib.loads(text))
