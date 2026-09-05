"""Pure workflow occurrence audit projection for the isolated V3 domain.

A workflow occurrence groups candidate-scoped aggregates for audit and
scheduling only; it never decides another candidate's state or required
action. This projection is therefore a read-only, evidence-preserving
roll-up: every candidate view keeps its own ``required_action`` computed
by ``project_candidate_required_action``, and there is deliberately no
singular workflow-level required action, pending action, stage, or
candidate selector — #130/#132 proved a shared workflow advertisement
leaks one sibling's decision onto another (a terminal ``NO_TRADE``
candidate was advertised as ``approve_trade``).

The only inputs are the workflow id and the candidate snapshot iterable,
so clocks, the filesystem, the database, config, and services cannot
influence the result.

Every record is frozen and fails closed on direct construction: count
fields must be real non-negative integers (``bool`` and non-integer
numerics are rejected), every state/action count bucket must exactly
match the candidate views (so a forged record cannot redistribute counts
across buckets behind a correct grand total), and every candidate view
rebuilds the equivalent ``Candidate`` aggregate from its own identity and
evidence and requires its ``required_action`` to equal that aggregate's
``project_candidate_required_action`` — so a view stamped with another
candidate's decision (#130/#132) or carrying evidence the aggregate
forbids is rejected at the view itself, before count buckets could be
rearranged to look consistent.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
    _require_fingerprint,
    _require_text,
    _require_utc,
)
from trader.domain.candidate_actions import (
    CandidateRequiredAction,
    project_candidate_required_action,
)


def _require_count(name: str, value: int) -> None:
    # ``bool`` is an ``int`` subclass, so it is excluded explicitly: audit
    # counts must be real non-negative integers.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class OccurrenceCandidateView:
    """Read-only audit view of one candidate inside an occurrence.

    Direct construction is validated against the candidate-scoped source
    of truth rather than a second copy of its rules: the equivalent
    ``Candidate`` aggregate is rebuilt from this view's identity and
    evidence, and the stated ``required_action`` must equal that
    aggregate's ``project_candidate_required_action``.
    """

    candidate_id: str
    workflow_id: str
    candidate_key: str
    market_id: str
    event_id: str | None
    state: CandidateState
    version: int
    created_at: datetime
    updated_at: datetime
    terminal_reason: TerminalReason | None
    strategy_id: str | None
    approval_fingerprint: str | None
    required_action: CandidateRequiredAction

    def __post_init__(self) -> None:
        _require_text("candidate_id", self.candidate_id)
        _require_text("workflow_id", self.workflow_id)
        _require_text("candidate_key", self.candidate_key)
        _require_text("market_id", self.market_id)
        if self.event_id is not None:
            _require_text("event_id", self.event_id)
        if not isinstance(self.state, CandidateState):
            raise ValueError("state must be a CandidateState")
        if self.version < 0:
            raise ValueError("candidate version must be non-negative")
        _require_utc("created_at", self.created_at)
        _require_utc("updated_at", self.updated_at)
        if self.terminal_reason is not None and not isinstance(
            self.terminal_reason, TerminalReason
        ):
            raise ValueError("terminal_reason must be a TerminalReason")
        if self.strategy_id is not None:
            _require_text("strategy_id", self.strategy_id)
        if self.approval_fingerprint is not None:
            _require_fingerprint(
                "approval_fingerprint", self.approval_fingerprint
            )
        if not isinstance(self.required_action, CandidateRequiredAction):
            raise ValueError(
                "required_action must be a CandidateRequiredAction"
            )
        # Reuse — do not duplicate — the aggregate's invariants and the
        # candidate-local action projector: rebuild the equivalent
        # Candidate and require the stated action to be exactly what the
        # projector derives from it. A forged view (terminal NO_TRADE
        # stamped approve_trade, #130/#132) or copied evidence the
        # aggregate forbids (updated_at before created_at, illegal
        # state/evidence combinations) fails closed here, before any
        # count bucket could be rearranged to look consistent.
        candidate = Candidate(
            identity=CandidateIdentity(
                candidate_id=self.candidate_id,
                workflow_id=self.workflow_id,
                candidate_key=self.candidate_key,
                market_id=self.market_id,
                event_id=self.event_id,
            ),
            state=self.state,
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
            terminal_reason=self.terminal_reason,
            strategy_id=self.strategy_id,
            approval_fingerprint=self.approval_fingerprint,
        )
        projected_action = project_candidate_required_action(candidate)
        if self.required_action is not projected_action:
            raise ValueError(
                "required_action must equal the candidate projection "
                f"{projected_action.value!r} for state {self.state.value}"
            )


@dataclass(frozen=True, slots=True)
class CandidateStateCount:
    """One exhaustive ``CandidateState`` bucket and its candidate total."""

    state: CandidateState
    count: int

    def __post_init__(self) -> None:
        if not isinstance(self.state, CandidateState):
            raise ValueError("state must be a CandidateState")
        _require_count("state count", self.count)


@dataclass(frozen=True, slots=True)
class CandidateActionCount:
    """One exhaustive ``CandidateRequiredAction`` bucket and its total."""

    action: CandidateRequiredAction
    count: int

    def __post_init__(self) -> None:
        if not isinstance(self.action, CandidateRequiredAction):
            raise ValueError("action must be a CandidateRequiredAction")
        _require_count("action count", self.count)


@dataclass(frozen=True, slots=True)
class WorkflowOccurrenceProjection:
    """Immutable audit roll-up of one workflow occurrence's candidates.

    There is intentionally no workflow-level ``required_action`` or any
    other singular decision field: candidate action truth stays
    candidate-local (#130/#132). Construction fails closed: every state
    and action count bucket must exactly match the candidate views, not
    merely total them.
    """

    workflow_id: str
    candidates: tuple[OccurrenceCandidateView, ...]
    candidate_count: int
    state_counts: tuple[CandidateStateCount, ...]
    action_counts: tuple[CandidateActionCount, ...]

    def __post_init__(self) -> None:
        _require_text("workflow_id", self.workflow_id)
        if not isinstance(self.candidates, tuple) or not all(
            isinstance(view, OccurrenceCandidateView)
            for view in self.candidates
        ):
            raise ValueError(
                "candidates must be a tuple of OccurrenceCandidateView"
            )
        if not isinstance(self.state_counts, tuple) or not all(
            isinstance(count, CandidateStateCount)
            for count in self.state_counts
        ):
            raise ValueError(
                "state_counts must be a tuple of CandidateStateCount"
            )
        if not isinstance(self.action_counts, tuple) or not all(
            isinstance(count, CandidateActionCount)
            for count in self.action_counts
        ):
            raise ValueError(
                "action_counts must be a tuple of CandidateActionCount"
            )
        _require_count("candidate_count", self.candidate_count)
        if self.candidate_count != len(self.candidates):
            raise ValueError("candidate_count must match the candidate views")
        for view in self.candidates:
            if view.workflow_id != self.workflow_id:
                raise ValueError(
                    "candidate views must share the projection workflow_id"
                )
        candidate_ids = [view.candidate_id for view in self.candidates]
        candidate_keys = [view.candidate_key for view in self.candidates]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("candidate views must have unique candidate_id")
        if len(set(candidate_keys)) != len(candidate_keys):
            raise ValueError("candidate views must have unique candidate_key")
        if list(self.candidates) != sorted(
            self.candidates,
            key=lambda view: (view.candidate_key, view.candidate_id),
        ):
            raise ValueError(
                "candidate views must be sorted by "
                "(candidate_key, candidate_id)"
            )
        if tuple(count.state for count in self.state_counts) != tuple(
            CandidateState
        ):
            raise ValueError(
                "state_counts must be exhaustive in CandidateState order"
            )
        if tuple(count.action for count in self.action_counts) != tuple(
            CandidateRequiredAction
        ):
            raise ValueError(
                "action_counts must be exhaustive in "
                "CandidateRequiredAction order"
            )
        view_state_totals = {state: 0 for state in CandidateState}
        view_action_totals = {action: 0 for action in CandidateRequiredAction}
        for view in self.candidates:
            view_state_totals[view.state] += 1
            view_action_totals[view.required_action] += 1
        for count in self.state_counts:
            if count.count != view_state_totals[count.state]:
                raise ValueError(
                    "state_counts must exactly match the candidate views"
                )
        for count in self.action_counts:
            if count.count != view_action_totals[count.action]:
                raise ValueError(
                    "action_counts must exactly match the candidate views"
                )


def project_workflow_occurrence(
    workflow_id: str,
    candidates: Iterable[Candidate],
) -> WorkflowOccurrenceProjection:
    """Project one workflow occurrence's candidate snapshot.

    Validation fails closed and never infers or repairs: ``workflow_id``
    must be non-empty text, the candidate iterable is materialized exactly
    once, every item must be a ``trader.domain`` ``Candidate`` belonging to
    exactly that workflow, and duplicate ``candidate_id`` or
    ``candidate_key`` values are rejected. An empty occurrence is valid.
    Sibling state never bleeds: each view's ``required_action`` comes only
    from ``project_candidate_required_action`` for that candidate.
    """

    _require_text("workflow_id", workflow_id)
    if isinstance(candidates, (str, bytes)) or not isinstance(
        candidates, Iterable
    ):
        raise TypeError(
            "project_workflow_occurrence requires an iterable of "
            f"trader.domain Candidate, got {type(candidates).__name__}"
        )
    materialized = tuple(candidates)

    seen_candidate_ids: set[str] = set()
    seen_candidate_keys: set[str] = set()
    views: list[OccurrenceCandidateView] = []
    state_totals = {state: 0 for state in CandidateState}
    action_totals = {action: 0 for action in CandidateRequiredAction}
    for candidate in materialized:
        if not isinstance(candidate, Candidate):
            raise TypeError(
                "project_workflow_occurrence requires trader.domain "
                f"Candidate items, got {type(candidate).__name__}"
            )
        identity = candidate.identity
        if identity.workflow_id != workflow_id:
            raise ValueError(
                f"candidate {identity.candidate_id} belongs to workflow "
                f"{identity.workflow_id!r}, not {workflow_id!r}"
            )
        if identity.candidate_id in seen_candidate_ids:
            raise ValueError(
                f"duplicate candidate_id {identity.candidate_id!r} "
                "in workflow occurrence"
            )
        if identity.candidate_key in seen_candidate_keys:
            raise ValueError(
                f"duplicate candidate_key {identity.candidate_key!r} "
                "in workflow occurrence"
            )
        seen_candidate_ids.add(identity.candidate_id)
        seen_candidate_keys.add(identity.candidate_key)
        required_action = project_candidate_required_action(candidate)
        state_totals[candidate.state] += 1
        action_totals[required_action] += 1
        views.append(
            OccurrenceCandidateView(
                candidate_id=identity.candidate_id,
                workflow_id=identity.workflow_id,
                candidate_key=identity.candidate_key,
                market_id=identity.market_id,
                event_id=identity.event_id,
                state=candidate.state,
                version=candidate.version,
                created_at=candidate.created_at,
                updated_at=candidate.updated_at,
                terminal_reason=candidate.terminal_reason,
                strategy_id=candidate.strategy_id,
                approval_fingerprint=candidate.approval_fingerprint,
                required_action=required_action,
            )
        )

    ordered = tuple(
        sorted(views, key=lambda view: (view.candidate_key, view.candidate_id))
    )
    return WorkflowOccurrenceProjection(
        workflow_id=workflow_id,
        candidates=ordered,
        candidate_count=len(ordered),
        state_counts=tuple(
            CandidateStateCount(state=state, count=state_totals[state])
            for state in CandidateState
        ),
        action_counts=tuple(
            CandidateActionCount(action=action, count=action_totals[action])
            for action in CandidateRequiredAction
        ),
    )
