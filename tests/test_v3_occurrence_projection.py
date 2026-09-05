"""V3-01D: workflow occurrence projection (trader/domain/).

Coverage for the pure, read-only occurrence roll-up: workflow-id and
iterable validation (actual Candidate instances of exactly that workflow,
no duplicate candidate_id/candidate_key), single materialization of the
candidate iterable, deterministic (candidate_key, candidate_id) ordering
across input permutations, frozen/slots result records, direct-construction
fail-closed validation (every state/action count bucket must exactly match
the candidate views — same-total redistribution forgeries are rejected —
and count fields must be real non-negative integers, rejecting bool and
other non-integers), view-level revalidation against the reconstructed
Candidate aggregate (a NO_TRADE view stamped approve_trade is rejected at
the view itself before action count buckets could be rearranged to look
consistent, and copied evidence the aggregate forbids — updated_at
preceding created_at, illegal state/evidence combinations — is rejected
too), exhaustive state/action counts including zeros in
declaration order, the empty occurrence, exact per-candidate evidence
copying, required-action delegation to project_candidate_required_action
(every candidate passes through the imported projector, whose answer is
authoritative — no local mapping copy exists),
the deliberate absence of any singular workflow-level
required_action/pending_action/stage/selector, the #130/#132
mixed-sibling shape (NO_TRADE stays `none` while a TRADE_ELIGIBLE sibling
stays `approve_trade`), and no V2 production module importing the
projection.

The projection is not wired into operations, CLI, automation,
persistence, dashboard, prompts, or execution in this phase.
"""

import ast
import dataclasses
import itertools
import types
from datetime import UTC, datetime
from inspect import Parameter, signature
from pathlib import Path
from types import FunctionType

import pytest

import trader.domain.occurrence_projection as occurrence_projection
from trader.domain import (
    Candidate,
    CandidateActionCount,
    CandidateIdentity,
    CandidateRequiredAction,
    CandidateState,
    CandidateStateCount,
    OccurrenceCandidateView,
    TerminalReason,
    WorkflowOccurrenceProjection,
    project_candidate_required_action,
    project_workflow_occurrence,
)

NOW = datetime(2026, 9, 5, 1, 0, tzinfo=UTC)
LATER = datetime(2026, 9, 5, 2, 30, tzinfo=UTC)
SHA_A = "a" * 64


def _identity(
    candidate_key: str,
    *,
    workflow_id: str = "workflow-1",
    candidate_id: str | None = None,
    event_id: str | None = "event-1",
) -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id=candidate_id or f"cand-{candidate_key}",
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id=event_id,
    )


def _candidate(
    state: CandidateState,
    *,
    candidate_key: str = "m001",
    workflow_id: str = "workflow-1",
    candidate_id: str | None = None,
    event_id: str | None = "event-1",
    version: int = 4,
) -> Candidate:
    terminal_reason = None
    if state in {
        CandidateState.NO_TRADE,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
    }:
        terminal_reason = TerminalReason(
            "representative_terminal", "no-trade window closed"
        )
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
        identity=_identity(
            candidate_key,
            workflow_id=workflow_id,
            candidate_id=candidate_id,
            event_id=event_id,
        ),
        state=state,
        version=version,
        created_at=NOW,
        updated_at=LATER,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )


def _state_counts(projection: WorkflowOccurrenceProjection):
    return {count.state: count.count for count in projection.state_counts}


def _action_counts(projection: WorkflowOccurrenceProjection):
    return {count.action: count.count for count in projection.action_counts}


def test_empty_occurrence_is_valid_and_exhaustively_zero():
    for empty in ((), iter(())):
        projection = project_workflow_occurrence("workflow-1", empty)

        assert isinstance(projection, WorkflowOccurrenceProjection)
        assert projection.workflow_id == "workflow-1"
        assert projection.candidates == ()
        assert projection.candidate_count == 0
        assert tuple(count.state for count in projection.state_counts) == tuple(
            CandidateState
        )
        assert all(count.count == 0 for count in projection.state_counts)
        assert tuple(
            count.action for count in projection.action_counts
        ) == tuple(CandidateRequiredAction)
        assert all(count.count == 0 for count in projection.action_counts)


@pytest.mark.parametrize("workflow_id", ["", "   ", "\n\t", None, 7])
def test_invalid_workflow_id_fails_closed(workflow_id):
    with pytest.raises(ValueError, match="workflow_id must be non-empty text"):
        project_workflow_occurrence(workflow_id, ())


@pytest.mark.parametrize(
    "candidates", [None, 42, object(), "workflow-1", b"m001"]
)
def test_non_iterable_or_text_candidates_fail_closed(candidates):
    with pytest.raises(TypeError, match="iterable of trader.domain Candidate"):
        project_workflow_occurrence("workflow-1", candidates)


@pytest.mark.parametrize(
    "item",
    [
        None,
        "candidate",
        5,
        {"state": CandidateState.TRADE_ELIGIBLE},
        types.SimpleNamespace(  # full duck-typed Candidate shape
            identity=_identity("m002"),
            state=CandidateState.TRADE_ELIGIBLE,
            version=4,
            created_at=NOW,
            updated_at=LATER,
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
def test_non_candidate_items_fail_closed(item):
    valid = _candidate(CandidateState.DISCOVERED, candidate_key="m001")

    with pytest.raises(TypeError, match="Candidate items, got"):
        project_workflow_occurrence("workflow-1", (valid, item))


def test_candidate_from_a_foreign_workflow_fails_closed():
    valid = _candidate(CandidateState.DISCOVERED, candidate_key="m001")
    foreign = _candidate(
        CandidateState.TRADE_ELIGIBLE,
        candidate_key="m002",
        workflow_id="workflow-2",
    )

    with pytest.raises(ValueError, match="belongs to workflow") as excinfo:
        project_workflow_occurrence("workflow-1", (valid, foreign))
    assert "workflow-2" in str(excinfo.value)
    assert "workflow-1" in str(excinfo.value)


def test_duplicate_candidate_id_fails_closed():
    first = _candidate(
        CandidateState.DISCOVERED, candidate_key="m001", candidate_id="cand-x"
    )
    second = _candidate(
        CandidateState.TRADE_ELIGIBLE,
        candidate_key="m002",
        candidate_id="cand-x",
    )

    with pytest.raises(ValueError, match="duplicate candidate_id 'cand-x'"):
        project_workflow_occurrence("workflow-1", (first, second))


def test_duplicate_candidate_key_fails_closed():
    first = _candidate(
        CandidateState.DISCOVERED, candidate_key="m001", candidate_id="cand-a"
    )
    second = _candidate(
        CandidateState.TRADE_ELIGIBLE,
        candidate_key="m001",
        candidate_id="cand-b",
    )

    with pytest.raises(ValueError, match="duplicate candidate_key 'm001'"):
        project_workflow_occurrence("workflow-1", (first, second))


class _CountingIterable:
    """Iterable that counts how many times iteration is started."""

    def __init__(self, items) -> None:
        self._items = list(items)
        self.iter_calls = 0

    def __iter__(self):
        self.iter_calls += 1
        return iter(self._items)


def test_candidate_iterable_is_materialized_exactly_once():
    items = (
        _candidate(CandidateState.NO_TRADE, candidate_key="m002"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m001"),
        _candidate(CandidateState.DISCOVERED, candidate_key="m003"),
    )
    source = _CountingIterable(items)

    projection = project_workflow_occurrence("workflow-1", source)

    assert source.iter_calls == 1
    assert projection.candidate_count == 3


def test_single_pass_generator_input_is_supported():
    def generate():
        yield _candidate(CandidateState.NO_TRADE, candidate_key="m001")
        yield _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002")

    projection = project_workflow_occurrence("workflow-1", generate())

    assert projection.candidate_count == 2
    assert tuple(view.candidate_key for view in projection.candidates) == (
        "m001",
        "m002",
    )


def test_order_is_deterministic_across_input_permutations():
    # Key order (m002, m004, m010, m031) differs from candidate_id order
    # (cand-alpha, cand-beta, cand-mid, cand-zeta), so this also proves
    # candidate_key takes precedence in the sort key.
    candidates = (
        _candidate(
            CandidateState.T24_FINALIZED,
            candidate_key="m010",
            candidate_id="cand-zeta",
        ),
        _candidate(
            CandidateState.NO_TRADE,
            candidate_key="m002",
            candidate_id="cand-alpha",
        ),
        _candidate(
            CandidateState.TRADE_ELIGIBLE,
            candidate_key="m031",
            candidate_id="cand-mid",
        ),
        _candidate(
            CandidateState.DISCOVERED,
            candidate_key="m004",
            candidate_id="cand-beta",
        ),
    )

    projections = [
        project_workflow_occurrence("workflow-1", permutation)
        for permutation in itertools.permutations(candidates)
    ]

    first = projections[0]
    assert all(projection == first for projection in projections[1:])
    assert tuple(view.candidate_key for view in first.candidates) == (
        "m002",
        "m004",
        "m010",
        "m031",
    )
    assert tuple(view.candidate_id for view in first.candidates) == (
        "cand-alpha",
        "cand-beta",
        "cand-zeta",
        "cand-mid",
    )


def test_projection_records_are_frozen_and_slots():
    projection = project_workflow_occurrence(
        "workflow-1",
        (_candidate(CandidateState.NO_TRADE, candidate_key="m001"),),
    )

    for record in (
        OccurrenceCandidateView,
        CandidateStateCount,
        CandidateActionCount,
        WorkflowOccurrenceProjection,
    ):
        assert record.__dataclass_params__.frozen is True
        assert record.__slots__ == tuple(
            field.name for field in dataclasses.fields(record)
        )

    with pytest.raises(dataclasses.FrozenInstanceError):
        projection.candidate_count = 5
    with pytest.raises(dataclasses.FrozenInstanceError):
        projection.candidates[0].state = CandidateState.REVIEWED
    with pytest.raises(dataclasses.FrozenInstanceError):
        projection.state_counts[0].count = 99
    with pytest.raises(TypeError):
        projection.candidates[0] = projection.candidates[0]
    assert projection.candidate_count == 1


def test_counts_are_exhaustive_in_declaration_order_with_zeros():
    candidates = (
        _candidate(CandidateState.DISCOVERED, candidate_key="m001"),
        _candidate(CandidateState.NO_TRADE, candidate_key="m002"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m003"),
        _candidate(CandidateState.NO_TRADE, candidate_key="m004"),
    )

    projection = project_workflow_occurrence("workflow-1", candidates)

    assert projection.candidate_count == 4
    assert len(projection.state_counts) == len(CandidateState)
    assert len(projection.action_counts) == len(CandidateRequiredAction)
    assert all(
        isinstance(count, CandidateStateCount)
        for count in projection.state_counts
    )
    assert all(
        isinstance(count, CandidateActionCount)
        for count in projection.action_counts
    )

    states = _state_counts(projection)
    assert states[CandidateState.DISCOVERED] == 1
    assert states[CandidateState.NO_TRADE] == 2
    assert states[CandidateState.TRADE_ELIGIBLE] == 1
    assert states[CandidateState.REMOTE_UNKNOWN] == 0
    assert states[CandidateState.REVIEWED] == 0
    assert sum(states.values()) == 4

    actions = _action_counts(projection)
    assert actions[CandidateRequiredAction.RESEARCH_T24] == 1
    assert actions[CandidateRequiredAction.NONE] == 2
    assert actions[CandidateRequiredAction.APPROVE_TRADE] == 1
    assert actions[CandidateRequiredAction.INVESTIGATE] == 0
    assert actions[CandidateRequiredAction.RESEARCH_T2] == 0
    assert sum(actions.values()) == 4


def test_candidate_view_copies_evidence_exactly():
    candidates = (
        _candidate(  # optional event_id stays None
            CandidateState.DISCOVERED, candidate_key="m001", event_id=None
        ),
        _candidate(  # rich terminal evidence
            CandidateState.REJECTED, candidate_key="m002", version=9
        ),
        _candidate(  # strategy without approval snapshot
            CandidateState.TRADE_ELIGIBLE, candidate_key="m003"
        ),
    )

    projection = project_workflow_occurrence("workflow-1", candidates)
    views = {
        view.candidate_key: view for view in projection.candidates
    }

    for candidate in candidates:
        identity = candidate.identity
        view = views[identity.candidate_key]
        assert isinstance(view, OccurrenceCandidateView)
        assert view.candidate_id == identity.candidate_id
        assert view.workflow_id == identity.workflow_id
        assert view.candidate_key == identity.candidate_key
        assert view.market_id == identity.market_id
        assert view.event_id == identity.event_id
        assert view.state == candidate.state
        assert view.version == candidate.version
        assert view.created_at is candidate.created_at
        assert view.updated_at is candidate.updated_at
        assert view.terminal_reason is candidate.terminal_reason
        assert view.strategy_id == candidate.strategy_id
        assert view.approval_fingerprint == candidate.approval_fingerprint
        assert view.required_action is project_candidate_required_action(
            candidate
        )


def test_required_action_is_delegated_never_duplicated(monkeypatch):
    original = occurrence_projection.project_candidate_required_action
    calls: list[Candidate] = []

    def spy(candidate: Candidate) -> CandidateRequiredAction:
        calls.append(candidate)
        return original(candidate)

    monkeypatch.setattr(
        occurrence_projection, "project_candidate_required_action", spy
    )
    eligible = _candidate(
        CandidateState.TRADE_ELIGIBLE, candidate_key="m002"
    )
    no_trade = _candidate(CandidateState.NO_TRADE, candidate_key="m001")

    projection = project_workflow_occurrence(
        "workflow-1", (eligible, no_trade)
    )

    # Delegation happened for every candidate and for nothing else; each
    # view also revalidates against a value-equal reconstruction, so the
    # exact call count and order are deliberately not pinned here.
    assert set(calls) == {eligible, no_trade}
    actions = {
        view.candidate_key: view.required_action
        for view in projection.candidates
    }
    assert actions["m001"] is CandidateRequiredAction.NONE
    assert actions["m002"] is CandidateRequiredAction.APPROVE_TRADE

    # The imported projector is the only source of action truth: when it
    # answers differently, the views follow, proving this module keeps no
    # local copy of the state→action mapping.
    monkeypatch.setattr(
        occurrence_projection,
        "project_candidate_required_action",
        lambda candidate: CandidateRequiredAction.INVESTIGATE,
    )
    overridden = project_workflow_occurrence(
        "workflow-1", (eligible, no_trade)
    )
    assert all(
        view.required_action is CandidateRequiredAction.INVESTIGATE
        for view in overridden.candidates
    )


def test_projection_exposes_no_singular_workflow_action_or_stage():
    projection = project_workflow_occurrence(
        "workflow-1",
        (_candidate(CandidateState.NO_TRADE, candidate_key="m001"),),
    )

    assert [field.name for field in dataclasses.fields(projection)] == [
        "workflow_id",
        "candidates",
        "candidate_count",
        "state_counts",
        "action_counts",
    ]
    for forbidden in (
        "required_action",
        "pending_action",
        "stage",
        "decision",
        "candidate",
        "selector",
    ):
        assert not hasattr(projection, forbidden)

    parameters = signature(project_workflow_occurrence).parameters
    assert list(parameters) == ["workflow_id", "candidates"]
    assert all(
        parameters[name].kind
        in {Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD}
        for name in parameters
    )


def test_module_defines_only_the_occurrence_projector_function():
    functions = {
        name
        for name, value in vars(occurrence_projection).items()
        if isinstance(value, FunctionType) and not name.startswith("_")
    }
    # dataclass is the imported factory and project_candidate_required_action
    # is the imported per-candidate delegate; project_workflow_occurrence is
    # the only function defined for occurrence-level use.
    assert functions <= {
        "dataclass",
        "project_candidate_required_action",
        "project_workflow_occurrence",
    }
    assert "project_workflow_occurrence" in functions


def test_projection_record_fail_closed_on_direct_construction():
    projection = project_workflow_occurrence(
        "workflow-1",
        (
            _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        ),
    )

    with pytest.raises(ValueError, match="workflow_id must be non-empty"):
        dataclasses.replace(projection, workflow_id=" ")
    with pytest.raises(ValueError, match="candidate_count"):
        dataclasses.replace(projection, candidate_count=7)
    with pytest.raises(ValueError, match="sorted"):
        dataclasses.replace(projection, candidates=projection.candidates[::-1])
    with pytest.raises(ValueError, match="exhaustive"):
        dataclasses.replace(projection, state_counts=projection.state_counts[1:])
    assert projection.candidate_count == 2


def test_forged_same_total_state_count_redistribution_fails_closed():
    projection = project_workflow_occurrence(
        "workflow-1",
        (
            _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        ),
    )

    totals = _state_counts(projection)
    totals[CandidateState.NO_TRADE] -= 1
    totals[CandidateState.TRADE_ELIGIBLE] += 1
    forged = tuple(
        CandidateStateCount(state=state, count=totals[state])
        for state in CandidateState
    )

    # The forgery keeps the grand total, bucket order, and bucket types, so
    # only exact per-bucket matching against the candidate views catches it.
    assert sum(count.count for count in forged) == projection.candidate_count
    with pytest.raises(ValueError, match="state_counts must exactly match"):
        dataclasses.replace(projection, state_counts=forged)
    assert projection.state_counts != forged


def test_forged_same_total_action_count_redistribution_fails_closed():
    projection = project_workflow_occurrence(
        "workflow-1",
        (
            _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        ),
    )

    totals = _action_counts(projection)
    totals[CandidateRequiredAction.NONE] -= 1
    totals[CandidateRequiredAction.APPROVE_TRADE] += 1
    forged = tuple(
        CandidateActionCount(action=action, count=totals[action])
        for action in CandidateRequiredAction
    )

    assert sum(count.count for count in forged) == projection.candidate_count
    with pytest.raises(ValueError, match="action_counts must exactly match"):
        dataclasses.replace(projection, action_counts=forged)
    assert projection.action_counts != forged


def test_forged_candidate_view_state_change_fails_closed():
    projection = project_workflow_occurrence(
        "workflow-1",
        (
            _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        ),
    )

    # Reverse direction: forge a candidate view instead of the counts; the
    # unchanged count buckets must no longer match it.
    forged_view = dataclasses.replace(
        projection.candidates[0], state=CandidateState.REVIEWED
    )

    with pytest.raises(ValueError, match="state_counts must exactly match"):
        dataclasses.replace(
            projection,
            candidates=(forged_view, projection.candidates[1]),
        )


def test_forged_no_trade_view_stamped_approve_trade_fails_closed():
    """#130/#132 regression: a terminal NO_TRADE view stamped
    approve_trade is rejected while constructing the view itself, so
    action count buckets can never be rearranged around it to look
    consistent."""
    projection = project_workflow_occurrence(
        "workflow-1",
        (_candidate(CandidateState.NO_TRADE, candidate_key="m001"),),
    )
    view = projection.candidates[0]
    assert view.required_action is CandidateRequiredAction.NONE

    # A dataclasses.replace forgery is caught at the view, before any
    # projection-level count check could run.
    with pytest.raises(
        ValueError, match="required_action must equal the candidate projection"
    ):
        dataclasses.replace(
            view, required_action=CandidateRequiredAction.APPROVE_TRADE
        )

    # Direct construction from raw fields fails identically, even with
    # every other field copied exactly from a valid view.
    with pytest.raises(
        ValueError, match="required_action must equal the candidate projection"
    ):
        OccurrenceCandidateView(
            candidate_id=view.candidate_id,
            workflow_id=view.workflow_id,
            candidate_key=view.candidate_key,
            market_id=view.market_id,
            event_id=view.event_id,
            state=view.state,
            version=view.version,
            created_at=view.created_at,
            updated_at=view.updated_at,
            terminal_reason=view.terminal_reason,
            strategy_id=view.strategy_id,
            approval_fingerprint=view.approval_fingerprint,
            required_action=CandidateRequiredAction.APPROVE_TRADE,
        )


def test_view_rejects_evidence_the_candidate_aggregate_forbids():
    """The view rebuilds the Candidate aggregate, so copied evidence the
    aggregate rejects fails closed instead of slipping through loose
    view-level field checks."""
    projection = project_workflow_occurrence(
        "workflow-1",
        (_candidate(CandidateState.NO_TRADE, candidate_key="m001"),),
    )
    view = projection.candidates[0]

    with pytest.raises(ValueError, match="updated_at cannot precede created_at"):
        dataclasses.replace(view, created_at=LATER, updated_at=NOW)

    with pytest.raises(
        ValueError, match="trade_eligible cannot carry a terminal reason"
    ):
        dataclasses.replace(view, state=CandidateState.TRADE_ELIGIBLE)


@pytest.mark.parametrize(
    "count", [True, False, 1.0, float("nan"), "1", None, 3 + 0j]
)
def test_count_records_reject_bool_and_non_integer_counts(count):
    with pytest.raises(
        ValueError, match="state count must be a non-negative integer"
    ):
        CandidateStateCount(state=CandidateState.NO_TRADE, count=count)
    with pytest.raises(
        ValueError, match="action count must be a non-negative integer"
    ):
        CandidateActionCount(action=CandidateRequiredAction.NONE, count=count)


@pytest.mark.parametrize("candidate_count", [True, 1.0])
def test_projection_rejects_non_integer_candidate_count(candidate_count):
    # True == 1 and 1.0 == 1, so the len(candidates) equality alone cannot
    # catch these forgeries; only the integer-type check can.
    projection = project_workflow_occurrence(
        "workflow-1",
        (_candidate(CandidateState.NO_TRADE, candidate_key="m001"),),
    )
    assert candidate_count == projection.candidate_count

    with pytest.raises(
        ValueError, match="candidate_count must be a non-negative integer"
    ):
        dataclasses.replace(projection, candidate_count=candidate_count)


def test_no_trade_sibling_stays_none_while_eligible_sibling_approves():
    """#130/#132: inside one occurrence, the terminal NO_TRADE candidate
    keeps its own `none` action while the TRADE_ELIGIBLE sibling keeps
    `approve_trade`; no workflow-level advertisement exists to leak
    between them."""
    no_trade = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    eligible = _candidate(
        CandidateState.TRADE_ELIGIBLE, candidate_key="m002"
    )

    projection = project_workflow_occurrence(
        "workflow-1", (no_trade, eligible)
    )

    views = {
        view.candidate_key: view.required_action
        for view in projection.candidates
    }
    assert views["m001"] is CandidateRequiredAction.NONE
    assert views["m002"] is CandidateRequiredAction.APPROVE_TRADE

    states = _state_counts(projection)
    assert states[CandidateState.NO_TRADE] == 1
    assert states[CandidateState.TRADE_ELIGIBLE] == 1

    actions = _action_counts(projection)
    assert actions[CandidateRequiredAction.NONE] == 1
    assert actions[CandidateRequiredAction.APPROVE_TRADE] == 1

    assert not hasattr(projection, "required_action")


V3_PACKAGES = {"domain", "persistence"}
PROJECTION_MODULE = "trader.domain.occurrence_projection"
PROJECTION_NAMES = {
    "CandidateActionCount",
    "CandidateStateCount",
    "OccurrenceCandidateView",
    "WorkflowOccurrenceProjection",
    "project_workflow_occurrence",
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
