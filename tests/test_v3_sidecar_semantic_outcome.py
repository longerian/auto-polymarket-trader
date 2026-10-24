"""Focused V3-04V3g1 pure daily-review-sidecar semantic outcome contract.

Covers the frozen ADR
``2026-10-24-v3-04v3g1-sidecar-semantic-outcome-contract-adr.md``: the
exact operational-completion and semantic-outcome vocabularies and their
independence (operational success, a completed ``DomainJob``, and all
eight checkpoints never imply or create ``GREEN``; no value of one
vocabulary infers another), the ``GREEN`` structural three-reference
rule including each missing-reference rejection, the unverified-claim
surface (no verification/success/freshness/coverage field or
serialized key exists anywhere), every distinct semantic token with no
invented classification rule, the absent/missing/stale/contradictory
fail-closed characterizations, the test-owned #142/#226 zero-spawn/
non-finalize and #233/#247 stale/missing/source-set-shrink input
descriptions, strict exact-type construction and strict payload
decoding with fixed secret-safe non-echoing rejections, canonical
deterministic serialization with round trips, frozen/slots/hashability,
and the AST/import/source authority fences. Everything runs against
in-memory values only; no V2 data, no ``data/`` or ``data/trader.db``
access, no persistence, no Agent backend, no network, no subprocess,
no clock, no production path.
"""

import ast
import dataclasses
import inspect
import json
import traceback
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

import pytest

import trader.jobs.sidecar_semantic_outcome as semantic_outcome_module
from trader.jobs import (
    DAILY_REVIEW_SIDECAR_JOB_TYPE,
    SIDECAR_CHECKPOINT_SCHEMA_VERSION,
    SIDECAR_OCCURRENCE_SCHEMA_VERSION,
    DailyReviewSidecarOccurrence,
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    SidecarCheckpointKind,
    SidecarCheckpointRecord,
    SidecarEvidenceRef,
    SidecarPhase,
    sidecar_boundary_for_sequence,
)
from trader.jobs.sidecar_semantic_outcome import (
    SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA,
    DailyReviewSidecarSemanticOutcome,
    SidecarOperationalCompletion,
    SidecarSemanticEvidenceRefs,
    SidecarSemanticOutcome,
    decode_sidecar_semantic_outcome,
    sidecar_semantic_outcome_payload,
    sidecar_semantic_outcome_payload_json,
)

NOW = datetime(2026, 9, 26, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)
FURTHER = NOW + timedelta(minutes=10)
LEASE_UNTIL = NOW + timedelta(hours=1)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SECRET = "s3cr3t-SENTINEL-zzz"

FULL_REFS = SidecarSemanticEvidenceRefs(
    expected_coverage_ref="coverage://expected/2026-09-26",
    observed_coverage_ref="coverage://observed/2026-09-26",
    independent_verification_ref="verification://independent/2026-09-26",
)

#: No verification/success/freshness/coverage surface may ever appear on
#: a claim record, its references record, or its serialized payload. The
#: tokens are result-shaped: the legitimate ``independent_verification_ref``
#: slot name names the pointer, never a verification outcome.
FORBIDDEN_CLAIM_SURFACES = (
    "verified",
    "is_verified",
    "verification_passed",
    "verifier_passed",
    "verification_result",
    "verified_at",
    "success",
    "is_success",
    "successful",
    "coverage_matched",
    "coverage_complete",
    "fresh",
    "is_fresh",
    "freshness",
)


class _SubStr(str):
    """A hostile exact-value ``str`` subclass."""


class _HostileOutcome(StrEnum):
    """A forged vocabulary whose member shares the ``green`` value."""

    GREEN = "green"


# -- vocabulary -----------------------------------------------------------------


def test_operational_completion_vocabulary_is_exactly_frozen() -> None:
    assert [member.name for member in SidecarOperationalCompletion] == [
        "NOT_STARTED",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "UNKNOWN",
    ]
    assert [member.value for member in SidecarOperationalCompletion] == [
        "not_started",
        "running",
        "completed",
        "failed",
        "unknown",
    ]
    assert len({member.value for member in SidecarOperationalCompletion}) == 5
    assert issubclass(SidecarOperationalCompletion, StrEnum)


def test_semantic_outcome_vocabulary_is_exactly_frozen() -> None:
    assert [member.name for member in SidecarSemanticOutcome] == [
        "GREEN",
        "DEGRADED",
        "PARTIAL",
        "NO_OP",
        "UNKNOWN",
    ]
    assert [member.value for member in SidecarSemanticOutcome] == [
        "green",
        "degraded",
        "partial",
        "no_op",
        "unknown",
    ]
    assert len({member.value for member in SidecarSemanticOutcome}) == 5
    assert issubclass(SidecarSemanticOutcome, StrEnum)
    # GREEN is one distinct token among five — never a computed or
    # inferred one.
    assert SidecarSemanticOutcome.GREEN is SidecarSemanticOutcome.GREEN
    assert SidecarSemanticOutcome.GREEN is not SidecarSemanticOutcome.UNKNOWN


def test_no_vocabulary_value_infers_another() -> None:
    # String equality across vocabularies exists (shared english words)
    # and is exactly the trap the contract must not act on.
    assert SidecarOperationalCompletion.COMPLETED == JobStatus.COMPLETED
    assert SidecarOperationalCompletion.UNKNOWN == (
        SidecarSemanticOutcome.UNKNOWN
    )
    # The members are still distinct objects of distinct classes, and
    # no operational member is a semantic member.
    assert type(SidecarOperationalCompletion.COMPLETED) is not JobStatus
    assert type(SidecarOperationalCompletion.UNKNOWN) is not (
        SidecarSemanticOutcome
    )
    assert SidecarOperationalCompletion.COMPLETED is not (
        SidecarSemanticOutcome.GREEN
    )
    for member in SidecarOperationalCompletion:
        assert member is not SidecarSemanticOutcome.GREEN


# -- independence: operational facts never imply GREEN ---------------------------


@pytest.mark.parametrize("member", list(SidecarOperationalCompletion))
def test_every_operational_member_rejects_as_a_semantic_outcome(member) -> None:
    # Value-identical strings, bools, and foreign enum members never
    # pass as the semantic token: exact-type membership only.
    with pytest.raises(
        ValueError, match="outcome must be a SidecarSemanticOutcome member"
    ):
        DailyReviewSidecarSemanticOutcome(member, FULL_REFS)


@pytest.mark.parametrize("status", list(JobStatus))
def test_every_job_status_rejects_as_a_semantic_outcome(status) -> None:
    with pytest.raises(
        ValueError, match="outcome must be a SidecarSemanticOutcome member"
    ):
        DailyReviewSidecarSemanticOutcome(status, FULL_REFS)


def test_operational_success_alone_never_implies_green() -> None:
    completed = SidecarOperationalCompletion.COMPLETED
    assert completed.value == "completed"
    # The success observation is representable, and it produces no
    # semantic record: the contract exposes no mapping from it, and the
    # only construction path still demands an explicit claim.
    with pytest.raises(
        ValueError, match="GREEN structurally requires"
    ):
        DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.GREEN, SidecarSemanticEvidenceRefs()
        )


def test_completed_parent_and_all_eight_checkpoints_never_imply_green() -> None:
    occurrence = _occurrence(status=JobStatus.COMPLETED, count=8)
    job = occurrence.parent_job
    assert job.status is JobStatus.COMPLETED
    assert job.completed_at is not None
    assert job.output_ref is not None
    assert len(occurrence.checkpoints) == 8
    assert occurrence.checkpoints[-1].phase is SidecarPhase.FINALIZE
    assert occurrence.checkpoints[-1].kind is SidecarCheckpointKind.COMPLETED
    # The complete durable operational facts cannot be handed to the
    # semantic contract at all (no public callable accepts them —
    # pinned below), and in their presence GREEN still demands the
    # three explicit references.
    with pytest.raises(ValueError, match="GREEN structurally requires"):
        DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.GREEN, SidecarSemanticEvidenceRefs()
        )
    # An explicitly claimed GREEN over those facts is still only a
    # claim: no verification surface appears.
    claim = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, FULL_REFS
    )
    assert claim.outcome is SidecarSemanticOutcome.GREEN
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert not hasattr(claim, name), name
        assert not hasattr(claim.evidence_refs, name), name


# -- the GREEN structural reference rule -----------------------------------------


@pytest.mark.parametrize(
    "refs",
    [
        pytest.param(SidecarSemanticEvidenceRefs(), id="all-three-missing"),
        pytest.param(
            SidecarSemanticEvidenceRefs(
                observed_coverage_ref=FULL_REFS.observed_coverage_ref,
                independent_verification_ref=(
                    FULL_REFS.independent_verification_ref
                ),
            ),
            id="missing-expected-coverage",
        ),
        pytest.param(
            SidecarSemanticEvidenceRefs(
                expected_coverage_ref=FULL_REFS.expected_coverage_ref,
                independent_verification_ref=(
                    FULL_REFS.independent_verification_ref
                ),
            ),
            id="missing-observed-coverage",
        ),
        pytest.param(
            SidecarSemanticEvidenceRefs(
                expected_coverage_ref=FULL_REFS.expected_coverage_ref,
                observed_coverage_ref=FULL_REFS.observed_coverage_ref,
            ),
            id="missing-independent-verification",
        ),
    ],
)
def test_green_missing_any_required_reference_rejects(refs) -> None:
    with pytest.raises(
        ValueError, match="GREEN structurally requires the expected coverage"
    ):
        DailyReviewSidecarSemanticOutcome(SidecarSemanticOutcome.GREEN, refs)


def test_green_with_all_three_references_is_only_an_unverified_claim() -> None:
    record = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, FULL_REFS
    )
    assert record.outcome is SidecarSemanticOutcome.GREEN
    assert record.evidence_refs == FULL_REFS
    # Presence of the references is represented as nothing more than
    # presence: no field, attribute, method, or serialized key anywhere
    # stands for verification success, coverage match, or freshness.
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert not hasattr(record, name), name
        assert not hasattr(record.evidence_refs, name), name
    payload = sidecar_semantic_outcome_payload(record)
    assert payload["$schema"] == SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA
    assert set(payload) == {"$schema", "outcome", "evidence_refs"}
    assert set(payload["evidence_refs"]) == {
        "expected_coverage_ref",
        "observed_coverage_ref",
        "independent_verification_ref",
    }
    text = sidecar_semantic_outcome_payload_json(record)
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert name not in text, name
    assert "true" not in text
    # The claim decodes back as the same claim — still unverified.
    assert decode_sidecar_semantic_outcome(payload) == record


# -- every distinct semantic value, no invented classification -------------------


@pytest.mark.parametrize("outcome", list(SidecarSemanticOutcome))
def test_every_semantic_value_is_representable_with_full_references(
    outcome,
) -> None:
    record = DailyReviewSidecarSemanticOutcome(outcome, FULL_REFS)
    assert record.outcome is outcome


@pytest.mark.parametrize(
    "outcome",
    [
        member
        for member in SidecarSemanticOutcome
        if member is not SidecarSemanticOutcome.GREEN
    ],
)
def test_non_green_values_carry_no_classification_constraint(outcome) -> None:
    # The contract invents no rule for classifying NO_OP/PARTIAL/
    # DEGRADED/UNKNOWN: each is representable with any subset of the
    # references, and the contract asserts nothing about which
    # evidence posture "deserves" which token.
    postures = (
        SidecarSemanticEvidenceRefs(),
        SidecarSemanticEvidenceRefs(
            expected_coverage_ref=FULL_REFS.expected_coverage_ref
        ),
        SidecarSemanticEvidenceRefs(
            observed_coverage_ref=FULL_REFS.observed_coverage_ref
        ),
        SidecarSemanticEvidenceRefs(
            independent_verification_ref=(
                FULL_REFS.independent_verification_ref
            )
        ),
    )
    for refs in postures:
        record = DailyReviewSidecarSemanticOutcome(outcome, refs)
        assert record.outcome is outcome
        assert record.evidence_refs == refs


def test_unknown_is_representable_and_never_upgrades_to_green() -> None:
    record = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.UNKNOWN, SidecarSemanticEvidenceRefs()
    )
    assert record.outcome is SidecarSemanticOutcome.UNKNOWN
    # No mutation path exists (frozen), and even the functional
    # replace path re-proves the GREEN rule: absence never upgrades.
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
        record.outcome = SidecarSemanticOutcome.GREEN  # type: ignore[misc]
    with pytest.raises(ValueError, match="GREEN structurally requires"):
        dataclasses.replace(
            record, outcome=SidecarSemanticOutcome.GREEN
        )


# -- absent/missing/stale/contradictory fail-closed characterization --------------


def test_absent_evidence_stays_unknown() -> None:
    absent = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.UNKNOWN, SidecarSemanticEvidenceRefs()
    )
    assert absent.evidence_refs.expected_coverage_ref is None
    assert absent.evidence_refs.observed_coverage_ref is None
    assert absent.evidence_refs.independent_verification_ref is None


def test_stale_evidence_cannot_be_validated_here() -> None:
    # A stale-looking posture (older expected/verification pointers
    # than the observed one) is opaque input, not a judgment: the
    # contract stores the pointers, cannot resolve or freshen them,
    # and exposes nothing that could validate them.
    stale_refs = SidecarSemanticEvidenceRefs(
        expected_coverage_ref="coverage://expected/2026-09-20",
        observed_coverage_ref="coverage://observed/2026-09-26",
        independent_verification_ref="verification://independent/2026-09-20",
    )
    degraded = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.DEGRADED, stale_refs
    )
    assert degraded.outcome is not SidecarSemanticOutcome.GREEN
    green_claim = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, stale_refs
    )
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert not hasattr(green_claim, name), name
    # Fail closed means: no API in this contract returns GREEN as a
    # verified result — the claim stays a claim on decode too.
    decoded = decode_sidecar_semantic_outcome(
        sidecar_semantic_outcome_payload(green_claim)
    )
    assert decoded == green_claim
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert not hasattr(decoded, name), name


def test_contradictory_evidence_is_presence_not_resolution() -> None:
    # References that a future verifier might find contradictory —
    # here the same opaque pointer in all three roles — construct as
    # presence only. Contradiction resolution belongs to that
    # verifier; this contract neither detects nor reconciles it, and
    # never treats the shape as proof of anything.
    twin_refs = SidecarSemanticEvidenceRefs(
        expected_coverage_ref="coverage://one",
        observed_coverage_ref="coverage://one",
        independent_verification_ref="coverage://one",
    )
    claim = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, twin_refs
    )
    assert claim.outcome is SidecarSemanticOutcome.GREEN
    for name in FORBIDDEN_CLAIM_SURFACES:
        assert not hasattr(claim, name), name


# -- test-owned incident input descriptions (#142/#226, #233/#247) ----------------

# Pure input shapes of the historical accident families the vocabulary
# must keep truthful — issue numbers, checkpoint prefixes, parent
# statuses, and evidence postures only; no production data, no
# trajectory proof.
SEMANTIC_INCIDENT_INPUTS = {
    # #226 zero spawn: prepare completed and spawn intent are durable,
    # no spawn completion exists, the flow failed.
    "zero-spawn": {
        "issues": ("142", "226"),
        "operational": SidecarOperationalCompletion.FAILED,
        "checkpoint_prefix": 3,
        "parent": JobStatus.RUNNING,
        "evidence": "none",
    },
    # #142/#226 non-finalize: collect completed, finalize never
    # appended, the operational state was never observed to complete.
    "non-finalize": {
        "issues": ("142", "226"),
        "operational": SidecarOperationalCompletion.UNKNOWN,
        "checkpoint_prefix": 6,
        "parent": JobStatus.RUNNING,
        "evidence": "none",
    },
    # #233/#247 exit-success observation with machine-readable outcome
    # evidence missing entirely.
    "operational-complete-missing-evidence": {
        "issues": ("233", "247"),
        "operational": SidecarOperationalCompletion.COMPLETED,
        "checkpoint_prefix": 8,
        "parent": JobStatus.COMPLETED,
        "evidence": "none",
    },
    # #233/#247 exit-success observation over a stale outcome record.
    "operational-complete-stale-evidence": {
        "issues": ("233", "247"),
        "operational": SidecarOperationalCompletion.COMPLETED,
        "checkpoint_prefix": 8,
        "parent": JobStatus.COMPLETED,
        "evidence": "stale",
    },
    # #247 the expected source set shrank below what was observed; a
    # shrunk expected set cannot requalify as coverage.
    "source-set-shrink": {
        "issues": ("247",),
        "operational": SidecarOperationalCompletion.COMPLETED,
        "checkpoint_prefix": 8,
        "parent": JobStatus.COMPLETED,
        "evidence": "shrunk",
    },
}


def _incident_refs(posture: str) -> SidecarSemanticEvidenceRefs:
    if posture == "stale":
        return SidecarSemanticEvidenceRefs(
            expected_coverage_ref="coverage://expected/2026-09-20",
            observed_coverage_ref="coverage://observed/2026-09-26",
            independent_verification_ref=(
                "verification://independent/2026-09-20"
            ),
        )
    if posture == "shrunk":
        return SidecarSemanticEvidenceRefs(
            expected_coverage_ref="coverage://expected/shrunk-set",
            observed_coverage_ref="coverage://observed/full-set",
            independent_verification_ref=(
                "verification://independent/shrunk-set"
            ),
        )
    return SidecarSemanticEvidenceRefs()


def test_incident_catalog_is_test_owned_and_carries_no_production_artifacts() -> None:
    assert set(SEMANTIC_INCIDENT_INPUTS) == {
        "zero-spawn",
        "non-finalize",
        "operational-complete-missing-evidence",
        "operational-complete-stale-evidence",
        "source-set-shrink",
    }
    for entry in SEMANTIC_INCIDENT_INPUTS.values():
        assert entry["issues"]
        assert 1 <= entry["checkpoint_prefix"] <= 8
        assert entry["parent"] in JobStatus
        assert entry["operational"] in SidecarOperationalCompletion
        assert entry["evidence"] in ("none", "stale", "shrunk")
    catalog_text = repr(SEMANTIC_INCIDENT_INPUTS)
    for forbidden in (
        "openclaw",
        "trader.db",
        "api_key",
        "passphrase",
        "prompt",
        "transcript",
    ):
        assert forbidden not in catalog_text


@pytest.mark.parametrize("name", sorted(SEMANTIC_INCIDENT_INPUTS))
def test_incident_families_never_reach_green_by_inference(name) -> None:
    entry = SEMANTIC_INCIDENT_INPUTS[name]
    occurrence = _occurrence(
        status=entry["parent"], count=entry["checkpoint_prefix"]
    )
    assert occurrence.parent_job.status is entry["parent"]
    assert len(occurrence.checkpoints) == entry["checkpoint_prefix"]
    # The operational observation of the family (including its success
    # observations) is not a semantic token.
    with pytest.raises(
        ValueError, match="outcome must be a SidecarSemanticOutcome member"
    ):
        DailyReviewSidecarSemanticOutcome(entry["operational"], FULL_REFS)
    # Whatever the durable prefix, GREEN still cannot be constructed
    # without the three explicit references.
    with pytest.raises(ValueError, match="GREEN structurally requires"):
        DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.GREEN, SidecarSemanticEvidenceRefs()
        )
    # The truthful no-claim value is always representable, and the
    # non-GREEN tokens stay distinct truthful claims over the same
    # evidence posture.
    refs = _incident_refs(entry["evidence"])
    unknown = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.UNKNOWN, refs
    )
    degraded = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.DEGRADED, refs
    )
    partial = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.PARTIAL, refs
    )
    assert len({unknown.outcome, degraded.outcome, partial.outcome}) == 3
    # For the stale/shrunk postures: even a GREEN claim over the
    # pointers is only a claim — nothing validates, freshens, or
    # requalifies the coverage they describe.
    if entry["evidence"] != "none":
        green_claim = DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.GREEN, refs
        )
        payload = sidecar_semantic_outcome_payload(green_claim)
        assert set(payload) == {"$schema", "outcome", "evidence_refs"}
        for surface in FORBIDDEN_CLAIM_SURFACES:
            assert surface not in payload, surface


def test_operational_complete_with_missing_or_stale_evidence_fails_closed() -> None:
    # #233/#247: exit 0 / job completed with the machine-readable
    # outcome evidence missing resolves to unknown here — the contract
    # manufactures no GREEN from the operational fact.
    missing = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.UNKNOWN,
        _incident_refs("none"),
    )
    assert missing.outcome is SidecarSemanticOutcome.UNKNOWN
    # Over a stale record the claim may be expressed truthfully as
    # DEGRADED, and a shrunk expected set cannot requalify as
    # coverage: no coverage comparison exists in this contract at all,
    # so nothing can promote either posture to a verified GREEN.
    for posture in ("stale", "shrunk"):
        claim = DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.DEGRADED, _incident_refs(posture)
        )
        assert claim.outcome is SidecarSemanticOutcome.DEGRADED
        assert claim.outcome is not SidecarSemanticOutcome.GREEN
        with pytest.raises(ValueError, match="GREEN structurally requires"):
            dataclasses.replace(
                claim,
                outcome=SidecarSemanticOutcome.GREEN,
                evidence_refs=SidecarSemanticEvidenceRefs(),
            )


# -- strict exact-type construction ------------------------------------------------


def test_direct_construction_rejects_inexact_outcome_types() -> None:
    for hostile in (
        "green",
        "GREEN",
        "",
        True,
        False,
        1,
        0,
        None,
        JobStatus.COMPLETED,
        SidecarOperationalCompletion.NOT_STARTED,
        SidecarOperationalCompletion.UNKNOWN,
        _HostileOutcome.GREEN,
        ("green",),
    ):
        with pytest.raises(
            ValueError, match="outcome must be a SidecarSemanticOutcome member"
        ):
            DailyReviewSidecarSemanticOutcome(hostile, FULL_REFS)  # type: ignore[arg-type]


def test_direct_construction_rejects_inexact_reference_records() -> None:
    for hostile in (
        None,
        {},
        "refs",
        ("expected", "observed", "verification"),
        SidecarEvidenceRef(ref="evidence://x", sha256=SHA_B),
        FULL_REFS.expected_coverage_ref,
    ):
        with pytest.raises(
            ValueError,
            match="evidence_refs must be a SidecarSemanticEvidenceRefs value",
        ):
            DailyReviewSidecarSemanticOutcome(
                SidecarSemanticOutcome.UNKNOWN, hostile  # type: ignore[arg-type]
            )


def test_reference_slots_reject_inexact_or_unbounded_values() -> None:
    for hostile in (
        "",
        " ",
        " \t \n ",
        5,
        True,
        b"coverage://x",
        ["coverage://x"],
        {"ref": "coverage://x"},
        _SubStr("coverage://x"),
        "c" * 257,
    ):
        for slot in (
            "expected_coverage_ref",
            "observed_coverage_ref",
            "independent_verification_ref",
        ):
            with pytest.raises(
                ValueError, match="must be bounded non-empty text"
            ):
                SidecarSemanticEvidenceRefs(**{slot: hostile})


def test_reference_slots_accept_the_bounded_identifier_shape() -> None:
    longest = "c" * 256
    refs = SidecarSemanticEvidenceRefs(
        expected_coverage_ref=longest,
        observed_coverage_ref="coverage://observed/2026-09-26",
        independent_verification_ref="verification://independent/2026-09-26",
    )
    assert refs.expected_coverage_ref == longest
    unicode_refs = SidecarSemanticEvidenceRefs(
        expected_coverage_ref="coveräge://expected/ü"
    )
    assert unicode_refs.expected_coverage_ref == "coveräge://expected/ü"


def test_rejections_never_echo_supplied_values() -> None:
    hostile_payloads = (
        lambda: DailyReviewSidecarSemanticOutcome(SECRET, FULL_REFS),
        lambda: DailyReviewSidecarSemanticOutcome(
            SidecarSemanticOutcome.UNKNOWN, SECRET  # type: ignore[arg-type]
        ),
        lambda: SidecarSemanticEvidenceRefs(expected_coverage_ref="x" * 257 + SECRET),
        lambda: SidecarSemanticEvidenceRefs(observed_coverage_ref=_SubStr(SECRET)),
    )
    for build in hostile_payloads:
        with pytest.raises(ValueError) as excinfo:
            build()
        assert SECRET not in str(excinfo.value)
        formatted = "".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in formatted


def test_records_are_frozen_slotted_and_hashable() -> None:
    record = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.PARTIAL, FULL_REFS
    )
    with pytest.raises(
        (dataclasses.FrozenInstanceError, AttributeError, TypeError)
    ):
        record.outcome = SidecarSemanticOutcome.UNKNOWN  # type: ignore[misc]
    with pytest.raises((AttributeError, TypeError)):
        record.forged = "value"  # type: ignore[attr-defined]
    with pytest.raises(
        (dataclasses.FrozenInstanceError, AttributeError, TypeError)
    ):
        record.evidence_refs.expected_coverage_ref = "coverage://x"  # type: ignore[misc]
    assert not hasattr(record, "__dict__")
    assert not hasattr(record.evidence_refs, "__dict__")
    again = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.PARTIAL, FULL_REFS
    )
    assert record == again
    assert hash(record) == hash(again)
    assert len({record, again}) == 1


def test_record_surfaces_are_exactly_the_frozen_fields() -> None:
    assert [
        field.name
        for field in dataclasses.fields(DailyReviewSidecarSemanticOutcome)
    ] == ["outcome", "evidence_refs"]
    assert [
        field.name
        for field in dataclasses.fields(SidecarSemanticEvidenceRefs)
    ] == [
        "expected_coverage_ref",
        "observed_coverage_ref",
        "independent_verification_ref",
    ]
    for cls, expected in (
        (
            DailyReviewSidecarSemanticOutcome,
            {"outcome", "evidence_refs"},
        ),
        (
            SidecarSemanticEvidenceRefs,
            {
                "expected_coverage_ref",
                "observed_coverage_ref",
                "independent_verification_ref",
            },
        ),
    ):
        public = {
            name for name in vars(cls) if not name.startswith("_")
        }
        assert public == expected, cls
        for name in public:
            assert not callable(getattr(cls, name)), (cls, name)


# -- canonical serialization and strict decoding -----------------------------------


def test_payload_json_is_canonical_deterministic_text() -> None:
    green = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, FULL_REFS
    )
    assert sidecar_semantic_outcome_payload_json(green) == (
        '{"$schema":"v3.daily-review-sidecar.semantic-outcome.payload.v1",'
        '"evidence_refs":{"expected_coverage_ref":'
        '"coverage://expected/2026-09-26","independent_verification_ref":'
        '"verification://independent/2026-09-26","observed_coverage_ref":'
        '"coverage://observed/2026-09-26"},"outcome":"green"}'
    )
    unknown = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.UNKNOWN, SidecarSemanticEvidenceRefs()
    )
    assert sidecar_semantic_outcome_payload_json(unknown) == (
        '{"$schema":"v3.daily-review-sidecar.semantic-outcome.payload.v1",'
        '"evidence_refs":{"expected_coverage_ref":null,'
        '"independent_verification_ref":null,"observed_coverage_ref":null},'
        '"outcome":"unknown"}'
    )
    # Deterministic and repeatable for equal records; any distinct
    # reference posture changes the canonical text.
    assert sidecar_semantic_outcome_payload_json(green) == (
        sidecar_semantic_outcome_payload_json(
            DailyReviewSidecarSemanticOutcome(
                SidecarSemanticOutcome.GREEN, FULL_REFS
            )
        )
    )
    other = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN,
        SidecarSemanticEvidenceRefs(
            expected_coverage_ref=FULL_REFS.expected_coverage_ref,
            observed_coverage_ref=FULL_REFS.observed_coverage_ref,
            independent_verification_ref="verification://independent/other",
        ),
    )
    assert sidecar_semantic_outcome_payload_json(other) != (
        sidecar_semantic_outcome_payload_json(green)
    )


@pytest.mark.parametrize("outcome", list(SidecarSemanticOutcome))
def test_round_trip_every_semantic_value(outcome) -> None:
    for refs in (FULL_REFS, SidecarSemanticEvidenceRefs()):
        if outcome is SidecarSemanticOutcome.GREEN and not any(
            (
                refs.expected_coverage_ref,
                refs.observed_coverage_ref,
                refs.independent_verification_ref,
            )
        ):
            continue
        record = DailyReviewSidecarSemanticOutcome(outcome, refs)
        payload = sidecar_semantic_outcome_payload(record)
        assert decode_sidecar_semantic_outcome(payload) == record
        text = sidecar_semantic_outcome_payload_json(record)
        assert decode_sidecar_semantic_outcome(json.loads(text)) == record
        # Repeat decoding is deterministic.
        assert decode_sidecar_semantic_outcome(payload) == (
            decode_sidecar_semantic_outcome(payload)
        )


def test_payload_builder_rejects_inexact_records() -> None:
    for hostile in (
        None,
        "green",
        FULL_REFS,
        {"outcome": "green"},
        SidecarSemanticOutcome.GREEN,
    ):
        with pytest.raises(
            ValueError,
            match="outcome must be a DailyReviewSidecarSemanticOutcome value",
        ):
            sidecar_semantic_outcome_payload(hostile)  # type: ignore[arg-type]


def _green_payload() -> dict:
    record = DailyReviewSidecarSemanticOutcome(
        SidecarSemanticOutcome.GREEN, FULL_REFS
    )
    return sidecar_semantic_outcome_payload(record)


def test_decode_rejects_non_object_payloads() -> None:
    for hostile in (
        None,
        "green",
        "",
        7,
        True,
        [],
        ["$schema", "outcome", "evidence_refs"],
        ("$schema", "outcome", "evidence_refs"),
    ):
        with pytest.raises(
            ValueError, match="a semantic outcome payload must be a JSON object"
        ):
            decode_sidecar_semantic_outcome(hostile)


def test_decode_rejects_wrong_key_sets() -> None:
    base = _green_payload()
    for hostile in (
        {k: v for k, v in base.items() if k != "$schema"},
        {k: v for k, v in base.items() if k != "outcome"},
        {k: v for k, v in base.items() if k != "evidence_refs"},
        dict(base, verified=True),
        dict(base, verifier_pass=True),
        dict(base, success="true"),
        dict(base, extra=None),
        {1: base["$schema"], **{k: v for k, v in base.items() if k != "$schema"}},
    ):
        with pytest.raises(
            ValueError,
            match="a semantic outcome payload must carry exactly the schema",
        ):
            decode_sidecar_semantic_outcome(hostile)


def test_decode_rejects_wrong_schema_tags() -> None:
    base = _green_payload()
    for hostile in (
        "v3.daily-review-sidecar.semantic-outcome.payload.v2",
        "v3.daily-review-sidecar.semantic-outcome.payload.v0",
        "",
        1,
        True,
        None,
    ):
        with pytest.raises(
            ValueError,
            match="a semantic outcome payload must carry the exact semantic",
        ):
            decode_sidecar_semantic_outcome(dict(base, **{"$schema": hostile}))


def test_decode_rejects_wrong_outcome_tokens() -> None:
    base = _green_payload()
    for hostile in (
        "GREEN",
        "green ",
        " green",
        "",
        "success",
        "completed",
        "not_started",
        True,
        1,
        None,
        [],
    ):
        with pytest.raises(
            ValueError,
            match="a semantic outcome payload must carry an exact semantic",
        ):
            decode_sidecar_semantic_outcome(dict(base, outcome=hostile))


def test_decode_rejects_wrong_reference_objects() -> None:
    base = _green_payload()
    good = base["evidence_refs"]
    assert type(good) is dict
    wrong_objects = (
        None,
        [],
        "refs",
        7,
        {},
        {k: v for k, v in good.items() if k != "expected_coverage_ref"},
        {k: v for k, v in good.items() if k != "observed_coverage_ref"},
        {k: v for k, v in good.items() if k != "independent_verification_ref"},
        dict(good, coverage_keys=["provider-a"]),
        dict(good, verified=True),
        {**good, 1: good["expected_coverage_ref"]},
    )
    for hostile in wrong_objects:
        with pytest.raises(
            ValueError,
            match="the evidence references object must carry exactly the",
        ):
            decode_sidecar_semantic_outcome(dict(base, evidence_refs=hostile))
    for slot in (
        "expected_coverage_ref",
        "observed_coverage_ref",
        "independent_verification_ref",
    ):
        for hostile_value in (
            "",
            " ",
            5,
            True,
            [],
            {},
            _SubStr("coverage://x"),
            "c" * 257,
        ):
            with pytest.raises(
                ValueError, match=f"{slot} must be bounded non-empty text"
            ):
                decode_sidecar_semantic_outcome(
                    dict(
                        base,
                        evidence_refs=dict(good, **{slot: hostile_value}),
                    )
                )


def test_decode_rejects_green_with_missing_references() -> None:
    base = _green_payload()
    good = base["evidence_refs"]
    for slot in (
        "expected_coverage_ref",
        "observed_coverage_ref",
        "independent_verification_ref",
    ):
        payload = dict(
            base, evidence_refs=dict(good, **{slot: None}), outcome="green"
        )
        with pytest.raises(
            ValueError, match="GREEN structurally requires the expected coverage"
        ):
            decode_sidecar_semantic_outcome(payload)


def test_decode_rejections_never_echo_supplied_values() -> None:
    base = _green_payload()
    hostile_payloads = (
        dict(base, outcome=SECRET),
        dict(base, **{"$schema": SECRET}),
        dict(base, evidence_refs=SECRET),
        dict(
            base,
            evidence_refs=dict(
                base["evidence_refs"], expected_coverage_ref=SECRET + "x" * 260
            ),
        ),
        dict(base, evidence_refs=dict(base["evidence_refs"], extra=SECRET)),
    )
    for payload in hostile_payloads:
        with pytest.raises(ValueError) as excinfo:
            decode_sidecar_semantic_outcome(payload)
        assert SECRET not in str(excinfo.value)
        formatted = "".join(
            traceback.format_exception(
                type(excinfo.value), excinfo.value, excinfo.value.__traceback__
            )
        )
        assert SECRET not in formatted


# -- module authority fences -------------------------------------------------------


def test_module_defines_exactly_the_frozen_public_surface() -> None:
    own = set()
    for name in dir(semantic_outcome_module):
        if name.startswith("_"):
            continue
        value = getattr(semantic_outcome_module, name)
        if isinstance(value, str) or getattr(value, "__module__", None) == (
            semantic_outcome_module.__name__
        ):
            own.add(name)
    assert own == {
        "SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA",
        "DailyReviewSidecarSemanticOutcome",
        "SidecarOperationalCompletion",
        "SidecarSemanticEvidenceRefs",
        "SidecarSemanticOutcome",
        "decode_sidecar_semantic_outcome",
        "sidecar_semantic_outcome_payload",
        "sidecar_semantic_outcome_payload_json",
    }
    assert semantic_outcome_module.SIDECAR_SEMANTIC_OUTCOME_PAYLOAD_SCHEMA == (
        "v3.daily-review-sidecar.semantic-outcome.payload.v1"
    )


def test_no_public_api_consumes_operational_job_or_checkpoint_facts() -> None:
    forbidden_markers = (
        "DomainJob",
        "JobStatus",
        "DailyReviewSidecarOccurrence",
        "SidecarCheckpointRecord",
        "SidecarEvidenceRef",
        "SidecarOperationalCompletion",
        "SidecarCheckpointProgress",
        "SidecarPhase",
        "SidecarCheckpointKind",
    )
    for name, value in sorted(vars(semantic_outcome_module).items()):
        if name.startswith("_") or not callable(value):
            continue
        rendered = str(inspect.signature(value))
        for marker in forbidden_markers:
            assert marker not in rendered, (name, marker)


def test_semantic_outcome_module_import_and_source_boundaries() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "trader"
        / "jobs"
        / "sidecar_semantic_outcome.py"
    )
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= {
        "dataclasses",
        "enum",
        "json",
        "typing",
        "trader.jobs.daily_review_sidecar",
    }
    for forbidden in (
        "trader.agents",
        "trader.application",
        "trader.storage",
        "trader.persistence",
        "trader.cli",
        "trader.automation",
        "trader.execution",
        "trader.config",
        "prefect",
        "openclaw",
        "subprocess",
        "socket",
        "urllib",
        "httpx",
        "requests",
        "urlopen",
        "os.system",
        "shutil",
        "Popen",
        "pathlib",
        "write_text",
        "read_text",
        "os.replace",
        "os.rename",
        "os.remove",
        "os.unlink",
        "tempfile",
        "sqlite3",
        "hashlib",
        "datetime",
        "time.time",
        "perf_counter",
        "monotonic",
    ):
        assert forbidden not in source, forbidden


# -- shared pure builders for the durable operational facts (test-owned) ----------


def _evidence(*names: str) -> tuple[SidecarEvidenceRef, ...]:
    return tuple(
        SidecarEvidenceRef(ref=f"evidence://{name}", sha256=SHA_B)
        for name in names
    )


def _chain(count: int) -> tuple[SidecarCheckpointRecord, ...]:
    """One valid domain-shaped durable prefix of exactly ``count``."""

    records: list[SidecarCheckpointRecord] = []
    for sequence in range(1, count + 1):
        phase, kind = sidecar_boundary_for_sequence(sequence)
        predecessor = records[-1] if records else None
        records.append(
            SidecarCheckpointRecord(
                checkpoint_id=f"checkpoint-{sequence}",
                schema_version=SIDECAR_CHECKPOINT_SCHEMA_VERSION,
                occurrence_id="occ-dr-1",
                parent_job_id="job-dr-1",
                sequence=sequence,
                phase=phase,
                kind=kind,
                idempotency_key=f"k-{sequence}",
                operation_key=f"op-{phase.value}",
                semantic_fingerprint=SHA_C,
                authorized_attempt_count=1,
                occurred_at=LATER + timedelta(minutes=sequence),
                recorded_at=FURTHER,
                predecessor_checkpoint_id=(
                    None if predecessor is None else predecessor.checkpoint_id
                ),
                predecessor_fingerprint=(
                    None
                    if predecessor is None
                    else predecessor.semantic_fingerprint
                ),
                evidence=_evidence(f"step-{sequence}"),
            )
        )
    return tuple(records)


def _job(status: JobStatus = JobStatus.RUNNING) -> DomainJob:
    """One valid sidecar parent snapshot for ``status``."""

    lease_active = status in (JobStatus.CLAIMED, JobStatus.RUNNING)
    terminal = status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.EXPIRED)
    return DomainJob(
        identity=JobIdentity(
            job_id="job-dr-1",
            job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
            subject_type=JobSubjectType.OCCURRENCE,
            subject_id="occ-dr-1",
            idempotency_key="idem-job-dr-1",
        ),
        status=status,
        scheduled_at=NOW,
        deadline_at=NOW + timedelta(hours=4),
        attempt_count=0 if status is JobStatus.SCHEDULED else 1,
        max_attempts=3,
        input_ref="runs/run-1/inputs.json",
        input_hash=SHA_A,
        created_at=NOW - timedelta(minutes=5),
        lease_owner="worker-a" if lease_active else None,
        claim_token="token-a" if lease_active else None,
        lease_until=LEASE_UNTIL if lease_active else None,
        started_at=(
            None
            if status in (JobStatus.SCHEDULED, JobStatus.CLAIMED)
            else NOW
        ),
        completed_at=FURTHER if terminal else None,
        output_ref="runs/run-1/out.json" if status is JobStatus.COMPLETED else None,
        output_hash=SHA_B if status is JobStatus.COMPLETED else None,
        error_classification=(
            ErrorClassification(
                error_class=ErrorClass.DETERMINISTIC,
                error_scope=ErrorScope.OCCURRENCE,
            )
            if status in (JobStatus.FAILED, JobStatus.EXPIRED)
            else None
        ),
    )


def _occurrence(
    *,
    status: JobStatus = JobStatus.RUNNING,
    count: int = 0,
) -> DailyReviewSidecarOccurrence:
    return DailyReviewSidecarOccurrence(
        occurrence_id="occ-dr-1",
        occurrence_schema_version=SIDECAR_OCCURRENCE_SCHEMA_VERSION,
        parent_job=_job(status),
        parent_job_fingerprint=SHA_C,
        registered_at=NOW,
        checkpoints=_chain(count),
    )
