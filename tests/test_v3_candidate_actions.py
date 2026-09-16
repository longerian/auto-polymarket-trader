"""V3-01C: candidate required-action projection (trader/domain/).

Coverage for the pure, candidate-local projection: every CandidateState maps
through the explicit exhaustive table onto the exact V2 `required_action`
vocabulary, only TRADE_ELIGIBLE projects approve_trade, NO_TRADE stays `none`
even when an unrelated sibling is TRADE_ELIGIBLE (the API accepts no sibling
or workflow argument), REMOTE_UNKNOWN investigates, non-Candidate input fails
closed, and no V2 production module imports the new module. The mapping table
is immutable by construction: item assignment/deletion fails and the
projection is unchanged.

The projection is not wired into operations, CLI, automation, persistence,
dashboard, prompts, or execution in this phase.
"""

import ast
import types
from datetime import UTC, datetime
from inspect import Parameter, signature
from pathlib import Path

import pytest

from trader.domain import (
    Candidate,
    CandidateIdentity,
    CandidateRequiredAction,
    CandidateState,
    TerminalReason,
    project_candidate_required_action,
)
from trader.domain.candidate_actions import CANDIDATE_REQUIRED_ACTIONS

NOW = datetime(2026, 9, 5, 1, 0, tzinfo=UTC)
SHA_A = "a" * 64

EXPECTED_ACTIONS: tuple[tuple[CandidateState, CandidateRequiredAction], ...] = (
    (CandidateState.DISCOVERED, CandidateRequiredAction.RESEARCH_T24),
    (CandidateState.T24_RESEARCH_PENDING, CandidateRequiredAction.RESEARCH_T24),
    (CandidateState.T24_RESEARCH_VALID, CandidateRequiredAction.RESEARCH_T24),
    (CandidateState.T24_FINALIZED, CandidateRequiredAction.WAIT_T2),
    (CandidateState.T2_SCHEDULED, CandidateRequiredAction.WAIT_T2),
    (CandidateState.T2_RESEARCH_PENDING, CandidateRequiredAction.RESEARCH_T2),
    (CandidateState.T2_FINALIZED, CandidateRequiredAction.RESEARCH_T2),
    (CandidateState.NO_TRADE, CandidateRequiredAction.NONE),
    (CandidateState.TRADE_ELIGIBLE, CandidateRequiredAction.APPROVE_TRADE),
    (CandidateState.EXECUTION_PENDING, CandidateRequiredAction.NONE),
    (CandidateState.EXECUTED, CandidateRequiredAction.NONE),
    (CandidateState.REJECTED, CandidateRequiredAction.NONE),
    (CandidateState.REMOTE_UNKNOWN, CandidateRequiredAction.INVESTIGATE),
    (CandidateState.SETTLED, CandidateRequiredAction.NONE),
    (CandidateState.REVIEWED, CandidateRequiredAction.NONE),
)


def _identity(candidate_key: str = "m001") -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id=f"cand-{candidate_key}",
        workflow_id="workflow-1",
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
    )


def _snapshot(state: CandidateState, *, candidate_key: str = "m001") -> Candidate:
    terminal_reason = None
    if state in {
        CandidateState.NO_TRADE,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
    }:
        terminal_reason = TerminalReason("representative_terminal")
    strategy_id = None
    if state in {
        CandidateState.TRADE_ELIGIBLE,
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    }:
        strategy_id = "strategy-1"
    approval_fingerprint = None
    if state in {
        CandidateState.EXECUTION_PENDING,
        CandidateState.EXECUTED,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
        CandidateState.SETTLED,
    }:
        approval_fingerprint = SHA_A
    return Candidate(
        identity=_identity(candidate_key),
        state=state,
        version=4,
        created_at=NOW,
        updated_at=NOW,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )


def test_mapping_is_keyed_by_every_state_exactly_once():
    assert set(CANDIDATE_REQUIRED_ACTIONS) == set(CandidateState)
    assert len(CANDIDATE_REQUIRED_ACTIONS) == len(CandidateState)


def test_mapping_matches_the_approved_contract_table():
    assert CANDIDATE_REQUIRED_ACTIONS == dict(EXPECTED_ACTIONS)


def test_mapping_rejects_item_mutation_and_projection_is_unchanged():
    table_before = dict(CANDIDATE_REQUIRED_ACTIONS)
    forged = CandidateRequiredAction.APPROVE_TRADE

    with pytest.raises(TypeError):
        CANDIDATE_REQUIRED_ACTIONS[CandidateState.NO_TRADE] = forged
    with pytest.raises(TypeError):
        del CANDIDATE_REQUIRED_ACTIONS[CandidateState.NO_TRADE]

    assert dict(CANDIDATE_REQUIRED_ACTIONS) == table_before
    assert (
        project_candidate_required_action(_snapshot(CandidateState.NO_TRADE))
        is CandidateRequiredAction.NONE
    )
    assert (
        project_candidate_required_action(_snapshot(CandidateState.TRADE_ELIGIBLE))
        is CandidateRequiredAction.APPROVE_TRADE
    )


@pytest.mark.parametrize(("state", "expected"), EXPECTED_ACTIONS)
def test_every_state_projects_to_its_contract_action(state, expected):
    assert project_candidate_required_action(_snapshot(state)) is expected


def test_enum_vocabulary_is_exactly_the_v2_required_action_set():
    assert {action.value for action in CandidateRequiredAction} == {
        "research_t24",
        "wait_t2",
        "research_t2",
        "approve_trade",
        "investigate",
        "none",
    }
    assert len(CandidateRequiredAction) == 6
    assert CandidateRequiredAction.RESEARCH_T24 == "research_t24"
    assert CandidateRequiredAction.WAIT_T2 == "wait_t2"
    assert CandidateRequiredAction.RESEARCH_T2 == "research_t2"
    assert CandidateRequiredAction.APPROVE_TRADE == "approve_trade"
    assert CandidateRequiredAction.INVESTIGATE == "investigate"
    assert CandidateRequiredAction.NONE == "none"


def test_only_trade_eligible_projects_approve_trade():
    for state in CandidateState:
        action = project_candidate_required_action(_snapshot(state))
        assert (action is CandidateRequiredAction.APPROVE_TRADE) is (
            state is CandidateState.TRADE_ELIGIBLE
        )


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        "trade_eligible",
        1,
        {"state": CandidateState.TRADE_ELIGIBLE},
        types.SimpleNamespace(  # full duck-typed Candidate shape
            identity=_identity(),
            state=CandidateState.TRADE_ELIGIBLE,
            version=4,
            created_at=NOW,
            updated_at=NOW,
            terminal_reason=None,
            strategy_id="strategy-1",
            approval_fingerprint=None,
        ),
        types.SimpleNamespace(  # V2 workflow-shaped row
            workflow_id="workflow-1",
            stage="t2_finalized",
            required_action="approve_trade",
        ),
    ],
)
def test_non_candidate_input_fails_closed(invalid):
    with pytest.raises(TypeError, match="requires a trader.domain Candidate"):
        project_candidate_required_action(invalid)


def test_no_trade_stays_none_even_when_a_sibling_is_trade_eligible():
    no_trade = _snapshot(CandidateState.NO_TRADE, candidate_key="m001")
    trade_eligible_sibling = _snapshot(
        CandidateState.TRADE_ELIGIBLE, candidate_key="m002"
    )
    assert no_trade.identity.workflow_id == trade_eligible_sibling.identity.workflow_id

    assert (
        project_candidate_required_action(no_trade) is CandidateRequiredAction.NONE
    )
    assert (
        project_candidate_required_action(trade_eligible_sibling)
        is CandidateRequiredAction.APPROVE_TRADE
    )


def test_projection_api_offers_no_sibling_or_workflow_override():
    parameters = signature(project_candidate_required_action).parameters
    assert list(parameters) == ["candidate"]
    assert parameters["candidate"].kind in {
        Parameter.POSITIONAL_ONLY,
        Parameter.POSITIONAL_OR_KEYWORD,
    }


def test_remote_unknown_projects_investigate():
    candidate = _snapshot(CandidateState.REMOTE_UNKNOWN)

    assert (
        project_candidate_required_action(candidate)
        is CandidateRequiredAction.INVESTIGATE
    )


V3_PACKAGES = {"application", "compat", "domain", "persistence"}
PROJECTION_MODULE = "trader.domain.candidate_actions"
PROJECTION_NAMES = {
    "CandidateRequiredAction",
    "project_candidate_required_action",
}
V2_COMPOSITION_ROOTS = {
    "cli.py",
    "operations.py",
    "automation.py",
    "storage.py",
    "execution.py",
    "approvals.py",
}


def test_no_v2_production_module_imports_the_projection():
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    scanned: set[str] = set()
    violations: list[str] = []

    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root).parts
        if relative[0] in V3_PACKAGES:
            continue
        scanned.add("/".join(relative))
        package = ".".join(("trader",) + relative[:-1])
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == PROJECTION_MODULE or alias.name.startswith(
                        PROJECTION_MODULE + "."
                    ):
                        violations.append(f"{path}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                target = _absolute_from_target(package, node)
                if target is None:
                    continue
                if target == PROJECTION_MODULE or target.startswith(
                    PROJECTION_MODULE + "."
                ):
                    violations.append(f"{path}: from {target} import ...")
                elif target == "trader.domain":
                    leaked = PROJECTION_NAMES & {alias.name for alias in node.names}
                    if leaked:
                        violations.append(
                            f"{path}: from trader.domain import {sorted(leaked)}"
                        )

    assert V2_COMPOSITION_ROOTS <= scanned
    assert violations == []


def _absolute_from_target(package: str, node: ast.ImportFrom) -> str | None:
    """Resolve an ast.ImportFrom to its absolute dotted module path."""

    module = node.module or ""
    if not node.level:
        return module or None
    parts = package.split(".") if package else []
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, module]) if module else ".".join(parts)
