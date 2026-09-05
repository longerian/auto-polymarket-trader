from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta

import pytest

import trader.domain.candidate as candidate_module
from trader.domain import (
    Candidate,
    CandidateIdentity,
    CandidateInvariantViolation,
    CandidateState,
    CandidateTransition,
    CandidateVersionConflict,
    EvidenceRef,
    InvalidCandidateTransition,
    TerminalReason,
    apply_candidate_transition,
)
from trader.domain.candidate import validate_candidate_snapshot
from trader.domain.transitions import ALLOWED_TRANSITIONS

SHA_A = "a" * 64
SHA_B = "b" * 64
NOW = datetime(2026, 9, 4, 1, 0, tzinfo=UTC)


def _candidate(candidate_key: str = "m001") -> Candidate:
    return Candidate.discovered(
        CandidateIdentity(
            candidate_id=f"cand-{candidate_key}",
            workflow_id="workflow-1",
            candidate_key=candidate_key,
            market_id=f"market-{candidate_key}",
            event_id="event-1",
        ),
        occurred_at=NOW,
    )


def _command(
    candidate: Candidate,
    target: CandidateState,
    *,
    step: int = 1,
    terminal_reason: TerminalReason | None = None,
    strategy_id: str | None = None,
    approval_fingerprint: str | None = None,
) -> CandidateTransition:
    return CandidateTransition(
        target_state=target,
        expected_version=candidate.version,
        idempotency_key=f"{candidate.identity.candidate_id}:{target.value}",
        input_fingerprint=SHA_A,
        evidence=(EvidenceRef(ref=f"artifact://step-{step}", sha256=SHA_B),),
        occurred_at=NOW + timedelta(minutes=step),
        actor="test-kernel",
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id="job-1",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )


def _advance(
    candidate: Candidate,
    target: CandidateState,
    *,
    step: int,
    **kwargs,
) -> Candidate:
    return apply_candidate_transition(
        candidate, _command(candidate, target, step=step, **kwargs)
    ).candidate


def _t2_finalized() -> Candidate:
    candidate = _candidate()
    states = (
        CandidateState.T24_RESEARCH_PENDING,
        CandidateState.T24_RESEARCH_VALID,
        CandidateState.T24_FINALIZED,
        CandidateState.T2_SCHEDULED,
        CandidateState.T2_RESEARCH_PENDING,
        CandidateState.T2_FINALIZED,
    )
    for step, state in enumerate(states, start=1):
        candidate = _advance(candidate, state, step=step)
    return candidate


def _execution_pending() -> Candidate:
    candidate = _advance(
        _t2_finalized(),
        CandidateState.TRADE_ELIGIBLE,
        step=7,
        strategy_id="strategy-1",
    )
    return _advance(
        candidate,
        CandidateState.EXECUTION_PENDING,
        step=8,
        approval_fingerprint=SHA_A,
    )


def _snapshot(state: CandidateState) -> Candidate:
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
        identity=_candidate().identity,
        state=state,
        version=4,
        created_at=NOW,
        updated_at=NOW,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )


def _valid_command_for_edge(
    candidate: Candidate, target: CandidateState
) -> CandidateTransition:
    terminal_reason = None
    if target in {
        CandidateState.NO_TRADE,
        CandidateState.REJECTED,
        CandidateState.REMOTE_UNKNOWN,
    }:
        terminal_reason = TerminalReason(f"to_{target.value}")
    strategy_id = None
    if target is CandidateState.TRADE_ELIGIBLE and candidate.strategy_id is None:
        strategy_id = "strategy-1"
    approval_fingerprint = None
    if (
        target is CandidateState.EXECUTION_PENDING
        and candidate.approval_fingerprint is None
    ):
        approval_fingerprint = SHA_A
    return _command(
        candidate,
        target,
        step=1,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
    )


def test_candidate_identity_and_snapshot_are_immutable():
    candidate = _candidate()

    assert candidate.identity.legacy_key == ("workflow-1", "m001")
    assert candidate.version == 0
    with pytest.raises(FrozenInstanceError):
        candidate.identity.market_id = "other"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        candidate.state = CandidateState.NO_TRADE  # type: ignore[misc]


def test_transition_table_covers_every_state():
    assert set(ALLOWED_TRANSITIONS) == set(CandidateState)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (source, target)
        for source, targets in ALLOWED_TRANSITIONS.items()
        for target in targets
    ],
)
def test_every_declared_transition_is_executable(source, target):
    candidate = _snapshot(source)

    result = apply_candidate_transition(
        candidate, _valid_command_for_edge(candidate, target)
    )

    assert result.event.prior_state is source
    assert result.event.result_state is target


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (source, target)
        for source in CandidateState
        for target in CandidateState
        if target not in ALLOWED_TRANSITIONS[source]
    ],
)
def test_every_undeclared_transition_fails_closed(source, target):
    candidate = _snapshot(source)

    with pytest.raises(InvalidCandidateTransition):
        apply_candidate_transition(
            candidate, _valid_command_for_edge(candidate, target)
        )


def test_transition_records_versioned_content_addressed_event():
    candidate = _candidate()
    command = _command(
        candidate, CandidateState.T24_RESEARCH_PENDING, step=1
    )

    result = apply_candidate_transition(candidate, command)

    assert result.candidate.version == 1
    assert result.candidate.updated_at == command.occurred_at
    assert result.event.schema_version == 1
    assert result.event.candidate_id == candidate.identity.candidate_id
    assert result.event.prior_state is CandidateState.DISCOVERED
    assert result.event.result_state is CandidateState.T24_RESEARCH_PENDING
    assert result.event.prior_version == 0
    assert result.event.result_version == 1
    assert result.event.idempotency_key == command.idempotency_key
    assert result.event.input_fingerprint == SHA_A
    assert result.event.evidence == command.evidence
    assert result.event.originating_job_id == "job-1"


def test_illegal_stage_skip_fails_closed():
    candidate = _candidate()

    with pytest.raises(InvalidCandidateTransition, match="cannot transition"):
        apply_candidate_transition(
            candidate,
            _command(candidate, CandidateState.TRADE_ELIGIBLE, step=1),
        )


def test_stale_expected_version_is_rejected_before_transition():
    candidate = _candidate()
    command = _command(candidate, CandidateState.T24_RESEARCH_PENDING, step=1)
    command = replace(command, expected_version=1)

    with pytest.raises(CandidateVersionConflict, match="expected 1, current 0"):
        apply_candidate_transition(candidate, command)


def test_no_trade_is_candidate_local_and_can_only_advance_to_review():
    first = _candidate("m001")
    second = _candidate("m002")
    reason = TerminalReason("insufficient_evidence")

    first = _advance(
        first,
        CandidateState.NO_TRADE,
        step=1,
        terminal_reason=reason,
    )

    assert first.state is CandidateState.NO_TRADE
    assert second.state is CandidateState.DISCOVERED
    with pytest.raises(InvalidCandidateTransition):
        apply_candidate_transition(
            first,
            _command(
                first,
                CandidateState.TRADE_ELIGIBLE,
                step=2,
                strategy_id="strategy-1",
            ),
        )

    reviewed = _advance(first, CandidateState.REVIEWED, step=2)
    assert reviewed.terminal_reason == reason


def test_t2_finalized_can_record_terminal_no_trade():
    candidate = _t2_finalized()

    candidate = _advance(
        candidate,
        CandidateState.NO_TRADE,
        step=7,
        terminal_reason=TerminalReason("t2_evidence_veto"),
    )

    assert candidate.state is CandidateState.NO_TRADE
    assert candidate.terminal_reason == TerminalReason("t2_evidence_veto")


def test_trade_path_requires_strategy_and_exact_approval():
    candidate = _t2_finalized()

    with pytest.raises(CandidateInvariantViolation, match="strategy_id"):
        apply_candidate_transition(
            candidate,
            _command(candidate, CandidateState.TRADE_ELIGIBLE, step=7),
        )

    candidate = _advance(
        candidate,
        CandidateState.TRADE_ELIGIBLE,
        step=7,
        strategy_id="football_1x2_bounded_loss/1.1.1",
    )
    with pytest.raises(CandidateInvariantViolation, match="approval"):
        apply_candidate_transition(
            candidate,
            _command(candidate, CandidateState.EXECUTION_PENDING, step=8),
        )

    candidate = _advance(
        candidate,
        CandidateState.EXECUTION_PENDING,
        step=8,
        approval_fingerprint=SHA_A,
    )
    assert candidate.strategy_id == "football_1x2_bounded_loss/1.1.1"
    assert candidate.approval_fingerprint == SHA_A


def test_trade_path_can_settle_and_review_without_changing_authority_data():
    candidate = _advance(
        _t2_finalized(),
        CandidateState.TRADE_ELIGIBLE,
        step=7,
        strategy_id="strategy-1",
    )
    candidate = _advance(
        candidate,
        CandidateState.EXECUTION_PENDING,
        step=8,
        approval_fingerprint=SHA_A,
    )
    candidate = _advance(candidate, CandidateState.EXECUTED, step=9)
    candidate = _advance(candidate, CandidateState.SETTLED, step=10)
    candidate = _advance(candidate, CandidateState.REVIEWED, step=11)

    assert candidate.state is CandidateState.REVIEWED
    assert candidate.version == 11
    assert candidate.strategy_id == "strategy-1"
    assert candidate.approval_fingerprint == SHA_A


def test_strategy_and_approval_are_immutable_after_attachment():
    candidate = _advance(
        _t2_finalized(),
        CandidateState.TRADE_ELIGIBLE,
        step=7,
        strategy_id="strategy-1",
    )
    candidate = _advance(
        candidate,
        CandidateState.EXECUTION_PENDING,
        step=8,
        approval_fingerprint=SHA_A,
    )

    with pytest.raises(CandidateInvariantViolation, match="strategy_id"):
        apply_candidate_transition(
            candidate,
            _command(
                candidate,
                CandidateState.EXECUTED,
                step=9,
                strategy_id="strategy-2",
            ),
        )
    with pytest.raises(CandidateInvariantViolation, match="approval_fingerprint"):
        apply_candidate_transition(
            candidate,
            _command(
                candidate,
                CandidateState.EXECUTED,
                step=9,
                approval_fingerprint=SHA_B,
            ),
        )


def test_approval_cannot_be_attached_before_execution_pending():
    candidate = _candidate()

    with pytest.raises(CandidateInvariantViolation, match="only be attached"):
        apply_candidate_transition(
            candidate,
            _command(
                candidate,
                CandidateState.T24_RESEARCH_PENDING,
                step=1,
                approval_fingerprint=SHA_A,
            ),
        )


def test_remote_unknown_cannot_retry_submission_and_must_reconcile():
    candidate = _execution_pending()
    candidate = _advance(
        candidate,
        CandidateState.REMOTE_UNKNOWN,
        step=9,
        terminal_reason=TerminalReason("remote_submission_ambiguous"),
    )

    with pytest.raises(InvalidCandidateTransition):
        apply_candidate_transition(
            candidate,
            _command(candidate, CandidateState.EXECUTION_PENDING, step=10),
        )

    reconciled = _advance(candidate, CandidateState.EXECUTED, step=10)
    assert reconciled.terminal_reason is None
    assert reconciled.approval_fingerprint == SHA_A


def test_rejected_submission_and_remote_rejection_only_advance_to_review():
    rejected = _advance(
        _execution_pending(),
        CandidateState.REJECTED,
        step=9,
        terminal_reason=TerminalReason("pre_submit_rejected"),
    )
    reviewed = _advance(rejected, CandidateState.REVIEWED, step=10)
    assert reviewed.terminal_reason == TerminalReason("pre_submit_rejected")

    remote_unknown = _advance(
        _execution_pending(),
        CandidateState.REMOTE_UNKNOWN,
        step=9,
        terminal_reason=TerminalReason("remote_submission_ambiguous"),
    )
    remote_rejected = _advance(
        remote_unknown,
        CandidateState.REJECTED,
        step=10,
        terminal_reason=TerminalReason("remote_reconciled_rejected"),
    )
    assert remote_rejected.terminal_reason == TerminalReason(
        "remote_reconciled_rejected"
    )


def test_transition_timestamp_cannot_move_backwards():
    candidate = _snapshot(CandidateState.DISCOVERED)
    command = _valid_command_for_edge(
        candidate, CandidateState.T24_RESEARCH_PENDING
    )
    command = replace(command, occurred_at=NOW - timedelta(seconds=1))

    with pytest.raises(CandidateInvariantViolation, match="cannot precede"):
        apply_candidate_transition(candidate, command)


def test_terminal_state_requires_reason_and_normal_state_rejects_one():
    candidate = _candidate()

    with pytest.raises(CandidateInvariantViolation, match="terminal reason"):
        apply_candidate_transition(
            candidate,
            _command(candidate, CandidateState.NO_TRADE, step=1),
        )
    with pytest.raises(CandidateInvariantViolation, match="cannot set"):
        apply_candidate_transition(
            candidate,
            _command(
                candidate,
                CandidateState.T24_RESEARCH_PENDING,
                step=1,
                terminal_reason=TerminalReason("not_applicable"),
            ),
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("input_fingerprint", "ABC", "SHA-256"),
        ("evidence", (), "immutable evidence"),
        ("evidence", ("not-an-evidence-ref",), "EvidenceRef"),
        ("occurred_at", datetime(2026, 9, 4), "UTC-aware"),
    ],
)
def test_transition_metadata_is_fail_closed(field, value, message):
    values = {
        "target_state": CandidateState.T24_RESEARCH_PENDING,
        "expected_version": 0,
        "idempotency_key": "transition-1",
        "input_fingerprint": SHA_A,
        "evidence": (EvidenceRef("artifact://one", SHA_B),),
        "occurred_at": NOW + timedelta(minutes=1),
        "actor": "test-kernel",
    }
    values[field] = value

    with pytest.raises(ValueError, match=message):
        CandidateTransition(**values)


def _construction_values(**changes) -> dict:
    values = {
        "identity": _candidate().identity,
        "state": CandidateState.DISCOVERED,
        "version": 4,
        "created_at": NOW,
        "updated_at": NOW,
        "terminal_reason": None,
        "strategy_id": None,
        "approval_fingerprint": None,
    }
    values.update(changes)
    return values


@pytest.mark.parametrize("state", list(CandidateState))
def test_candidate_construction_accepts_every_state_snapshot(state):
    # Characterization (V3-01E2 review): the constructor's snapshot
    # validation was extracted into the shared validate_candidate_snapshot
    # helper — every state's valid snapshot must keep constructing.
    assert _snapshot(state).state is state


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"identity": "not-an-identity"},
            "identity must be a CandidateIdentity",
        ),
        ({"state": "no_trade"}, "state must be a CandidateState"),
        ({"version": -1}, "candidate version must be non-negative"),
        (
            {"created_at": datetime(2026, 9, 4, 1, 0)},
            "created_at must be a UTC-aware datetime",
        ),
        (
            {"updated_at": datetime(2026, 9, 4, 1, 0)},
            "updated_at must be a UTC-aware datetime",
        ),
        (
            {"updated_at": NOW - timedelta(seconds=1)},
            "updated_at cannot precede created_at",
        ),
        ({"strategy_id": "  "}, "strategy_id must be non-empty text"),
        (
            {"terminal_reason": "veto"},
            "terminal_reason must be a TerminalReason",
        ),
        (
            {"approval_fingerprint": "XYZ"},
            "approval_fingerprint must be a lowercase SHA-256 hex digest",
        ),
        (
            {"approval_fingerprint": SHA_A},
            "discovered cannot carry approval_fingerprint",
        ),
        (
            {"state": CandidateState.REVIEWED, "approval_fingerprint": SHA_A},
            "approval_fingerprint requires strategy_id",
        ),
        (
            {"state": CandidateState.NO_TRADE},
            "no_trade requires a terminal reason",
        ),
        (
            {"terminal_reason": TerminalReason("not_applicable")},
            "discovered cannot carry a terminal reason",
        ),
        (
            {"state": CandidateState.TRADE_ELIGIBLE},
            "trade_eligible requires strategy_id",
        ),
        (
            {
                "state": CandidateState.EXECUTION_PENDING,
                "strategy_id": "strategy-1",
            },
            "execution_pending requires approval_fingerprint",
        ),
    ],
)
def test_candidate_construction_rejects_invalid_snapshots_with_exact_messages(
    changes, message
):
    # Characterization (V3-01E2 review): each invalid construction must
    # keep failing on the same first violation with the same message the
    # inline validation produced before the extraction.
    with pytest.raises(ValueError, match=message):
        Candidate(**_construction_values(**changes))


def test_candidate_construction_delegates_to_the_shared_validator(
    monkeypatch,
):
    # The constructor must apply the shared validator — not a duplicated
    # copy of the rules — passing exactly its own snapshot fields.
    calls: list[dict] = []
    real = candidate_module.validate_candidate_snapshot

    def spy(**kwargs):
        calls.append(kwargs)
        return real(**kwargs)

    identity = _candidate().identity
    monkeypatch.setattr(candidate_module, "validate_candidate_snapshot", spy)
    candidate = Candidate(
        identity=identity,
        state=CandidateState.NO_TRADE,
        version=4,
        created_at=NOW,
        updated_at=NOW,
        terminal_reason=TerminalReason("representative_terminal"),
        strategy_id=None,
        approval_fingerprint=None,
    )

    assert candidate.state is CandidateState.NO_TRADE
    assert calls == [
        {
            "state": CandidateState.NO_TRADE,
            "version": 4,
            "created_at": NOW,
            "updated_at": NOW,
            "terminal_reason": candidate.terminal_reason,
            "strategy_id": None,
            "approval_fingerprint": None,
        }
    ]


def test_shared_validator_raises_the_constructors_exact_messages():
    # The legacy state proof (V3-01E2a) reuses these exact rules without
    # constructing an aggregate: same fields in, same first-violation
    # message out as through the constructor.
    values = {
        "state": CandidateState.NO_TRADE,
        "version": 3,
        "created_at": NOW,
        "updated_at": NOW,
        "terminal_reason": TerminalReason("representative_terminal"),
        "strategy_id": None,
        "approval_fingerprint": None,
    }
    validate_candidate_snapshot(**values)

    with pytest.raises(
        ValueError, match="no_trade requires a terminal reason"
    ):
        validate_candidate_snapshot(**{**values, "terminal_reason": None})
    with pytest.raises(
        ValueError, match="updated_at cannot precede created_at"
    ):
        validate_candidate_snapshot(
            **{**values, "updated_at": NOW - timedelta(seconds=1)}
        )
    with pytest.raises(ValueError, match="state must be a CandidateState"):
        validate_candidate_snapshot(**{**values, "state": "no_trade"})
    with pytest.raises(
        ValueError, match="trade_eligible requires strategy_id"
    ):
        validate_candidate_snapshot(
            **{
                **values,
                "state": CandidateState.TRADE_ELIGIBLE,
                "terminal_reason": None,
            }
        )
