import hashlib
import json
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path

from trader.bounded_loss_strategy import build_bounded_loss_candidate
from trader.bounded_loss_strategy_v1_1 import (
    build_market_consensus_candidate,
)
from trader.bounded_loss_strategy_v1_1 import (
    research_blockers as v1_1_research_blockers,
)
from trader.code_revision_manifest import (
    EDGE_SIZED_V2_HASH_INPUTS,
    MARKET_CONSENSUS_V1_1_HASH_INPUTS,
    hash_input_paths,
)
from trader.config import StrategyDefinitionConfig
from trader.models import (
    FootballMarket,
    Outcome,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.research import research_is_tradeable
from trader.strategy import build_candidate, normalized_probabilities

LEGACY_STRATEGY_KEY = "football_1x2_coverage"
STRATEGY_KEY = "football_1x2_bounded_loss"
LEGACY_CODE_REVISION = "git:1ac4c9d90f6d4c38d9590416f8d01ed336c305e6"
BOUNDED_LOSS_V1_0_CODE_REVISION = (
    "git:d6a5b09656f92c734f4cd8eb40208cc67059ee12"
)
BOUNDED_LOSS_V1_1_0_CODE_REVISION = (
    "sha256:76811ab6924f4c2e14ac657cdf385e6934722adb175f0b3745b3ebfa3e0fdebf"
)
PAYLOAD_SCHEMA_VERSION = 2
SUPPORTED_PAYLOAD_SCHEMA_VERSIONS = (1, 2)


# ── Implementation generations ───────────────────────────────────────────
#
# Decouple implementation identity from exact semantic-version strings.
# Multiple parameter-only versions (e.g. 1.1.0, 1.1.1, 1.2.0 shadow) can
# reuse the same tested engine without adding hard-coded `if version == …`
# branches.  Incompatible strategy logic requires a new generation.

class ImplementationGeneration(StrEnum):
    BOUNDED_LOSS_V1_0 = "bounded_loss_v1_0"
    MARKET_CONSENSUS_V1_1 = "bounded_loss_market_consensus_v1_1"
    LEGACY_COVERAGE = "legacy_coverage"
    # R7 (PR #118, item 2): the v1.1.1 A/B paper BASELINE owns an
    # ISOLATED paper risk book — same shape as the EDGE_SIZED_V2
    # generation-scoped book below (a v1 paper order never consumes
    # the v2 challenger budget, the real portfolio, or vice versa).
    V1_PAPER_BASELINE = "v1_1_1_paper_baseline"
    # R4 (PR #118): the strategy-v2 challenger (edge-sized, calibrated
    # blend + fractional Kelly + risk-v2 caps) has a REGISTERED
    # implementation generation. Version identity comes from this
    # SSOT — never from a ``v2:`` string prefix or a magic integer in
    # commitment payloads.
    EDGE_SIZED_V2 = "edge_sized_v2"


#: R4: canonical identity of the strategy-v2 paper challenger.
EDGE_SIZED_V2_STRATEGY_KEY = "football_1x2_edge_sized"
#: 2.6.1 (2026-09-21, #296 order-idempotency gate): the duplicate
#: commitment gate wiring touched trader/risk_v2.py — covered by the
#: v2-engine code_revision content hash (bump-guard #294 SSOT),
#: changing the hash without a version bump. 2.6.0's immutable
#: registration is preserved as the historical row; 2.6.1 is the
#: current paper challenger. Engine generation is UNCHANGED
#: (EDGE_SIZED_V2) — decision logic is untouched, this is order-level
#: idempotency gating only (same pattern as prior hotfixes; see #254
#: family).
#: 2.6.0 (2026-09-20, #287 model-ref config wiring): PR #288 made the
#: K3 delegation model_ref config-driven (kimi/k3 → kimi/kimi-for-coding
#: switch), touching calibration.py / cli.py / delegation.py /
#: cross_judge.py / k3_dispatch.py — all covered by the v2-engine
#: code_revision content hash, but bypassing the #274 bump-guard
#: (which only watches pipeline_v2.py / config.py). 2.5.0's immutable
#: registration is preserved as the historical row; 2.6.0 is the
#: current paper challenger. Engine generation is UNCHANGED
#: (EDGE_SIZED_V2) — decision logic is untouched, this is delegation
#: metadata wiring only (same pattern as the 2.5.0/2.4.0/2.3.0/2.2.0
#: hotfixes; see #254 family).
#: 2.5.0 (2026-09-18, #236 PR-C3 wiring): the capture wiring
#: touched pipeline_v2.py (begin/finalize decision-capture split +
#: post-gate exact builder) after hotfix 7b62c7e had already
#: published 2.4.0 for PR #268 experience-loop wiring, changing the
#: v2-engine code_revision content hash again. 2.4.0's immutable
#: registration is preserved as the historical row; 2.5.0 is the
#: current paper challenger. Engine generation is UNCHANGED
#: (EDGE_SIZED_V2) — decision logic is untouched, this is capture
#: wiring only (same pattern as the 2.4.0/2.3.0/2.2.0 hotfixes; see
#: #254 family).
#: 2.4.0 (2026-09-18, PR #268 experience-loop wiring): the
#: lesson-injection wiring touched pipeline_v2.py (hindsight lesson
#: emission after settle) and config.py, changing the v2-engine
#: code_revision content hash. 2.3.0's immutable registration is
#: preserved as the historical row. Engine generation is UNCHANGED
#: (EDGE_SIZED_V2) — decision logic is untouched, this is
#: experience-loop wiring only (see #254 family).
#: 2.3.0 (2026-09-17, #236 PR-C2 Gate-0 wiring): the capture wiring
#: again touched pipeline_v2.py (PR-C2 mount-point doc/status update in
#: the decision-bundle call), changing the v2-engine code_revision
#: content hash. 2.2.0's immutable registration is preserved as the
#: historical row; 2.3.0 is the current paper challenger. Engine
#: generation is UNCHANGED (EDGE_SIZED_V2) — decision logic is
#: untouched, this is capture wiring only (same pattern as the 2.2.0
#: hotfix e92ccb3 / 219f80b precedent; see #254).
#: 2.2.0 (2026-09-17, PR #249 PR-C settlement-label wiring): the
#: replay/capture wiring touched pipeline_v2.py, changing the v2-engine
#: code_revision content hash. 2.1.0's immutable registration is
#: preserved as the legacy regime-B row; 2.2.0 is the current paper
#: challenger. Engine generation is UNCHANGED (EDGE_SIZED_V2) —
#: decision logic is untouched, this is capture/reporting wiring only
#: (see #138 regime-change policy and hotfix precedent 219f80b).
#: 2.1.0 (2026-09-12, #126 Phase D / research regime B): pipeline_v2
#: gained the feature-snapshot regime-boundary wiring, changing the
#: v2-engine code_revision hash. v2.0.0's immutable registration is
#: preserved as the regime-A legacy row; 2.1.0 is the regime-B
#: challenger. Engine generation is UNCHANGED (EDGE_SIZED_V2) —
#: decision logic is untouched, this is a research-input + reporting
#: change (see #138 regime-change policy).
#: 2.6.2 (2026-10-16, #420 V1L shadow-arm wiring): the V1L
#: experiment wiring touched trader/config.py (new top-level
#: [v1l_shadow] config section) — covered by the v2-engine
#: code_revision content hash (bump-guard #294 SSOT), changing the
#: hash without a version bump. 2.6.1's immutable registration is
#: preserved as the historical row; 2.6.2 is the current (RETIRED,
#: #415) registration. Engine generation is UNCHANGED
#: (EDGE_SIZED_V2) — decision logic is untouched; the v1l arm is a
#: shadow research delegation path that never feeds live decisions
#: (same pattern as prior wiring-only bumps; see #254 family).
EDGE_SIZED_V2_VERSION = "2.6.3"
#: Deterministic id prefix for canonical v2 commitments (generation
#: SSOT; replaces the retired ``v2:`` magic prefix).
EDGE_SIZED_V2_ID_PREFIX = "edge-sized-v2:"


def _implementation_generation_for(
    strategy_key: str,
    version: str,
) -> ImplementationGeneration:
    """Historical hard-coded version → generation mapping (backward compat).

    Used only when ``definition.implementation_generation`` is ``None``.
    Only known historical versions are mapped.  Newer versions MUST
    carry an explicit ``implementation_generation`` field — they will
    NOT be silently mapped via regex.
    """
    if strategy_key == LEGACY_STRATEGY_KEY:
        return ImplementationGeneration.LEGACY_COVERAGE

    if strategy_key != STRATEGY_KEY:
        raise LookupError(f"unknown strategy key: {strategy_key}")

    # v1.0.x → bounded_loss_v1_0 engine
    if re.fullmatch(r"1\.0\.\d+", version):
        return ImplementationGeneration.BOUNDED_LOSS_V1_0

    # v1.1.0 only → market_consensus engine (narrow historical match)
    if version == "1.1.0":
        return ImplementationGeneration.MARKET_CONSENSUS_V1_1

    # v1.1.1 — the current live version that predates the explicit
    # implementation_generation field in config.toml.
    if version == "1.1.1":
        return ImplementationGeneration.MARKET_CONSENSUS_V1_1

    raise LookupError(
        f"no implementation generation for {strategy_key} v{version}; "
        f"set implementation_generation explicitly"
    )


def resolve_implementation_generation(
    definition: StrategyDefinitionConfig,
) -> ImplementationGeneration:
    """Resolve the implementation generation for a strategy definition.

    Priority:
    1. Explicit ``implementation_generation`` field on the definition.
    2. Historical hard-coded mapping for known versions (backward compat).

    Parameter-only shadow versions created by the materializer always
    carry an explicit ``implementation_generation`` copied from their
    base definition, so they never rely on regex matching.
    """
    if definition.implementation_generation is not None:
        return ImplementationGeneration(definition.implementation_generation)

    return _implementation_generation_for(definition.key, definition.version)


BOUNDED_LOSS_V1_0_DEFINITION = StrategyDefinitionConfig(
    key=STRATEGY_KEY,
    version="1.0.0",
    lifecycle=StrategyLifecycle.RETIRED,
    payload_schema_version=1,
    parameters={"max_loss_fraction": "0.20"},
    implementation_generation=ImplementationGeneration.BOUNDED_LOSS_V1_0.value,
)
BOUNDED_LOSS_V1_1_0_DEFINITION = StrategyDefinitionConfig(
    key=STRATEGY_KEY,
    version="1.1.0",
    lifecycle=StrategyLifecycle.RETIRED,
    payload_schema_version=PAYLOAD_SCHEMA_VERSION,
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
    implementation_generation=ImplementationGeneration.MARKET_CONSENSUS_V1_1.value,
)
DEFAULT_STRATEGY_DEFINITION = BOUNDED_LOSS_V1_1_0_DEFINITION.model_copy(
    update={"version": "1.1.1", "lifecycle": StrategyLifecycle.LIVE}
)
LEGACY_STRATEGY_DEFINITION = StrategyDefinitionConfig(
    key=LEGACY_STRATEGY_KEY,
    version="1.0.0",
    lifecycle=StrategyLifecycle.LIVE,
    payload_schema_version=1,
    parameters={"balanced_single_threshold": "0.60"},
    implementation_generation=ImplementationGeneration.LEGACY_COVERAGE.value,
)
# Bare Storage instances are primarily used by migrations and tests that predate
# application config loading. Keep their historical default stable; production
# startup always passes the explicit definitions from config.toml.
DEFAULT_STRATEGY_DEFINITIONS = (LEGACY_STRATEGY_DEFINITION,)

#: R4 (PR #118): the registered v2 challenger definition — formerly a
#: PAPER challenger that never competed for the live key. RETIRED
#: (2026-10-16, #415): per the #110 final adjudication
#: (issuecomment-6204400049) V2 is REJECTED @ n=24 — retired in place
#: following the v1.2.0 precedent. lifecycle is mutable SSOT metadata
#: (parameters/payload/code_revision stay immutable); the registry
#: lifecycle sync in migrations._register_definitions propagates this
#: to the strategy_definitions row on next startup. Historical 2.0.0–
#: 2.6.1 registrations are preserved untouched as immutable rows
#: (2.6.2 is the current RETIRED registration, #420 wiring bump).
EDGE_SIZED_V2_DEFINITION = StrategyDefinitionConfig(
    key=EDGE_SIZED_V2_STRATEGY_KEY,
    version=EDGE_SIZED_V2_VERSION,
    lifecycle=StrategyLifecycle.RETIRED,
    payload_schema_version=PAYLOAD_SCHEMA_VERSION,
    parameters={
        # deterministic knobs mirror config.strategy_v2 defaults; the
        # live source of truth for a run is config.strategy_v2
        "blend_lambda": "0.25",
        "kelly_discount": "0.25",
        "min_net_edge": "0.02",
        "max_loss_fraction": "0.01",
    },
    implementation_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
)


def canonical_parameters(values: Mapping[str, object]) -> str:
    normalized = {str(key): str(value) for key, value in sorted(values.items())}
    return json.dumps(normalized, separators=(",", ":"), sort_keys=True)


def build_versioned_candidate(
    definition: StrategyDefinitionConfig,
    market: FootballMarket,
    research: ResearchAssessment,
    mode: StrategyMode,
) -> StrategyCandidate:
    generation = resolve_implementation_generation(definition)

    if generation is ImplementationGeneration.LEGACY_COVERAGE:
        raw_threshold = definition.parameters.get("balanced_single_threshold")
        if raw_threshold is None:
            raise ValueError("balanced_single_threshold parameter is required")
        try:
            threshold = Decimal(raw_threshold)
        except InvalidOperation as exc:
            raise ValueError("balanced_single_threshold must be a decimal") from exc
        if not Decimal("0") <= threshold <= Decimal("1"):
            raise ValueError(
                "balanced_single_threshold must be between zero and one"
            )
        return build_candidate(market, research, mode, threshold)

    if generation is ImplementationGeneration.BOUNDED_LOSS_V1_0:
        fraction = _decimal_parameter(definition, "max_loss_fraction")
        if not Decimal("0") < fraction < Decimal("1"):
            raise ValueError("max_loss_fraction must be between zero and one")
        return build_bounded_loss_candidate(market, research, fraction)

    # ImplementationGeneration.MARKET_CONSENSUS_V1_1
    fraction = _decimal_parameter(definition, "max_loss_fraction")
    if not Decimal("0") < fraction < Decimal("1"):
        raise ValueError("max_loss_fraction must be between zero and one")
    parameters = _v1_1_parameters(definition)
    return build_market_consensus_candidate(
        market,
        research,
        max_loss_fraction=fraction,
        minimum_top_probability=parameters["minimum_top_probability"],
        minimum_top_gap=parameters["minimum_top_gap"],
        strong_top_probability=parameters["strong_top_probability"],
        strong_top_gap=parameters["strong_top_gap"],
        standard_risk_multiplier=parameters["standard_risk_multiplier"],
        strong_risk_multiplier=parameters["strong_risk_multiplier"],
    )


def decode_strategy_candidate(
    payload_json: str, schema_version: int
) -> StrategyCandidate:
    if schema_version not in SUPPORTED_PAYLOAD_SCHEMA_VERSIONS:
        raise ValueError(f"unsupported strategy payload schema: {schema_version}")
    return StrategyCandidate.model_validate_json(payload_json)


def research_blockers_for_definition(
    definition: StrategyDefinitionConfig,
    market: FootballMarket,
    research: ResearchAssessment,
) -> tuple[str, ...]:
    if not research.evidence:
        return ("research requires at least one evidence source",)

    generation = resolve_implementation_generation(definition)

    if (
        generation is ImplementationGeneration.LEGACY_COVERAGE
        or generation is ImplementationGeneration.BOUNDED_LOSS_V1_0
    ):
        tradeable, reasons = research_is_tradeable(research)
        blockers = list(reasons if not tradeable else ())
        try:
            probabilities = normalized_probabilities(market)
        except ValueError as exc:
            blockers.append(str(exc))
            return tuple(dict.fromkeys(blockers))
        if len(set(probabilities.values())) != len(Outcome):
            blockers.append("market midpoint ordering is ambiguous")
        else:
            ordering = tuple(
                sorted(
                    Outcome,
                    key=lambda outcome: probabilities[outcome],
                    reverse=True,
                )
            )
            if research.ranking != ordering:
                blockers.append("research ranking does not match market ordering")
        return tuple(dict.fromkeys(blockers))

    # ImplementationGeneration.MARKET_CONSENSUS_V1_1
    minimum_sources = _integer_parameter(definition, "minimum_evidence_sources")
    parameters = _v1_1_parameters(definition)
    return v1_1_research_blockers(
        market,
        research,
        minimum_evidence_sources=minimum_sources,
        minimum_top_probability=parameters["minimum_top_probability"],
        minimum_top_gap=parameters["minimum_top_gap"],
        strong_top_probability=parameters["strong_top_probability"],
        strong_top_gap=parameters["strong_top_gap"],
        standard_risk_multiplier=parameters["standard_risk_multiplier"],
        strong_risk_multiplier=parameters["strong_risk_multiplier"],
    )


def strategy_code_revision(
    definition_or_key: StrategyDefinitionConfig | str = STRATEGY_KEY,
    strategy_version: str | None = None,
) -> str:
    """Return the deterministic code revision for a strategy.

    Preferred call form: ``strategy_code_revision(definition)`` where
    *definition* carries an explicit ``implementation_generation`` field.

    Legacy call form: ``strategy_code_revision(key, version)`` — only
    works for historical pinned versions (1.0.0, 1.1.0).  Newer
    versions require a ``StrategyDefinitionConfig`` with an explicit
    ``implementation_generation`` field.
    """
    # ── Definition-based call (preferred) ──────────────────────────
    if isinstance(definition_or_key, StrategyDefinitionConfig):
        defn = definition_or_key
        if defn.key == LEGACY_STRATEGY_KEY:
            return LEGACY_CODE_REVISION
        # Historical pinned revisions for retired versions
        if defn.key == STRATEGY_KEY:
            if defn.version == "1.0.0":
                return BOUNDED_LOSS_V1_0_CODE_REVISION
            if defn.version == "1.1.0":
                return BOUNDED_LOSS_V1_1_0_CODE_REVISION
        # Use explicit implementation_generation when available
        if defn.implementation_generation is not None:
            gen = ImplementationGeneration(defn.implementation_generation)
            return _code_revision_for_generation(gen)
        # Fall back to narrow historical mapping
        try:
            gen = _implementation_generation_for(defn.key, defn.version)
        except LookupError:
            raise LookupError(
                f"unknown strategy version: {defn.key} v{defn.version}"
            ) from None
        return _code_revision_for_generation(gen)

    # ── Legacy string-based call ───────────────────────────────────
    strategy_key = definition_or_key
    if strategy_key == LEGACY_STRATEGY_KEY:
        return LEGACY_CODE_REVISION

    if strategy_key != STRATEGY_KEY:
        raise LookupError(f"unknown strategy key: {strategy_key}")

    version = strategy_version or DEFAULT_STRATEGY_DEFINITION.version

    # Historical pinned revisions for retired versions
    if version == "1.0.0":
        return BOUNDED_LOSS_V1_0_CODE_REVISION
    if version == "1.1.0":
        return BOUNDED_LOSS_V1_1_0_CODE_REVISION

    # 1.1.1 is a known historical version that predates explicit fields.
    # It maps to MARKET_CONSENSUS_V1_1 for backward compat with config.toml.
    if version == "1.1.1":
        return _code_revision_for_generation(
            ImplementationGeneration.MARKET_CONSENSUS_V1_1
        )

    # Newer versions require a StrategyDefinitionConfig with explicit
    # implementation_generation — fail closed instead of regex matching.
    raise LookupError(
        f"strategy_code_revision requires a StrategyDefinitionConfig for "
        f"version {version}; use strategy_code_revision(definition)"
    )


def _code_revision_for_generation(
    gen: ImplementationGeneration,
) -> str:
    """Map an implementation generation to a content-based revision."""
    if gen is ImplementationGeneration.LEGACY_COVERAGE:
        return LEGACY_CODE_REVISION
    if gen is ImplementationGeneration.BOUNDED_LOSS_V1_0:
        return BOUNDED_LOSS_V1_0_CODE_REVISION
    if gen is ImplementationGeneration.EDGE_SIZED_V2:
        # content hash of the v2 engine: research/join → edge → sizing
        # → risk → pipeline wiring. SSOT manifest (#294): the file list
        # lives in trader/code_revision_manifest.py and is shared with
        # scripts/check_edge_sized_bump.py.
        return _content_revision(
            hash_input_paths(EDGE_SIZED_V2_HASH_INPUTS)
        )
    # MARKET_CONSENSUS_V1_1 — content hash of the engine files
    return _content_revision(
        hash_input_paths(MARKET_CONSENSUS_V1_1_HASH_INPUTS)
    )


def _content_revision(paths: tuple[Path, ...]) -> str:
    project_root = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for path in paths:
        digest.update(str(path.relative_to(project_root)).encode("utf-8"))
        digest.update(path.read_bytes())
    return f"sha256:{digest.hexdigest()}"


def _v1_1_parameters(
    definition: StrategyDefinitionConfig,
) -> dict[str, Decimal]:
    return {
        name: _decimal_parameter(definition, name)
        for name in (
            "minimum_top_probability",
            "minimum_top_gap",
            "strong_top_probability",
            "strong_top_gap",
            "standard_risk_multiplier",
            "strong_risk_multiplier",
        )
    }


def _decimal_parameter(
    definition: StrategyDefinitionConfig,
    name: str,
) -> Decimal:
    raw_value = definition.parameters.get(name)
    if raw_value is None:
        raise ValueError(f"{name} parameter is required")
    try:
        return Decimal(raw_value)
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a decimal") from exc


def _integer_parameter(
    definition: StrategyDefinitionConfig,
    name: str,
) -> int:
    raw_value = definition.parameters.get(name)
    if raw_value is None:
        raise ValueError(f"{name} parameter is required")
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value
