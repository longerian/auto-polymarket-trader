"""V3-01E2b: comparison contracts + deterministic engine (trader/compat).

Coverage for the frozen contract half (V3-01E2b1): the typed
status/reason vocabulary and its exhaustive pairing, one valid
canonical entry per reason (including the mandatory #130/#132 incident
shape), fail-closed direct construction for every field/type/evidence
forgery — with the stored ``v3_state``/``projected_required_action``
pair revalidated against the immutable candidate-actions mapping for
every ``CandidateState``, so only ``TRADE_ELIGIBLE`` can ever claim
``approve_trade`` — exact export provenance, deterministic
``(source_ref, candidate_id)`` ordering, unique attributions, exact
``entry_count``, exhaustive zero-inclusive ordered counts, frozen/slots
records, no singular workflow decision surface, and the exact AST
import boundary.

Coverage for the engine half (V3-01E2b2,
``compare_v2_export_with_candidates``): the #130/#132 incident run
through real records and candidates, exhaustive per-state agreement and
state/action/both mismatch classification, unresolved variants
(unproven V2 identity/state/action, missing V3 counterpart, V3 without
V2 observation) with the fixed precedence, proven-exact pairing that
never trims or falls back, input type/duplicate rejection, single
materialization and permutation determinism, provenance bound to the
exact export bytes through the E1 parser, input immutability, projector
reuse, the AST import boundary, and the observation-only
no-construction contract: neither the comparator nor the shared legacy
proof path it reuses ever constructs a ``Candidate``/``CandidateIdentity``
(AST and runtime evidence). The comparison performs no database
read/write, routing, or authority change; repository import wiring
stays pending.
"""

import ast
import dataclasses
import hashlib
import itertools
import json
from datetime import UTC, datetime, timedelta, timezone
from inspect import Parameter, signature
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.compat
import trader.compat.v2_comparison as v2_comparison
from trader.compat import (
    V2_CANDIDATE_EXPORT_SCHEMA,
    V2CandidateExport,
    V2CandidateObservation,
    V2ComparisonEntry,
    V2ComparisonReason,
    V2ComparisonResult,
    V2ComparisonStatus,
    V2ComparisonStatusCount,
    compare_v2_export_with_candidates,
    parse_v2_candidate_export,
)
from trader.domain.candidate import (
    Candidate,
    CandidateIdentity,
    CandidateState,
    TerminalReason,
)
from trader.domain.candidate_actions import (
    CANDIDATE_REQUIRED_ACTIONS,
    CandidateRequiredAction,
    project_candidate_required_action,
)
from trader.persistence.legacy_import import (
    LegacyCandidateExport,
    legacy_identity_problem,
    legacy_record_json,
    legacy_semantic_fingerprint,
    legacy_state_problem,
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

    Each shape is exactly the evidence the V3-01E2b2 classifier emits
    for that reason: paired rows carry the shared legacy key and both
    sides' typed claims, the #130/#132 incident row keeps the raw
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


def test_module_and_package_expose_the_engine_surface():
    assert set(trader.compat.__all__) == {
        "V2_CANDIDATE_EXPORT_SCHEMA",
        "V2CandidateExport",
        "V2CandidateObservation",
        "V2ComparisonEntry",
        "V2ComparisonReason",
        "V2ComparisonResult",
        "V2ComparisonStatus",
        "V2ComparisonStatusCount",
        "compare_v2_export_with_candidates",
        "parse_v2_candidate_export",
    }
    defined = {
        name
        for name, value in vars(v2_comparison).items()
        if not name.startswith("_")
        and getattr(value, "__module__", None) == "trader.compat.v2_comparison"
    }
    # The b2 engine is the one new public name over the b1 contracts —
    # exactly one comparison entry point, no auxiliary helpers exported.
    assert defined == {
        "V2ComparisonStatus",
        "V2ComparisonReason",
        "V2ComparisonEntry",
        "V2ComparisonStatusCount",
        "V2ComparisonResult",
        "compare_v2_export_with_candidates",
    }
    assert (
        trader.compat.compare_v2_export_with_candidates
        is v2_comparison.compare_v2_export_with_candidates
    )


COMPARISON_MODULE = Path("trader", "compat", "v2_comparison.py")
EXPECTED_TRADER_IMPORTS = frozenset(
    {
        "trader.compat.v2_export",
        "trader.domain.candidate",
        "trader.domain.candidate_actions",
        "trader.persistence.legacy_import",
        "trader.persistence.serialization",
    }
)
EXPECTED_STDLIB_IMPORTS = frozenset(
    {"__future__", "collections.abc", "dataclasses", "datetime", "enum"}
)


def test_module_imports_exactly_the_allowed_modules():
    # The engine adds only its exact inputs: the parsed export DTO, the
    # Candidate aggregate type (never a constructor call), the reused
    # projector, and the shared legacy proof SSOT — and no V2 production
    # module anywhere. The module uses absolute imports only.
    path = Path(__file__).resolve().parents[1] / COMPARISON_MODULE
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = _imported_modules("trader.compat.v2_comparison", tree)
    trader_imports = {name for name in names if name.startswith("trader")}

    assert trader_imports == EXPECTED_TRADER_IMPORTS
    assert names - trader_imports == EXPECTED_STDLIB_IMPORTS


def _imported_modules(package: str, tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _absolute_from_target(package, node)
            if target is not None:
                names.add(target)
    return names


def _absolute_from_target(package: str, node: ast.ImportFrom) -> str | None:
    """Resolve an ast.ImportFrom to its absolute dotted module path."""

    module = node.module or ""
    if not node.level:
        return module or None
    parts = package.split(".") if package else []
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, module]) if module else ".".join(parts)


# --- V3-01E2b2: the deterministic comparison engine -----------------------
#
# The engine tests build real legacy export rows and real Candidates and
# classify them through compare_v2_export_with_candidates; the b1
# canonical-entry matrices above already cover direct construction, so
# nothing here repeats them.

NOW = datetime(2026, 9, 5, 1, 0, tzinfo=UTC)
LATER = datetime(2026, 9, 5, 2, 30, tzinfo=UTC)
SHA_A = "a" * 64


def _state_extras(state: object) -> dict:
    """Terminal/strategy/approval fields that prove ``state``.

    Mirrors the cross-field snapshot rules a real exportable row (and a
    constructible ``Candidate``) satisfies for each state; an unprovable
    state value carries no extras because its record can never prove a
    snapshot anyway.
    """
    if not isinstance(state, CandidateState):
        return {
            "terminal_reason": None,
            "strategy_id": None,
            "approval_fingerprint": None,
        }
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
    return {
        "terminal_reason": terminal_reason,
        "strategy_id": strategy_id,
        "approval_fingerprint": approval_fingerprint,
    }


def _legacy_record(**overrides) -> LegacyCandidateExport:
    state = overrides.get("state", CandidateState.NO_TRADE)
    values = {
        "source_ref": REF + "m001",
        "source_hash": "b" * 64,
        "workflow_id": "workflow-1",
        "candidate_key": "m001",
        "market_id": "market-1",
        "event_id": "event-1",
        "state": state,
        "version": 3,
        "created_at": NOW,
        "updated_at": LATER,
        "snapshot_hash": "0" * 64,
        **_state_extras(state),
    }
    values.update(overrides)
    draft = LegacyCandidateExport(**values)
    return dataclasses.replace(
        draft, snapshot_hash=legacy_semantic_fingerprint(draft)
    )


def _observation(
    record: LegacyCandidateExport, observed="none"
) -> V2CandidateObservation:
    return V2CandidateObservation(legacy=record, observed_required_action=observed)


def _export(records=(), export_id="export-1") -> V2CandidateExport:
    return V2CandidateExport(
        schema=V2_CANDIDATE_EXPORT_SCHEMA,
        export_id=export_id,
        exported_at=EXPORTED_AT,
        records=tuple(records),
        payload_sha256=PAYLOAD_SHA256,
    )


def _identity(
    candidate_key: str,
    *,
    workflow_id: str = "workflow-1",
    candidate_id: str | None = None,
) -> CandidateIdentity:
    return CandidateIdentity(
        candidate_id=candidate_id or f"cand-{candidate_key}",
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
    )


def _candidate(
    state: CandidateState,
    *,
    candidate_key: str = "m001",
    workflow_id: str = "workflow-1",
    candidate_id: str | None = None,
    version: int = 4,
) -> Candidate:
    return Candidate(
        identity=_identity(
            candidate_key, workflow_id=workflow_id, candidate_id=candidate_id
        ),
        state=state,
        version=version,
        created_at=NOW,
        updated_at=LATER,
        **_state_extras(state),
    )


def _record_for(candidate: Candidate, observed, **overrides):
    values = {
        "workflow_id": candidate.identity.workflow_id,
        "candidate_key": candidate.identity.candidate_key,
        "state": candidate.state,
        "source_ref": REF + candidate.identity.candidate_key,
    }
    values.update(overrides)
    return _observation(_legacy_record(**values), observed)


def _by_source_ref(result: V2ComparisonResult):
    return {entry.source_ref: entry for entry in result.entries}


def _v2_entry(result: V2ComparisonResult):
    # The single V2-attributed entry of a one-record result; V3-only
    # entries sort first (empty source_ref), so index 0 is not it.
    return next(entry for entry in result.entries if entry.source_ref is not None)


class _CountingIterable:
    def __init__(self, items):
        self._items = tuple(items)
        self.iter_calls = 0

    def __iter__(self):
        self.iter_calls += 1
        return iter(self._items)


def _single_v2_result(candidate: Candidate, observed, **overrides):
    """Compare one m001-paired record with its one candidate.

    The record mirrors the candidate's own workflow/key/state (plus any
    overrides), so the result's single V2-attributed entry is the
    classification under test; only an unproven-identity override also
    leaves the candidate its own V3-only entry.
    """
    result = compare_v2_export_with_candidates(
        _export([_record_for(candidate, observed, **overrides)]), [candidate]
    )
    return _v2_entry(result)


def test_issue130_132_no_trade_observed_approve_trade_is_action_mismatch():
    # The mandatory incident shape: V2 advertised approve_trade for a
    # terminal NO_TRADE candidate while the independent V3 NO_TRADE
    # candidate projects none. That is a valid action difference, so it
    # is an ACTION_DIFFERS mismatch — never a match, never unresolved —
    # and the TRADE_ELIGIBLE sibling observed approve_trade may match.
    no_trade = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    eligible = _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002")
    result = compare_v2_export_with_candidates(
        _export(
            [
                _record_for(no_trade, "approve_trade"),
                _record_for(eligible, "approve_trade"),
            ]
        ),
        [no_trade, eligible],
    )

    assert result.entry_count == 2
    entries = _by_source_ref(result)
    incident = entries[REF + "m001"]
    assert incident.status is V2ComparisonStatus.MISMATCH
    assert incident.reason is V2ComparisonReason.ACTION_DIFFERS
    assert incident.v2_state is CandidateState.NO_TRADE
    assert incident.v3_state is CandidateState.NO_TRADE
    assert incident.observed_required_action == "approve_trade"
    assert incident.projected_required_action is CandidateRequiredAction.NONE
    assert incident.candidate_id == "cand-m001"
    assert (incident.workflow_id, incident.candidate_key) == ("workflow-1", "m001")

    sibling = entries[REF + "m002"]
    assert sibling.status is V2ComparisonStatus.MATCH
    assert sibling.reason is V2ComparisonReason.STATE_AND_ACTION_AGREE
    assert sibling.projected_required_action is CandidateRequiredAction.APPROVE_TRADE

    assert _counts(result) == {
        V2ComparisonStatus.MATCH: 1,
        V2ComparisonStatus.MISMATCH: 1,
        V2ComparisonStatus.UNRESOLVED: 0,
    }


@pytest.mark.parametrize("state", list(CandidateState))
def test_every_state_matches_when_v2_observed_the_projection(state):
    candidate = _candidate(state)
    observed = project_candidate_required_action(candidate).value

    entry = _single_v2_result(candidate, observed)

    assert entry.status is V2ComparisonStatus.MATCH
    assert entry.reason is V2ComparisonReason.STATE_AND_ACTION_AGREE
    assert entry.v2_state is state


@pytest.mark.parametrize("state", list(CandidateState))
def test_action_mismatch_for_every_state(state):
    candidate = _candidate(state)
    projected = project_candidate_required_action(candidate)
    wrong = next(
        action for action in CandidateRequiredAction if action is not projected
    )

    entry = _single_v2_result(candidate, wrong.value)

    assert entry.status is V2ComparisonStatus.MISMATCH
    assert entry.reason is V2ComparisonReason.ACTION_DIFFERS
    assert entry.v2_state is state


@pytest.mark.parametrize("state", list(CandidateState))
def test_state_mismatch_for_every_state(state):
    # V2 observed a different state but exactly the action the V3
    # candidate projects: a valid state-only difference.
    candidate = _candidate(state)
    other = next(item for item in CandidateState if item is not state)

    entry = _single_v2_result(
        candidate, project_candidate_required_action(candidate).value, state=other
    )

    assert entry.status is V2ComparisonStatus.MISMATCH
    assert entry.reason is V2ComparisonReason.STATE_DIFFERS
    assert entry.v2_state is other


def test_state_and_action_mismatch_together():
    # The reverse incident shape: V2 claims TRADE_ELIGIBLE + approve_trade
    # while the independent V3 candidate is a terminal NO_TRADE (none).
    entry = _single_v2_result(
        _candidate(CandidateState.NO_TRADE),
        "approve_trade",
        state=CandidateState.TRADE_ELIGIBLE,
    )

    assert entry.status is V2ComparisonStatus.MISMATCH
    assert entry.reason is V2ComparisonReason.STATE_AND_ACTION_DIFFER


@pytest.mark.parametrize(
    ("overrides", "reason", "identity_problem", "state_problem"),
    [
        # Every corrupted identity coordinate — including the full
        # market_id/event_id proof, not just the pairing key — fails
        # identity first; the record never pairs.
        ({"workflow_id": None}, "v2_identity_unproven", "invalid_identity", None),
        ({"workflow_id": "  "}, "v2_identity_unproven", "invalid_identity", None),
        ({"workflow_id": 7}, "v2_identity_unproven", "invalid_identity", None),
        ({"candidate_key": None}, "v2_identity_unproven", "invalid_identity", None),
        ({"candidate_key": ""}, "v2_identity_unproven", "invalid_identity", None),
        ({"market_id": None}, "v2_identity_unproven", "invalid_identity", None),
        ({"market_id": "  "}, "v2_identity_unproven", "invalid_identity", None),
        ({"event_id": 7}, "v2_identity_unproven", "invalid_identity", None),
        # E2's review-invalid records: each pairs with the candidate and
        # superficially agrees, and each stays unresolved because the
        # shared legacy proof — exactly what the repository import
        # applies — rejects it, never because a Candidate was built.
        (
            {"state": "corrupted_state"},
            "v2_state_unproven",
            None,
            "invalid_state_proof",
        ),
        ({"state": None}, "v2_state_unproven", None, "invalid_state_proof"),
        ({"state": ["no_trade"]}, "v2_state_unproven", None, "invalid_state_proof"),
        (
            {"terminal_reason": None},
            "v2_state_unproven",
            None,
            "invalid_state_proof",
        ),
        ({"version": True}, "v2_state_unproven", None, "invalid_state_proof"),
        (
            {"updated_at": NOW - timedelta(seconds=1)},
            "v2_state_unproven",
            None,
            "invalid_state_proof",
        ),
    ],
)
def test_unproven_v2_evidence_is_unresolved_through_the_shared_proof(
    overrides, reason, identity_problem, state_problem
):
    record = _legacy_record(**overrides)
    assert legacy_identity_problem(record) == identity_problem
    # The state proof no longer depends on identity at all: an
    # identity-unproven record with a provable snapshot proves state.
    assert legacy_state_problem(record) == state_problem

    entry = _single_v2_result(_candidate(CandidateState.NO_TRADE), "none", **overrides)

    assert entry.status is V2ComparisonStatus.UNRESOLVED
    assert entry.reason.value == reason
    assert entry.source_ref == REF + "m001"
    if reason == "v2_identity_unproven":
        # Unproven identity never pairs; the candidate gets its own
        # V3-without-observation entry, so both entries are unresolved.
        assert entry.candidate_id is None
    else:
        assert entry.candidate_id == "cand-m001"


@pytest.mark.parametrize("observed", [None, "", "made-up/action v9", "approve_trade "])
def test_unproven_observed_action_is_unresolved(observed):
    entry = _single_v2_result(_candidate(CandidateState.NO_TRADE), observed)

    assert entry.status is V2ComparisonStatus.UNRESOLVED
    assert entry.reason is V2ComparisonReason.V2_ACTION_UNPROVEN
    assert entry.observed_required_action == observed
    assert entry.v2_state is CandidateState.NO_TRADE
    assert entry.v3_state is CandidateState.NO_TRADE
    assert entry.projected_required_action is CandidateRequiredAction.NONE


def test_unproven_identity_never_interprets_state_or_pairs():
    # Even a typed state stays uninterpreted once identity fails: the
    # record keeps only its raw observed action and source_ref.
    entry = _single_v2_result(
        _candidate(CandidateState.NO_TRADE), "approve_trade", workflow_id=None
    )

    assert entry.reason is V2ComparisonReason.V2_IDENTITY_UNPROVEN
    assert entry.v2_state is None
    assert entry.v3_state is None
    assert entry.projected_required_action is None
    assert entry.observed_required_action == "approve_trade"


def test_missing_v3_counterpart_is_unresolved_but_keeps_proven_evidence():
    record = _observation(_legacy_record(candidate_key="m099"), "none")

    result = compare_v2_export_with_candidates(
        _export([record]), [_candidate(CandidateState.NO_TRADE, candidate_key="m001")]
    )

    entry = _v2_entry(result)
    assert entry.status is V2ComparisonStatus.UNRESOLVED
    assert entry.reason is V2ComparisonReason.MISSING_V3_COUNTERPART
    assert (entry.workflow_id, entry.candidate_key) == ("workflow-1", "m099")
    assert entry.v2_state is CandidateState.NO_TRADE
    assert entry.v3_state is None


def test_v3_candidate_without_v2_observation_is_unresolved():
    observed_candidate = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    unobserved = _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002")

    result = compare_v2_export_with_candidates(
        _export([_record_for(observed_candidate, "none")]),
        [observed_candidate, unobserved],
    )

    entry = next(
        entry for entry in result.entries if entry.candidate_id == "cand-m002"
    )
    assert entry.status is V2ComparisonStatus.UNRESOLVED
    assert entry.reason is V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION
    assert entry.source_ref is None
    assert entry.observed_required_action is None
    assert entry.v2_state is None
    assert entry.v3_state is CandidateState.TRADE_ELIGIBLE
    assert entry.projected_required_action is CandidateRequiredAction.APPROVE_TRADE
    assert _counts(result)[V2ComparisonStatus.UNRESOLVED] == 1


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        # Counterpart existence precedes state/action proof.
        (
            {"candidate_key": "m099", "state": "corrupted_state"},
            "missing_v3_counterpart",
        ),
        # Identity proof precedes state proof, including its full
        # market_id/event_id coordinates — not just the pairing key.
        (
            {"market_id": None, "state": "corrupted_state"},
            "v2_identity_unproven",
        ),
        # State proof precedes action proof.
        ({"state": "corrupted_state"}, "v2_state_unproven"),
    ],
)
def test_precedence_is_deterministic(overrides, expected):
    entry = _single_v2_result(
        _candidate(CandidateState.NO_TRADE), "made-up/action v9", **overrides
    )

    assert entry.reason.value == expected


@pytest.mark.parametrize(
    "overrides", [{"workflow_id": " workflow-1"}, {"candidate_key": "m001 "}]
)
def test_pairing_is_exact_and_never_trims(overrides):
    # Proven-but-unequal identity must not be repaired into a pair.
    record = _observation(_legacy_record(**overrides), "none")

    result = compare_v2_export_with_candidates(
        _export([record]), [_candidate(CandidateState.NO_TRADE)]
    )

    entry = _v2_entry(result)
    assert entry.reason is V2ComparisonReason.MISSING_V3_COUNTERPART
    if "workflow_id" in overrides:
        assert entry.workflow_id == " workflow-1"
    else:
        assert entry.candidate_key == "m001 "


@pytest.mark.parametrize(
    "export", ["export", None, 42, V2CandidateObservation]
)
def test_wrong_export_type_fails_closed(export):
    with pytest.raises(
        TypeError, match="requires a trader.compat V2CandidateExport"
    ):
        compare_v2_export_with_candidates(export, [])


@pytest.mark.parametrize("candidates", ["m001", b"m001", 42, None])
def test_non_iterable_or_text_candidates_fail_closed(candidates):
    with pytest.raises(TypeError, match="requires an iterable of"):
        compare_v2_export_with_candidates(_export(), candidates)


@pytest.mark.parametrize(
    "items",
    [
        ("m001",),
        (SimpleNamespace(state=CandidateState.NO_TRADE),),
        (_candidate(CandidateState.NO_TRADE), 42),
    ],
)
def test_non_candidate_items_fail_closed(items):
    with pytest.raises(TypeError, match="requires trader.domain Candidate items"):
        compare_v2_export_with_candidates(_export(), items)


def test_duplicate_candidate_id_fails_closed():
    first = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    second = _candidate(
        CandidateState.TRADE_ELIGIBLE,
        candidate_key="m002",
        candidate_id="cand-m001",
    )

    with pytest.raises(ValueError, match="duplicate candidate_id"):
        compare_v2_export_with_candidates(_export(), [first, second])


def test_duplicate_exact_legacy_key_fails_closed():
    first = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    second = _candidate(
        CandidateState.TRADE_ELIGIBLE,
        candidate_key="m001",
        candidate_id="cand-other",
    )

    with pytest.raises(
        ValueError, match=r"duplicate exact \(workflow_id, candidate_key\)"
    ):
        compare_v2_export_with_candidates(_export(), [first, second])


def test_near_duplicate_keys_are_distinct_exact_identities():
    # Only exact-equal keys are duplicates; a whitespace difference is a
    # distinct lineage, never trimmed into one.
    exact = _candidate(CandidateState.NO_TRADE, candidate_key="m001")
    near = _candidate(
        CandidateState.TRADE_ELIGIBLE, candidate_key=" m001", candidate_id="cand-near"
    )
    record = _observation(_legacy_record(), "none")

    result = compare_v2_export_with_candidates(_export([record]), [exact, near])

    assert result.entry_count == 2
    assert _by_source_ref(result)[REF + "m001"].reason is (
        V2ComparisonReason.STATE_AND_ACTION_AGREE
    )
    assert [entry for entry in result.entries if entry.source_ref is None][
        0
    ].reason is V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION


def test_candidate_iterable_is_materialized_exactly_once():
    source = _CountingIterable(
        [
            _candidate(CandidateState.NO_TRADE, candidate_key="m002"),
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m001"),
        ]
    )

    result = compare_v2_export_with_candidates(_export(), source)

    assert source.iter_calls == 1
    assert result.entry_count == 2


def test_single_pass_generator_input_is_supported():
    def generate():
        yield _candidate(CandidateState.NO_TRADE, candidate_key="m001")
        yield _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002")

    result = compare_v2_export_with_candidates(_export(), generate())

    assert tuple(entry.candidate_key for entry in result.entries) == (
        "m001",
        "m002",
    )


def test_deterministic_across_input_permutations_and_repeated_calls():
    records = [
        _record_for(
            _candidate(CandidateState.NO_TRADE, candidate_key="m001"), "none"
        ),
        _record_for(
            _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
            "approve_trade",
        ),
        _observation(
            _legacy_record(source_ref=REF + "m099", candidate_key="m099"),
            "none",
        ),
    ]
    candidates = [
        _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        _candidate(CandidateState.T24_FINALIZED, candidate_key="m003"),
    ]
    reference = compare_v2_export_with_candidates(_export(records), candidates)

    for permutation in itertools.permutations(candidates):
        assert (
            compare_v2_export_with_candidates(_export(records), permutation)
            == reference
        )
    assert compare_v2_export_with_candidates(_export(records), candidates) == reference
    # V3-only entries sort first (empty source_ref), then source_ref order.
    assert tuple(entry.source_ref for entry in reference.entries) == (
        None,
        REF + "m001",
        REF + "m002",
        REF + "m099",
    )
    assert reference.entries[0].candidate_id == "cand-m003"


def test_empty_export_and_empty_candidates_are_valid_zero_counts():
    result = compare_v2_export_with_candidates(_export(), [])

    assert result.entries == ()
    assert result.entry_count == 0
    assert tuple(count.status for count in result.status_counts) == tuple(
        V2ComparisonStatus
    )
    assert _counts(result) == {
        V2ComparisonStatus.MATCH: 0,
        V2ComparisonStatus.MISMATCH: 0,
        V2ComparisonStatus.UNRESOLVED: 0,
    }


def test_counts_are_exhaustive_zero_inclusive_and_total_the_entries():
    result = compare_v2_export_with_candidates(
        _export([_record_for(_candidate(CandidateState.NO_TRADE), "approve_trade")]),
        [
            _candidate(CandidateState.NO_TRADE),
            _candidate(CandidateState.T2_RESEARCH_PENDING, candidate_key="m002"),
        ],
    )

    assert result.entry_count == len(result.entries) == 2
    assert _counts(result) == {
        V2ComparisonStatus.MATCH: 0,
        V2ComparisonStatus.MISMATCH: 1,
        V2ComparisonStatus.UNRESOLVED: 1,
    }
    assert sum(_counts(result).values()) == result.entry_count


def test_comparison_binds_evidence_to_the_exact_export_bytes():
    record = _legacy_record()
    document = {
        "$schema": V2_CANDIDATE_EXPORT_SCHEMA,
        "export_id": "export-bytes",
        "exported_at": "2026-09-05T03:00:00Z",
        "records": [
            {
                "legacy": json.loads(legacy_record_json(record)),
                "observed_required_action": "none",
            }
        ],
    }
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    parsed = parse_v2_candidate_export(
        payload, hashlib.sha256(payload).hexdigest()
    )

    result = compare_v2_export_with_candidates(
        parsed, [_candidate(CandidateState.NO_TRADE)]
    )

    assert result.export_id == "export-bytes"
    assert result.exported_at == EXPORTED_AT
    assert result.payload_sha256 == parsed.payload_sha256
    assert result.payload_sha256 == hashlib.sha256(payload).hexdigest()
    assert result.entries[0].status is V2ComparisonStatus.MATCH


def test_comparer_never_mutates_its_inputs():
    records = [
        _record_for(_candidate(CandidateState.NO_TRADE), "approve_trade"),
        _observation(
            _legacy_record(
                source_ref=REF + "m002",
                candidate_key="m002",
                state="corrupted_state",
            ),
            None,
        ),
    ]
    candidates = [
        _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
    ]
    export = _export(records)
    records_before = tuple(
        (observation.legacy, observation.observed_required_action)
        for observation in export.records
    )
    candidates_before = tuple(candidates)

    result = compare_v2_export_with_candidates(export, candidates)

    assert export.export_id == "export-1"
    assert tuple(
        (observation.legacy, observation.observed_required_action)
        for observation in export.records
    ) == records_before
    assert tuple(candidates) == candidates_before
    assert result.entry_count == 2


def test_comparison_exposes_no_singular_workflow_decision_surface():
    result = compare_v2_export_with_candidates(_export(), [])

    for forbidden in (
        "required_action",
        "pending_action",
        "stage",
        "decision",
        "selector",
    ):
        assert not hasattr(result, forbidden)

    parameters = signature(compare_v2_export_with_candidates).parameters
    assert list(parameters) == ["export", "candidates"]
    assert all(
        parameters[name].kind
        in {Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD}
        for name in parameters
    )


def test_required_action_truth_reuses_the_candidate_projector():
    assert (
        v2_comparison.project_candidate_required_action
        is project_candidate_required_action
    )


# The observation-only contract (#143 V3-01E2) reaches through the whole
# transitive proof path: neither the comparator module nor the shared
# legacy proof module may even name an aggregate constructor in call
# position, directly or through a classmethod such as Candidate.discovered.
LEGACY_IMPORT_MODULE = Path("trader", "persistence", "legacy_import.py")
AGGREGATE_CONSTRUCTOR_NAMES = frozenset({"Candidate", "CandidateIdentity"})


def _dotted_name(node: ast.expr) -> str:
    """Best-effort dotted call target (``a.b.c(...)`` -> ``a.b.c``)."""

    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "<expr>")
    return ".".join(reversed(parts))


def test_comparison_and_legacy_proof_never_construct_a_candidate():
    root = Path(__file__).resolve().parents[1]
    for relative in (COMPARISON_MODULE, LEGACY_IMPORT_MODULE):
        path = root / relative
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        calls = [
            _dotted_name(node.func)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
        ]
        offenders = [
            name
            for name in calls
            if AGGREGATE_CONSTRUCTOR_NAMES.intersection(name.split("."))
        ]
        assert offenders == [], f"{relative} constructs a Candidate aggregate"


def test_comparison_classifies_without_constructing_any_candidate(
    monkeypatch,
):
    # Runtime complement of the AST contract: with the aggregate
    # constructors replaced by fail-loud spies, one comparison covering
    # every status and every reason — including the review-invalid
    # shapes — completes without a single construction. The comparison
    # observes evidence; it never builds a Candidate to prove anything.
    candidates = [
        _candidate(CandidateState.NO_TRADE, candidate_key="m001"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m002"),
        _candidate(CandidateState.NO_TRADE, candidate_key="m003"),
        _candidate(CandidateState.NO_TRADE, candidate_key="m004"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m005"),
        _candidate(CandidateState.TRADE_ELIGIBLE, candidate_key="m006"),
        _candidate(CandidateState.T24_FINALIZED, candidate_key="m007"),
    ]
    records = [
        _record_for(candidates[0], "none"),
        _record_for(candidates[1], "none"),
        _observation(
            _legacy_record(
                workflow_id=None, source_ref=REF + "unproven"
            ),
            "none",
        ),
        _observation(
            _legacy_record(
                candidate_key="m099",
                source_ref=REF + "m099",
            ),
            "none",
        ),
        _observation(
            _legacy_record(
                candidate_key="m003",
                source_ref=REF + "m003",
                terminal_reason=None,
            ),
            "none",
        ),
        _observation(
            _legacy_record(
                candidate_key="m004",
                source_ref=REF + "m004",
            ),
            "made-up/action v9",
        ),
        _record_for(
            candidates[4],
            "approve_trade",
            state=CandidateState.T2_FINALIZED,
            source_ref=REF + "m005-state",
        ),
        _record_for(
            candidates[5],
            "none",
            state=CandidateState.NO_TRADE,
            source_ref=REF + "m006-both",
        ),
    ]

    constructions: list[str] = []

    def _constructor_spy(aggregate: str, original):
        def constructor(self, *args, **kwargs):
            constructions.append(aggregate)
            return original(self, *args, **kwargs)

        return constructor

    monkeypatch.setattr(
        Candidate,
        "__init__",
        _constructor_spy("Candidate", Candidate.__init__),
    )
    monkeypatch.setattr(
        CandidateIdentity,
        "__init__",
        _constructor_spy("CandidateIdentity", CandidateIdentity.__init__),
    )

    result = compare_v2_export_with_candidates(_export(records), candidates)

    assert constructions == []
    assert {entry.reason for entry in result.entries} == set(V2ComparisonReason)
    assert _counts(result) == {
        V2ComparisonStatus.MATCH: 1,
        V2ComparisonStatus.MISMATCH: 3,
        V2ComparisonStatus.UNRESOLVED: 5,
    }
