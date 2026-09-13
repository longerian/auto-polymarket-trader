#!/usr/bin/env python3
"""Deterministic candidate strategy conformance Eval producer (R12 fix).

Executes the actual candidate decision path via production functions
(build_versioned_candidate / research_blockers_for_definition) using
candidate parameters from the DB strategy definition. Grades generated
outputs against expected conformance behavior.

Key design:
- Each case declares expected_decision (PASS or BLOCKED)
- conformance_passed = actual behavior matches expected
- Hard-veto cases populate real veto_reasons
- Uses StrategyDefinitionConfig + build_versioned_candidate() (no manual dispatch)
- No DEFAULT_PARAMS fallback — fail closed on missing required params

Usage:
    python scripts/run_candidate_eval.py \
        --db data/trader.db \
        --strategy-key football_1x2_bounded_loss \
        --candidate-version 1.2.0 \
        --output data/eval-reports/candidate-1.2.0.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, UTC
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.config import StrategyDefinitionConfig, load_config, AppConfig  # noqa: E402
from trader.models import (  # noqa: E402
    Confidence,
    Evidence,
    FootballMarket,
    MarketConsistency,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyMode,
    StrategyLifecycle,
)
from trader.strategy_versions import (  # noqa: E402
    build_versioned_candidate,
    research_blockers_for_definition,
)

# ── Required parameters for market_consensus_v1_1 ───────────────────────

REQUIRED_PARAMS_V1_1 = frozenset({
    "minimum_top_probability",
    "minimum_top_gap",
    "strong_top_probability",
    "strong_top_gap",
    "standard_risk_multiplier",
    "strong_risk_multiplier",
    "max_loss_fraction",
    "minimum_evidence_sources",
})


# ── Strategy conformance case definitions ───────────────────────────────


@dataclass(frozen=True)
class ConformanceCase:
    """A single strategy conformance test case."""

    case_id: str
    category: str
    description: str
    # Market quotes
    home_bid: Decimal
    home_ask: Decimal
    draw_bid: Decimal
    draw_ask: Decimal
    away_bid: Decimal
    away_ask: Decimal
    # Research
    ranking: tuple[Outcome, Outcome, Outcome]
    veto_reasons: tuple[str, ...] = ()
    # Expected behavior
    expected_decision: Literal["pass", "blocked"] = "pass"


CASE_SET: tuple[ConformanceCase, ...] = (
    # 1. Market just above minimum thresholds — should PASS for any valid definition
    ConformanceCase(
        case_id="clear-consensus",
        category="consensus",
        description="Strong consensus market — leader well above any reasonable threshold.",
        home_bid=Decimal("0.60"), home_ask=Decimal("0.65"),
        draw_bid=Decimal("0.20"), draw_ask=Decimal("0.25"),
        away_bid=Decimal("0.08"), away_ask=Decimal("0.10"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        expected_decision="pass",
    ),
    # 2. Hard veto — must always BLOCK regardless of parameters
    ConformanceCase(
        case_id="hard-veto-blocks",
        category="veto",
        description="Research with hard veto must always block.",
        home_bid=Decimal("0.50"), home_ask=Decimal("0.55"),
        draw_bid=Decimal("0.25"), draw_ask=Decimal("0.30"),
        away_bid=Decimal("0.12"), away_ask=Decimal("0.15"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        veto_reasons=("Key player injured",),
        expected_decision="blocked",
    ),
    # 3. Leader conflict — must always BLOCK
    ConformanceCase(
        case_id="leader-conflict-blocks",
        category="conflict",
        description="Research leader conflicts with market leader.",
        home_bid=Decimal("0.50"), home_ask=Decimal("0.55"),
        draw_bid=Decimal("0.25"), draw_ask=Decimal("0.30"),
        away_bid=Decimal("0.12"), away_ask=Decimal("0.15"),
        ranking=(Outcome.AWAY, Outcome.HOME, Outcome.DRAW),
        expected_decision="blocked",
    ),
    # 4. Weak market — well below any reasonable thresholds
    ConformanceCase(
        case_id="weak-market-blocks",
        category="threshold",
        description="Weak market — below any reasonable thresholds.",
        home_bid=Decimal("0.30"), home_ask=Decimal("0.32"),
        draw_bid=Decimal("0.28"), draw_ask=Decimal("0.30"),
        away_bid=Decimal("0.18"), away_ask=Decimal("0.20"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        expected_decision="blocked",
    ),
    # 5. Strong tier — dominant leader, large gap
    ConformanceCase(
        case_id="strong-tier",
        category="tier",
        description="Strong market — dominant leader, large gap.",
        home_bid=Decimal("0.65"), home_ask=Decimal("0.70"),
        draw_bid=Decimal("0.15"), draw_ask=Decimal("0.18"),
        away_bid=Decimal("0.05"), away_ask=Decimal("0.07"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        expected_decision="pass",
    ),
    # 6. Boundary case — leader probability just below typical min_top_probability
    # This case is PARAMETER-SENSITIVE: passes or blocks depending on definition params.
    # The oracle derives expected_decision from the actual definition being tested.
    ConformanceCase(
        case_id="boundary-top-prob",
        category="threshold",
        description="Boundary market — parameter-sensitive pass/block.",
        home_bid=Decimal("0.21"), home_ask=Decimal("0.23"),
        draw_bid=Decimal("0.16"), draw_ask=Decimal("0.18"),
        away_bid=Decimal("0.14"), away_ask=Decimal("0.16"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        expected_decision="blocked",  # DEFAULT; overridden by oracle for specific defs
    ),
    # 7. Evidence-threshold boundary — tests minimum_evidence_sources parameter.
    # _build_research() generates exactly the definition's minimum_evidence_sources,
    # so this case should PASS for any valid definition (evidence is sufficient).
    # With N-1 evidence sources it would BLOCK — tested separately in regression.
    ConformanceCase(
        case_id="evidence-threshold-pass",
        category="evidence",
        description="Sufficient evidence sources — passes for any valid definition.",
        home_bid=Decimal("0.55"), home_ask=Decimal("0.60"),
        draw_bid=Decimal("0.18"), draw_ask=Decimal("0.22"),
        away_bid=Decimal("0.08"), away_ask=Decimal("0.10"),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        expected_decision="pass",
    ),
)


def _derive_expected_decision(
    case: ConformanceCase,
    definition: StrategyDefinitionConfig,
) -> str:
    """Definition-aware oracle: derive expected_decision from actual parameters.

    For parameter-sensitive cases, the oracle computes whether the market
    should pass or block based on the definition's actual thresholds.
    Non-parameter cases (veto, conflict) keep their fixed expected_decision.
    """
    if case.category in ("veto", "conflict"):
        return "blocked"

    if case.case_id in ("boundary-top-prob", "ab-boundary"):
        # Market normalized leader prob ≈ 0.4074, gap ≈ 0.0926
        # Oracle: pass if definition thresholds allow it
        params = definition.parameters
        min_top = Decimal(params.get("minimum_top_probability", "0.50"))
        min_gap = Decimal(params.get("minimum_top_gap", "0.20"))
        leader_prob = Decimal("0.4074")
        gap = Decimal("0.0926")
        if leader_prob >= min_top and gap >= min_gap:
            return "pass"
        return "blocked"

    # Default: use the case's declared expected_decision
    return case.expected_decision


def _build_market(case: ConformanceCase) -> FootballMarket:
    return FootballMarket(
        market_id=f"market-{case.case_id}",
        event_id=f"event-{case.case_id}",
        question=f"Test: {case.case_id}",
        competition="test",
        home_team="Home",
        away_team="Away",
        kickoff_at=datetime(2026, 8, 1, tzinfo=UTC),
        rules="90-minute result only",
        rules_verified=True,
        quotes=(
            OutcomeQuote(
                outcome=Outcome.HOME,
                token_id=f"home-{case.case_id}",
                no_token_id=f"no-home-{case.case_id}",
                best_bid=case.home_bid,
                best_ask=case.home_ask,
                no_ask=Decimal("1") - case.home_ask,
            ),
            OutcomeQuote(
                outcome=Outcome.DRAW,
                token_id=f"draw-{case.case_id}",
                no_token_id=f"no-draw-{case.case_id}",
                best_bid=case.draw_bid,
                best_ask=case.draw_ask,
                no_ask=Decimal("1") - case.draw_ask,
            ),
            OutcomeQuote(
                outcome=Outcome.AWAY,
                token_id=f"away-{case.case_id}",
                no_token_id=f"no-away-{case.case_id}",
                best_bid=case.away_bid,
                best_ask=case.away_ask,
                no_ask=Decimal("1") - case.away_ask,
            ),
        ),
    )


def _generate_evidence(n: int) -> tuple[Evidence, ...]:
    """Generate exactly *n* distinct evidence sources deterministically.

    No finite pool — produces as many unique URL + publisher pairs as the
    tested definition requires.
    """
    templates = (
        ("Home is strong.", "home-official"),
        ("Away is weak.", "away-official"),
        ("Home has good recent form.", "form-analyst"),
        ("Away has defensive issues.", "stats-provider"),
        ("Head-to-head favors home.", "h2h-database"),
        ("Injury report confirms home advantage.", "injury-report"),
        ("Weather conditions favor home side.", "weather-data"),
        ("Tactical analysis supports home win.", "tactical-analyst"),
        ("Historical data confirms home dominance.", "historical-data"),
        ("Expert consensus favors home.", "expert-consensus"),
    )
    domains = (
        "example.com", "example.org", "example.net", "example.edu",
        "example.io", "example.dev", "example.co", "example.ai",
        "example.biz", "example.info",
    )
    evidence = []
    for i in range(n):
        claim, publisher = templates[i % len(templates)]
        domain = domains[i % len(domains)]
        # Ensure uniqueness even when n > len(templates)
        if i >= len(templates):
            publisher = f"{publisher}-{i}"
            domain = f"{domain}-{i}"
        evidence.append(
            Evidence(
                claim=f"{claim} (source {i + 1})",
                source_url=f"https://{domain}/source-{i + 1}",
                source_name=publisher,
            )
        )
    return tuple(evidence)


def _build_research(
    case: ConformanceCase,
    definition: StrategyDefinitionConfig,
) -> ResearchAssessment:
    """Build research with enough evidence sources for the tested definition."""
    min_sources = int(definition.parameters.get("minimum_evidence_sources", "2"))
    evidence = _generate_evidence(min_sources)
    return ResearchAssessment(
        market_id=f"market-{case.case_id}",
        researched_at=datetime(2026, 7, 31, tzinfo=UTC),
        ranking=case.ranking,
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        evidence=evidence,
        veto_reasons=case.veto_reasons,
        limitations=() if not case.veto_reasons else case.veto_reasons,
        contrary_case="Away may threaten." if not case.veto_reasons else "Veto active.",
        summary="Test summary.",
    )


@dataclass(frozen=True)
class CaseResult:
    """Result of running one conformance case."""

    case_id: str
    category: str
    expected_decision: str
    actual_outcome: str  # "pass", "blocked", "error"
    conformance_passed: bool  # actual matches expected
    tier: str | None
    risk_budget_multiplier: str | None
    leader: str | None
    rationale_hash: str | None
    error: str | None


def _run_conformance_case(
    case: ConformanceCase,
    definition: StrategyDefinitionConfig,
) -> CaseResult:
    """Run one case through the actual candidate decision path.

    Uses definition-aware oracle to derive expected_decision.
    """
    market = _build_market(case)
    research = _build_research(case, definition)

    # Definition-aware oracle: derive expected_decision from actual params
    expected_decision = _derive_expected_decision(case, definition)

    # Check research blockers first
    blockers = research_blockers_for_definition(definition, market, research)
    if blockers:
        actual = "blocked"
        return CaseResult(
            case_id=case.case_id,
            category=case.category,
            expected_decision=expected_decision,
            actual_outcome=actual,
            conformance_passed=(actual == expected_decision),
            tier=None,
            risk_budget_multiplier=None,
            leader=None,
            rationale_hash=None,
            error="; ".join(blockers),
        )

    # Try building candidate via production path
    try:
        candidate = build_versioned_candidate(
            definition, market, research, StrategyMode.BALANCED,
        )
        actual = "pass"
        rationale_hash = hashlib.sha256(
            candidate.rationale.encode("utf-8")
        ).hexdigest()[:16]
        return CaseResult(
            case_id=case.case_id,
            category=case.category,
            expected_decision=expected_decision,
            actual_outcome=actual,
            conformance_passed=(actual == expected_decision),
            tier=candidate.risk_budget_multiplier and "standard",
            risk_budget_multiplier=str(candidate.risk_budget_multiplier),
            leader=None,
            rationale_hash=rationale_hash,
            error=None,
        )
    except ValueError as exc:
        actual = "blocked"
        return CaseResult(
            case_id=case.case_id,
            category=case.category,
            expected_decision=expected_decision,
            actual_outcome=actual,
            conformance_passed=(actual == expected_decision),
            tier=None,
            risk_budget_multiplier=None,
            leader=None,
            rationale_hash=None,
            error=str(exc),
        )
    except Exception as exc:
        actual = "error"
        return CaseResult(
            case_id=case.case_id,
            category=case.category,
            expected_decision=expected_decision,
            actual_outcome=actual,
            conformance_passed=False,
            tier=None,
            risk_budget_multiplier=None,
            leader=None,
            rationale_hash=None,
            error=f"{type(exc).__name__}: {exc}",
        )


# ── DB helpers ──────────────────────────────────────────────────────────


def _load_definition_from_db(
    db_path: Path, strategy_key: str, version: str
) -> StrategyDefinitionConfig | None:
    """Load a strategy definition from DB and build StrategyDefinitionConfig."""
    if not db_path.exists():
        return None
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM strategy_definitions WHERE strategy_key=? AND version=?",
            (strategy_key, version),
        ).fetchone()
        if row is None:
            return None
        params_json = row["parameters_json"] or "{}"
        try:
            parameters = json.loads(params_json)
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(parameters, dict):
            return None
        # Fail closed on missing required params
        required = REQUIRED_PARAMS_V1_1
        missing = required - set(parameters.keys())
        if missing:
            return None  # fail closed — don't use defaults
        return StrategyDefinitionConfig(
            key=row["strategy_key"],
            version=row["version"],
            lifecycle=StrategyLifecycle(row["lifecycle"]),
            payload_schema_version=row["payload_schema_version"],
            parameters={str(k): str(v) for k, v in parameters.items()},
            implementation_generation="bounded_loss_market_consensus_v1_1",
        )
    finally:
        conn.close()


def _db_row_exists(db_path: Path, strategy_key: str, version: str) -> bool:
    """True when a strategy_definitions row exists for the candidate.

    Distinguishes "candidate not registered in DB" (config fallback is a
    legitimate resolution) from "candidate row exists but its parameters
    are unusable" (must fail closed — config must never silently mask a
    corrupt or incomplete DB row).
    """
    if not db_path.exists():
        return False
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM strategy_definitions WHERE strategy_key=? AND version=?",
            (strategy_key, version),
        ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _load_definition_from_config(
    config_path: str, strategy_key: str, version: str
) -> StrategyDefinitionConfig | None:
    """Load from config.toml as fallback."""
    try:
        config = load_config(config_path)
        for d in config.strategies:
            if d.key == strategy_key and d.version == version:
                return d
    except Exception:
        pass
    return None


RUNNER_REVISION = "conformance_v2"


def produce_candidate_eval_run(
    db_path: Path,
    strategy_key: str,
    candidate_version: str,
    *,
    config_path: str = "config.toml",
    cases: Sequence[ConformanceCase] | None = None,
) -> dict[str, Any] | None:
    """Run candidate strategy conformance suite.

    Candidate parameters from DB directly drive build_versioned_candidate().
    """
    # Try DB first, then config. A present-but-invalid DB row (corrupt
    # JSON, non-dict parameters, missing required params) must FAIL CLOSED:
    # falling through to config.toml would silently substitute registered
    # shadow parameters for the candidate's own broken ones.
    definition = _load_definition_from_db(db_path, strategy_key, candidate_version)
    if definition is None:
        if _db_row_exists(db_path, strategy_key, candidate_version):
            return None  # fail closed — DB row present but unusable
        definition = _load_definition_from_config(config_path, strategy_key, candidate_version)
    if definition is None:
        return None  # fail closed

    # Get strategy_def metadata for lineage
    code_revision = ""
    strategy_definition_id = 0
    params_json = "{}"
    if db_path.exists():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM strategy_definitions WHERE strategy_key=? AND version=?",
            (strategy_key, candidate_version),
        ).fetchone()
        if row:
            code_revision = row["code_revision"] or ""
            strategy_definition_id = row["id"]
            params_json = row["parameters_json"] or "{}"
        conn.close()

    # Run conformance cases
    case_set = tuple(cases or CASE_SET)
    results: list[CaseResult] = []
    for case in case_set:
        result = _run_conformance_case(case, definition)
        results.append(result)

    # Conformance metrics — based on conformance_passed, NOT raw pass/blocked
    conformance_count = sum(1 for r in results if r.conformance_passed)
    total = len(results)
    pass_rate = conformance_count / total if total > 0 else 0.0
    passed = all(r.conformance_passed for r in results)

    # Provenance hashes
    case_content_str = json.dumps(
        [
            {
                "case_id": c.case_id,
                "category": c.category,
                "description": c.description,
                "home_bid": str(c.home_bid), "home_ask": str(c.home_ask),
                "draw_bid": str(c.draw_bid), "draw_ask": str(c.draw_ask),
                "away_bid": str(c.away_bid), "away_ask": str(c.away_ask),
                "ranking": [o.value for o in c.ranking],
                "veto_reasons": list(c.veto_reasons),
                "expected_decision": c.expected_decision,
            }
            for c in case_set
        ],
        sort_keys=True,
    )
    case_set_hash = hashlib.sha256(case_content_str.encode("utf-8")).hexdigest()[:16]

    output_str = json.dumps(
        [
            {
                "case_id": r.case_id,
                "expected_decision": r.expected_decision,
                "actual_outcome": r.actual_outcome,
                "conformance_passed": r.conformance_passed,
                "risk_budget_multiplier": r.risk_budget_multiplier,
                "rationale_hash": r.rationale_hash,
            }
            for r in results
        ],
        sort_keys=True,
    )
    output_hash = hashlib.sha256(output_str.encode("utf-8")).hexdigest()[:16]

    params_hash = hashlib.sha256(params_json.encode("utf-8")).hexdigest()[:16]
    suite_hash = hashlib.sha256(
        (params_json + code_revision + "paired_eval_v1").encode("utf-8")
    ).hexdigest()[:16]

    eval_run_id = hashlib.sha256(
        "|".join([
            strategy_key, candidate_version, code_revision,
            params_hash, case_set_hash, RUNNER_REVISION, output_hash,
        ]).encode("utf-8")
    ).hexdigest()[:16]

    artifact_hash = hashlib.sha256(
        (eval_run_id + output_hash + case_set_hash).encode("utf-8")
    ).hexdigest()[:16]

    case_results = [
        {
            "case_id": r.case_id,
            "category": r.category,
            "expected_decision": r.expected_decision,
            "actual_outcome": r.actual_outcome,
            "conformance_passed": r.conformance_passed,
            "tier": r.tier,
            "risk_budget_multiplier": r.risk_budget_multiplier,
            "leader": r.leader,
            "rationale_hash": r.rationale_hash,
            "error": r.error,
        }
        for r in results
    ]

    return {
        "strategy_key": strategy_key,
        "version": candidate_version,
        "strategy_definition_id": strategy_definition_id,
        "code_revision": code_revision,
        "parameters_hash": params_hash,
        "suite_hash": suite_hash,
        "eval_run_id": eval_run_id,
        "case_set_hash": case_set_hash,
        "runner_revision": RUNNER_REVISION,
        "output_hash": output_hash,
        "artifact_hash": artifact_hash,
        "candidate_parameters": dict(definition.parameters),
        "passed": passed,
        "pass_rate": pass_rate,
        "case_results": case_results,
        "veto_metrics": {},
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run candidate strategy conformance suite and produce verified artifact."
    )
    parser.add_argument("--db", default="data/trader.db", type=Path)
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--strategy-key", required=True)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    artifact = produce_candidate_eval_run(
        args.db, args.strategy_key, args.candidate_version,
        config_path=args.config,
    )
    if artifact is None:
        print("ERROR: strategy definition not found or missing required params", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Candidate eval written to {args.output}")
    print(f"  passed={artifact['passed']} pass_rate={artifact['pass_rate']:.2%}")
    print(f"  eval_run_id={artifact['eval_run_id']}")
    print(f"  artifact_hash={artifact['artifact_hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
