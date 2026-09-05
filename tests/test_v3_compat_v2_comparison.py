"""V3-01E2b1: comparison result contracts (trader/compat/v2_comparison.py).

Coverage for the frozen contract half of the comparison phase: the
typed status/reason vocabulary and its exhaustive pairing, one valid
canonical entry per reason (including the mandatory #130/#132 incident
shape), fail-closed direct construction for every field/type/evidence
forgery — with the stored ``v3_state``/``projected_required_action``
pair revalidated against the immutable candidate-actions mapping for
every ``CandidateState``, so only ``TRADE_ELIGIBLE`` can ever claim
``approve_trade`` — exact export provenance, deterministic
``(source_ref, candidate_id)`` ordering, unique attributions, exact
``entry_count``, exhaustive zero-inclusive ordered counts, frozen/slots
records, no singular workflow decision surface, the exact AST import
boundary, and the no-engine guard. There is deliberately no engine,
pairing, candidate materialization, export traversal, or classification
run in this phase; the deterministic engine is pending V3-01E2b2.
"""

import ast
import dataclasses
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

import trader.compat
import trader.compat.v2_comparison as v2_comparison
from trader.compat import (
    V2ComparisonEntry,
    V2ComparisonReason,
    V2ComparisonResult,
    V2ComparisonStatus,
    V2ComparisonStatusCount,
)
from trader.domain.candidate import CandidateState
from trader.domain.candidate_actions import (
    CANDIDATE_REQUIRED_ACTIONS,
    CandidateRequiredAction,
)

EXPORTED_AT = datetime(2026, 9, 5, 3, 0, tzinfo=UTC)
PAYLOAD_SHA256 = "d" * 64
REF = "v2-export/run-2026-09-04/"

# The unique status each reason belongs to (mirrors the module's
# import-time exhaustive pairing asserts).
_STATUS_OF = {
    reason: status
    for status, reasons in v2_comparison._REASONS_BY_STATUS.items()
    for reason in reasons
}


def _canonical_entry(reason: V2ComparisonReason) -> V2ComparisonEntry:
    """One canonical valid entry per reason.

    Each shape is exactly the evidence the pending V3-01E2b2 classifier
    emits for that reason: paired rows carry the shared legacy key and
    both sides' typed claims, the #130/#132 incident row keeps the raw
    ``approve_trade`` observation against a terminal ``NO_TRADE`` pair,
    and unresolved rows claim only what their precedence step proves.
    """

    shapes = {
        V2ComparisonReason.STATE_AND_ACTION_AGREE: {
            "source_ref": REF + "m002", "candidate_id": "cand-m002",
            "workflow_id": "workflow-1", "candidate_key": "m002",
            "v2_state": CandidateState.TRADE_ELIGIBLE,
            "v3_state": CandidateState.TRADE_ELIGIBLE,
            "observed_required_action": "approve_trade",
            "projected_required_action": CandidateRequiredAction.APPROVE_TRADE,
        },
        V2ComparisonReason.STATE_DIFFERS: {
            "source_ref": REF + "m003", "candidate_id": "cand-m003",
            "workflow_id": "workflow-1", "candidate_key": "m003",
            "v2_state": CandidateState.NO_TRADE,
            "v3_state": CandidateState.TRADE_ELIGIBLE,
            "observed_required_action": "approve_trade",
            "projected_required_action": CandidateRequiredAction.APPROVE_TRADE,
        },
        # The #130/#132 incident shape: V2 advertised approve_trade for a
        # terminal NO_TRADE candidate whose own projection stays none.
        V2ComparisonReason.ACTION_DIFFERS: {
            "source_ref": REF + "m001", "candidate_id": "cand-m001",
            "workflow_id": "workflow-1", "candidate_key": "m001",
            "v2_state": CandidateState.NO_TRADE,
            "v3_state": CandidateState.NO_TRADE,
            "observed_required_action": "approve_trade",
            "projected_required_action": CandidateRequiredAction.NONE,
        },
        # The reverse incident shape: V2 claims TRADE_ELIGIBLE plus
        # approve_trade while the independent V3 candidate is NO_TRADE.
        V2ComparisonReason.STATE_AND_ACTION_DIFFER: {
            "source_ref": REF + "m004", "candidate_id": "cand-m004",
            "workflow_id": "workflow-1", "candidate_key": "m004",
            "v2_state": CandidateState.TRADE_ELIGIBLE,
            "v3_state": CandidateState.NO_TRADE,
            "observed_required_action": "approve_trade",
            "projected_required_action": CandidateRequiredAction.NONE,
        },
        V2ComparisonReason.V2_IDENTITY_UNPROVEN: {
            "source_ref": REF + "bad", "candidate_id": None,
            "workflow_id": None, "candidate_key": None,
            "v2_state": None, "v3_state": None,
            "observed_required_action": "none",
            "projected_required_action": None,
        },
        V2ComparisonReason.MISSING_V3_COUNTERPART: {
            "source_ref": REF + "m099", "candidate_id": None,
            "workflow_id": "workflow-1", "candidate_key": "m099",
            "v2_state": CandidateState.NO_TRADE, "v3_state": None,
            "observed_required_action": "none",
            "projected_required_action": None,
        },
        V2ComparisonReason.V2_STATE_UNPROVEN: {
            "source_ref": REF + "m005", "candidate_id": "cand-m005",
            "workflow_id": "workflow-1", "candidate_key": "m005",
            "v2_state": None, "v3_state": CandidateState.NO_TRADE,
            "observed_required_action": "none",
            "projected_required_action": CandidateRequiredAction.NONE,
        },
        V2ComparisonReason.V2_ACTION_UNPROVEN: {
            "source_ref": REF + "m006", "candidate_id": "cand-m006",
            "workflow_id": "workflow-1", "candidate_key": "m006",
            "v2_state": CandidateState.NO_TRADE,
            "v3_state": CandidateState.NO_TRADE,
            "observed_required_action": "made-up/action v9",
            "projected_required_action": CandidateRequiredAction.NONE,
        },
        V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION: {
            "source_ref": None, "candidate_id": "cand-m007",
            "workflow_id": "workflow-1", "candidate_key": "m007",
            "v2_state": None, "v3_state": CandidateState.NO_TRADE,
            "observed_required_action": None,
            "projected_required_action": CandidateRequiredAction.NONE,
        },
    }
    return V2ComparisonEntry(
        status=_STATUS_OF[reason], reason=reason, **shapes[reason]
    )


def _result(entries: list[V2ComparisonEntry]) -> V2ComparisonResult:
    totals = {status: 0 for status in V2ComparisonStatus}
    for entry in entries:
        totals[entry.status] += 1
    return V2ComparisonResult(
        export_id="export-1",
        exported_at=EXPORTED_AT,
        payload_sha256=PAYLOAD_SHA256,
        entries=tuple(entries),
        entry_count=len(entries),
        status_counts=tuple(
            V2ComparisonStatusCount(status=status, count=totals[status])
            for status in V2ComparisonStatus
        ),
    )


def _counts(result: V2ComparisonResult) -> dict[V2ComparisonStatus, int]:
    return {count.status: count.count for count in result.status_counts}


def _full_result() -> V2ComparisonResult:
    # Already in (source_ref, candidate_id) order: the V3-only row sorts
    # first on its empty source_ref, then source_ref lexical order.
    return _result(
        [
            _canonical_entry(reason)
            for reason in (
                V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION,
                V2ComparisonReason.V2_IDENTITY_UNPROVEN,
                V2ComparisonReason.ACTION_DIFFERS,
                V2ComparisonReason.STATE_AND_ACTION_AGREE,
                V2ComparisonReason.STATE_DIFFERS,
                V2ComparisonReason.STATE_AND_ACTION_DIFFER,
                V2ComparisonReason.V2_STATE_UNPROVEN,
                V2ComparisonReason.V2_ACTION_UNPROVEN,
                V2ComparisonReason.MISSING_V3_COUNTERPART,
            )
        ]
    )


def test_status_and_reason_vocabulary_is_exact_and_paired():
    assert [status.value for status in V2ComparisonStatus] == [
        "match",
        "mismatch",
        "unresolved",
    ]
    assert {reason.value for reason in V2ComparisonReason} == {
        "state_and_action_agree", "state_differs", "action_differs",
        "state_and_action_differ", "v2_identity_unproven",
        "missing_v3_counterpart", "v2_state_unproven", "v2_action_unproven",
        "v3_without_v2_observation",
    }
    by_status = v2_comparison._REASONS_BY_STATUS
    assert set(by_status) == set(V2ComparisonStatus)
    for status, reasons in by_status.items():
        assert reasons, f"{status.value} has no reasons"
        assert reasons <= set(V2ComparisonReason)
    # Every reason has exactly one home: no reason may appear under two
    # statuses, and none may be missing.
    assert sum(len(reasons) for reasons in by_status.values()) == len(
        V2ComparisonReason
    )
    assert set(_STATUS_OF) == set(V2ComparisonReason)


@pytest.mark.parametrize("reason", list(V2ComparisonReason))
def test_every_reason_has_a_canonical_valid_entry(reason):
    entry = _canonical_entry(reason)

    assert entry.status is _STATUS_OF[reason]
    # Any entry carrying both V3 fields agrees with the immutable
    # candidate-actions source of truth.
    if entry.v3_state is not None:
        assert (
            entry.projected_required_action
            is CANDIDATE_REQUIRED_ACTIONS[entry.v3_state]
        )


def test_issue130_132_incident_shape_is_a_valid_action_mismatch():
    # The mandatory incident fixture: the NO_TRADE row is a valid
    # ACTION_DIFFERS mismatch while the independent TRADE_ELIGIBLE
    # sibling may legitimately match on approve_trade.
    incident = _canonical_entry(V2ComparisonReason.ACTION_DIFFERS)
    assert incident.status is V2ComparisonStatus.MISMATCH
    assert (incident.v2_state, incident.v3_state) == (
        CandidateState.NO_TRADE,
        CandidateState.NO_TRADE,
    )
    assert incident.observed_required_action == "approve_trade"
    assert incident.projected_required_action is CandidateRequiredAction.NONE
    sibling = _canonical_entry(V2ComparisonReason.STATE_AND_ACTION_AGREE)
    assert sibling.status is V2ComparisonStatus.MATCH
    assert sibling.projected_required_action is (
        CandidateRequiredAction.APPROVE_TRADE
    )


@pytest.mark.parametrize("state", list(CandidateState))
def test_only_trade_eligible_may_claim_approve_trade(state):
    # Exhaustive over the whole state table: a paired agreeing entry is
    # valid for every state, and forging approve_trade onto it fails
    # closed everywhere except the one state that projects it.
    projected = CANDIDATE_REQUIRED_ACTIONS[state]
    entry = dataclasses.replace(
        _canonical_entry(V2ComparisonReason.STATE_AND_ACTION_AGREE),
        v2_state=state,
        v3_state=state,
        observed_required_action=projected.value,
        projected_required_action=projected,
    )
    assert entry.status is V2ComparisonStatus.MATCH

    if state is CandidateState.TRADE_ELIGIBLE:
        forged = dataclasses.replace(
            entry, projected_required_action=CandidateRequiredAction.APPROVE_TRADE
        )
        assert forged.status is V2ComparisonStatus.MATCH
    else:
        with pytest.raises(
            ValueError, match="contradicts the V3 state's projected action"
        ):
            dataclasses.replace(
                entry,
                projected_required_action=CandidateRequiredAction.APPROVE_TRADE,
            )


def test_issue130_132_forged_match_fails_closed():
    # Start from the real incident entry (V2 observed approve_trade, V3
    # projects none) and forge a MATCH by swapping only the projected
    # action: the stored v3_state/projected_required_action pair is
    # revalidated against the immutable mapping, so NO_TRADE can never
    # claim approve_trade (#130/#132).
    incident = _canonical_entry(V2ComparisonReason.ACTION_DIFFERS)

    with pytest.raises(
        ValueError,
        match=r"state_and_action_agree contradicts the V3 state's projected",
    ):
        dataclasses.replace(
            incident,
            status=V2ComparisonStatus.MATCH,
            reason=V2ComparisonReason.STATE_AND_ACTION_AGREE,
            projected_required_action=CandidateRequiredAction.APPROVE_TRADE,
        )
    with pytest.raises(
        ValueError, match=r"action_differs contradicts the V3 state's projected"
    ):
        dataclasses.replace(
            incident, projected_required_action=CandidateRequiredAction.APPROVE_TRADE
        )
    # The same source-of-truth check guards V3-only rows, whose forgery
    # involves no observed action at all.
    v3_only = _canonical_entry(V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION)
    with pytest.raises(
        ValueError,
        match=r"v3_without_v2_observation contradicts the V3 state's projected",
    ):
        dataclasses.replace(
            v3_only, projected_required_action=CandidateRequiredAction.APPROVE_TRADE
        )


def test_compared_reasons_must_match_the_stored_evidence():
    # Same status, wrong refinement: the stored evidence says only the
    # states differ, so ACTION_DIFFERS cannot label it.
    state_differs = _canonical_entry(V2ComparisonReason.STATE_DIFFERS)
    with pytest.raises(
        ValueError,
        match=r"does not match the compared evidence \(state_differs does\)",
    ):
        dataclasses.replace(
            state_differs, reason=V2ComparisonReason.ACTION_DIFFERS
        )
    incident = _canonical_entry(V2ComparisonReason.ACTION_DIFFERS)
    agree = _canonical_entry(V2ComparisonReason.STATE_AND_ACTION_AGREE)
    with pytest.raises(
        ValueError,
        match=r"does not match the compared evidence \(action_differs does\)",
    ):
        dataclasses.replace(
            incident,
            status=V2ComparisonStatus.MATCH,
            reason=V2ComparisonReason.STATE_AND_ACTION_AGREE,
        )
    # Forcing the states to disagree moves the expected reason to both.
    with pytest.raises(
        ValueError,
        match=r"does not match the compared evidence "
        r"\(state_and_action_differ does\)",
    ):
        dataclasses.replace(incident, v2_state=CandidateState.REMOTE_UNKNOWN)
    with pytest.raises(ValueError, match="requires a proven observed action"):
        dataclasses.replace(agree, observed_required_action="none ")
    with pytest.raises(ValueError, match="requires a proven observed action"):
        dataclasses.replace(agree, observed_required_action=None)


def test_entry_status_reason_types_and_pairing_fail_closed():
    agree = _canonical_entry(V2ComparisonReason.STATE_AND_ACTION_AGREE)

    with pytest.raises(ValueError, match="status must be a V2ComparisonStatus"):
        dataclasses.replace(agree, status="match")
    with pytest.raises(ValueError, match="reason must be a V2ComparisonReason"):
        dataclasses.replace(agree, reason="state_differs")
    with pytest.raises(
        ValueError, match="'state_and_action_agree' is not a mismatch reason"
    ):
        dataclasses.replace(agree, status=V2ComparisonStatus.MISMATCH)
    with pytest.raises(
        ValueError, match="'state_and_action_agree' is not a unresolved reason"
    ):
        dataclasses.replace(agree, status=V2ComparisonStatus.UNRESOLVED)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("v2_state", "no_trade", "v2_state must be a CandidateState or null"),
        ("v3_state", 1, "v3_state must be a CandidateState or null"),
        ("projected_required_action", "none",
         "projected_required_action must be a CandidateRequiredAction or null"),
        ("observed_required_action", 5,
         "observed_required_action must be a string or null"),
        ("source_ref", " ", "source_ref must be non-empty text"),
        ("candidate_id", " ", "candidate_id must be non-empty text"),
        ("workflow_id", "  ", "workflow_id must be non-empty text"),
        ("candidate_key", "", "candidate_key must be non-empty text"),
    ],
)
def test_entry_field_shapes_fail_closed(field, value, message):
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(
            _canonical_entry(V2ComparisonReason.ACTION_DIFFERS),
            **{field: value},
        )


@pytest.mark.parametrize(
    ("field", "fragment"),
    [
        ("source_ref", "requires a source_ref"),
        ("workflow_id", "requires the shared proven legacy key"),
        ("candidate_id", "requires a V3 counterpart"),
        ("v3_state", "requires the V3 state"),
        ("projected_required_action", "requires the projected action"),
        ("v2_state", "requires the proven V2 state"),
    ],
)
def test_paired_reasons_require_the_shared_evidence(field, fragment):
    # Every compared reason classifies one proven, exactly paired row,
    # so the shared evidence cannot be dropped from it; the message
    # always carries the reason that required the evidence.
    reason = V2ComparisonReason.ACTION_DIFFERS
    with pytest.raises(ValueError, match=f"{reason.value} {fragment}"):
        dataclasses.replace(_canonical_entry(reason), **{field: None})


@pytest.mark.parametrize(
    ("reason", "field", "value", "fragment"),
    [
        (V2ComparisonReason.V2_IDENTITY_UNPROVEN, "candidate_id", "cand-m001",
         "cannot claim a V3 counterpart"),
        (V2ComparisonReason.V2_IDENTITY_UNPROVEN, "v3_state",
         CandidateState.NO_TRADE, "cannot claim a V3 counterpart"),
        (V2ComparisonReason.V2_IDENTITY_UNPROVEN, "workflow_id", "workflow-1",
         "cannot claim a proven legacy key"),
        (V2ComparisonReason.V2_IDENTITY_UNPROVEN, "v2_state",
         CandidateState.NO_TRADE, "never interprets the V2 state"),
        (V2ComparisonReason.MISSING_V3_COUNTERPART, "candidate_id", "cand-m099",
         "cannot claim a V3 counterpart"),
        (V2ComparisonReason.MISSING_V3_COUNTERPART, "projected_required_action",
         CandidateRequiredAction.NONE, "cannot claim a V3 counterpart"),
        (V2ComparisonReason.MISSING_V3_COUNTERPART, "workflow_id", None,
         "requires the proven legacy key"),
        (V2ComparisonReason.V2_STATE_UNPROVEN, "v2_state",
         CandidateState.NO_TRADE, "cannot carry a proven V2 state"),
        (V2ComparisonReason.V2_ACTION_UNPROVEN, "v2_state", None,
         "requires the proven V2 state"),
        (V2ComparisonReason.V2_ACTION_UNPROVEN, "observed_required_action",
         "none", "requires an unproven observed action"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "source_ref", REF + "m007",
         "cannot claim V2 evidence"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "v2_state",
         CandidateState.NO_TRADE, "cannot claim V2 evidence"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "observed_required_action",
         "none", "cannot claim V2 evidence"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "candidate_id", None,
         "requires the V3 identity"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "v3_state", None,
         "requires the V3 evidence"),
        (V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION, "projected_required_action",
         None, "requires the V3 evidence"),
    ],
)
def test_unresolved_reason_evidence_shapes_fail_closed(
    reason, field, value, fragment
):
    with pytest.raises(ValueError, match=f"{reason.value} {fragment}"):
        dataclasses.replace(_canonical_entry(reason), **{field: value})


@pytest.mark.parametrize(
    ("status", "count", "message"),
    [
        ("match", 1, "status must be a V2ComparisonStatus"),
        (V2ComparisonStatus.MATCH, True, "status count must be a non-negative"),
        (V2ComparisonStatus.MATCH, -1, "status count must be a non-negative"),
        (V2ComparisonStatus.MATCH, "1", "status count must be a non-negative"),
    ],
)
def test_status_count_fail_closed(status, count, message):
    with pytest.raises(ValueError, match=message):
        V2ComparisonStatusCount(status=status, count=count)


def test_records_are_frozen_slots_with_tuple_fields():
    result = _full_result()

    for record_type in (
        V2ComparisonEntry,
        V2ComparisonResult,
        V2ComparisonStatusCount,
    ):
        assert record_type.__dataclass_params__.frozen is True
        assert record_type.__slots__ == tuple(
            field.name for field in dataclasses.fields(record_type)
        )
    assert isinstance(result.entries, tuple)
    assert isinstance(result.status_counts, tuple)

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.export_id = "forged"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.entries[0].status = V2ComparisonStatus.MATCH
    with pytest.raises(TypeError):
        result.entries[0] = result.entries[0]


def test_result_accepts_sorted_unique_entries_with_exact_counts():
    result = _full_result()

    assert result.entry_count == len(result.entries) == 9
    # The V3-only row sorts first on its empty source_ref, then lexical
    # source_ref order; candidate_id never reorders within a source_ref.
    assert tuple(entry.source_ref for entry in result.entries) == (
        None,
        REF + "bad",
        REF + "m001",
        REF + "m002",
        REF + "m003",
        REF + "m004",
        REF + "m005",
        REF + "m006",
        REF + "m099",
    )
    assert result.entries[0].candidate_id == "cand-m007"
    assert tuple(count.status for count in result.status_counts) == tuple(
        V2ComparisonStatus
    )
    assert _counts(result) == {
        V2ComparisonStatus.MATCH: 1,
        V2ComparisonStatus.MISMATCH: 3,
        V2ComparisonStatus.UNRESOLVED: 5,
    }
    assert sum(_counts(result).values()) == result.entry_count

    # Absent statuses stay explicit zero buckets; empty is valid.
    single = _result([_canonical_entry(V2ComparisonReason.ACTION_DIFFERS)])
    assert _counts(single) == {
        V2ComparisonStatus.MATCH: 0,
        V2ComparisonStatus.MISMATCH: 1,
        V2ComparisonStatus.UNRESOLVED: 0,
    }
    empty = _result([])
    assert empty.entries == ()
    assert empty.entry_count == 0
    assert _counts(empty) == {
        V2ComparisonStatus.MATCH: 0,
        V2ComparisonStatus.MISMATCH: 0,
        V2ComparisonStatus.UNRESOLVED: 0,
    }


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("export_id", " ", "export_id must be non-empty text"),
        ("export_id", None, "export_id must be non-empty text"),
        ("payload_sha256", PAYLOAD_SHA256.upper(),
         "payload_sha256 must be a lowercase SHA-256 hex digest"),
        ("payload_sha256", "d" * 63, "payload_sha256 must be a lowercase"),
        ("exported_at", datetime(2026, 9, 5, 3, 0),
         "exported_at must be a timezone-aware datetime"),
        ("exported_at", "2026-09-05T03:00:00Z",
         "exported_at must be a timezone-aware datetime"),
        ("exported_at", EXPORTED_AT.astimezone(timezone(timedelta(hours=2))),
         "exported_at must be a UTC-aware datetime"),
    ],
)
def test_result_provenance_fail_closed(field, value, message):
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(_full_result(), **{field: value})


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("entries", [], "entries must be a tuple of V2ComparisonEntry"),
        ("entries", ("entry",), "entries must be a tuple of V2ComparisonEntry"),
        ("entry_count", 99, "entry_count must match the entries"),
        ("entry_count", True, "entry_count must be a non-negative integer"),
        ("entry_count", -1, "entry_count must be a non-negative integer"),
        ("status_counts", [], "status_counts must be a tuple of "
         "V2ComparisonStatusCount"),
        ("status_counts", ("count",), "status_counts must be a tuple of "
         "V2ComparisonStatusCount"),
        ("status_counts", lambda result: result.status_counts[:2],
         "status_counts must be exhaustive in V2ComparisonStatus order"),
        ("status_counts", lambda result: tuple(reversed(result.status_counts)),
         "status_counts must be exhaustive in V2ComparisonStatus order"),
    ],
)
def test_result_container_shapes_fail_closed(field, value, message):
    result = _full_result()
    if callable(value):
        value = value(result)
    with pytest.raises(ValueError, match=message):
        dataclasses.replace(result, **{field: value})


def test_result_rejects_redistributed_counts():
    result = _full_result()
    # Totals still sum to entry_count, but the buckets no longer match.
    redistributed = (
        V2ComparisonStatusCount(status=V2ComparisonStatus.MATCH, count=2),
        V2ComparisonStatusCount(status=V2ComparisonStatus.MISMATCH, count=2),
        V2ComparisonStatusCount(status=V2ComparisonStatus.UNRESOLVED, count=5),
    )
    assert sum(count.count for count in redistributed) == result.entry_count

    with pytest.raises(ValueError, match="status_counts must exactly match"):
        dataclasses.replace(result, status_counts=redistributed)


def test_result_rejects_unsorted_and_duplicate_attributions():
    result = _full_result()
    entries = result.entries

    with pytest.raises(
        ValueError, match=r"entries must be sorted by \(source_ref, candidate_id\)"
    ):
        dataclasses.replace(result, entries=tuple(reversed(entries)))
    swapped = list(entries)
    swapped[1], swapped[2] = swapped[2], swapped[1]
    with pytest.raises(
        ValueError, match=r"entries must be sorted by \(source_ref, candidate_id\)"
    ):
        dataclasses.replace(result, entries=tuple(swapped))
    # entries[1] is the identity-unproven row: it carries a source_ref
    # but no candidate_id, so duplicating it trips source_ref uniqueness
    # alone. Re-attributing one paired row's candidate_id onto another
    # paired row is a valid entry shape and trips the candidate_id
    # uniqueness alone.
    with pytest.raises(ValueError, match="entries must have unique source_ref"):
        dataclasses.replace(
            result, entries=(entries[1], entries[1]), entry_count=2
        )
    with pytest.raises(ValueError, match="entries must have unique candidate_id"):
        dataclasses.replace(
            result,
            entries=(
                entries[2],
                dataclasses.replace(
                    entries[3], candidate_id=entries[2].candidate_id
                ),
            ),
            entry_count=2,
        )


def test_contracts_expose_no_singular_workflow_decision_surface():
    result = _full_result()

    assert [field.name for field in dataclasses.fields(result)] == [
        "export_id",
        "exported_at",
        "payload_sha256",
        "entries",
        "entry_count",
        "status_counts",
    ]
    assert [field.name for field in dataclasses.fields(result.entries[0])] == [
        "status",
        "reason",
        "source_ref",
        "candidate_id",
        "workflow_id",
        "candidate_key",
        "v2_state",
        "v3_state",
        "observed_required_action",
        "projected_required_action",
    ]
    for record in (result, result.entries[0], result.status_counts[0]):
        for forbidden in (
            "required_action",
            "pending_action",
            "stage",
            "decision",
            "selector",
        ):
            assert not hasattr(record, forbidden)


def test_module_and_package_expose_no_engine_surface():
    assert set(trader.compat.__all__) == {
        "V2_CANDIDATE_EXPORT_SCHEMA",
        "V2CandidateExport",
        "V2CandidateObservation",
        "V2ComparisonEntry",
        "V2ComparisonReason",
        "V2ComparisonResult",
        "V2ComparisonStatus",
        "V2ComparisonStatusCount",
        "parse_v2_candidate_export",
    }
    defined = {
        name
        for name, value in vars(v2_comparison).items()
        if not name.startswith("_")
        and getattr(value, "__module__", None) == "trader.compat.v2_comparison"
    }
    assert defined == {
        "V2ComparisonStatus",
        "V2ComparisonReason",
        "V2ComparisonEntry",
        "V2ComparisonStatusCount",
        "V2ComparisonResult",
    }
    # The b2 engine name is reserved and must not appear in any form.
    assert not hasattr(v2_comparison, "compare_v2_export_with_candidates")
    assert not hasattr(trader.compat, "compare_v2_export_with_candidates")


COMPARISON_MODULE = Path("trader", "compat", "v2_comparison.py")
EXPECTED_TRADER_IMPORTS = frozenset(
    {
        "trader.domain.candidate",
        "trader.domain.candidate_actions",
        "trader.persistence.serialization",
    }
)
EXPECTED_STDLIB_IMPORTS = frozenset(
    {"__future__", "dataclasses", "datetime", "enum"}
)


def test_module_imports_exactly_the_allowed_modules():
    # No engine dependencies sneak in ahead of b2: no V2CandidateExport,
    # no legacy proof module, no Candidate aggregate import — and no V2
    # production module anywhere. The module uses absolute imports only.
    path = Path(__file__).resolve().parents[1] / COMPARISON_MODULE
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module)
    trader_imports = {name for name in names if name.startswith("trader")}

    assert trader_imports == EXPECTED_TRADER_IMPORTS
    assert names - trader_imports == EXPECTED_STDLIB_IMPORTS
