"""V3-04V3d4c6a STARTED-child accepted-output association feasibility tests.

Deterministic, store-free, static characterization of the frozen stop
boundary in ``docs/architecture/2026-10-22-v3-04v3d4c6a-started-child-
accepted-output-association-adr.md``: no existing V3 surface durably
associates one genuinely registered STARTED child (with its original
task, c5b task-spec binding, and V2a route) with the V3-03C2a
acceptance receipt that accepted its invocation, nor with the
V3-03C2b COMMITTED publication of one of its outputs. The required
conjunction — strict ACCEPTED receipt + unique COMMITTED publication
of the same output + exact original task/route/child association — is
not constructible from the current interfaces, and no half-proof is
returned.

(a) the C2a ``AgentAcceptanceReceipt`` value carries exactly the
    accepted-invocation snapshots — receipt id/key/fingerprint, the
    complete ``AgentTask`` business snapshot, result, schema, ordered
    outputs, and times — and no child_job_id, c5b binding/digest, or
    route id/fingerprint field; ``AgentTask``/``TaskIdentity`` carry
    no child, route, or receipt field either, so the receipt proves a
    task was accepted but not which registered child or route the
    accepted invocation belonged to;
(b) receipt identity is caller-keyed, not child/task-derivable: the
    derivation takes exactly an idempotency key plus a semantic
    fingerprint, the fingerprint takes exactly the accepted snapshots
    and time, and no child-side contract field carries any
    idempotency-key or receipt-id spelling;
(c) the C2a public read API is exactly ``get(receipt_id)`` and
    ``get_by_idempotency_key(idempotency_key)`` beside the sole
    gateway-capability mutation ``accept`` — no task/child/route
    lookup and no list/enumeration;
(d) the C2b request/intent/commit/record values bind exactly the
    committed receipt id/fingerprint, the selected output ref/hash,
    the ordered receipt-output source bindings, and the immutable
    publication facts — no child, c5b binding, task-spec, or route
    field; the intent fingerprint's whole input set excludes any
    child/route fact, and the publication id is caller-keyed again;
(e) the C2b public read API is exactly ``get(publication_id)`` and
    ``recover(publication_id)`` beside the sole mutation ``publish``
    — plus, since the f1a slice, the one exact-pair record lookup
    ``get_by_receipt_output(receipt_id, selected_output_ref)`` over
    the immutable unique intent edge; still no enumeration by receipt
    or output and no task/child lookup, so even a candidate receipt
    cannot enumerate its publications — the one exact pair it already
    knows returns only the durable record, never a child association;
(f) the child-side contracts — the c5b per-task binding evidence
    values (with their route id/fingerprint and task-spec digest),
    the d3a child-binding row structure, the c5c STARTED-child
    projection result, the V2a route snapshot, and the routed task —
    prove child↔input↔task-spec↔route but carry no receipt/
    acceptance/publication field or name, the prepare-evidence module
    (values, batch, typed record) exposes no receipt-association API,
    and the read-only lineage verifier's sole public surface is one
    store/occurrence/root read returning the evidence record: the
    association is missing in every direction, and no registered
    contract module names one.

Every check is static introspection of registered pure contracts —
``dataclasses.fields`` closed field sets, ``inspect.signature``
parameter sets, resolved return hints, class public method names, and
module-defined public names. No function of any characterized module
is called; no acceptance outcome, receipt, publication, child, or
source payload is instantiated or generated; no output bytes, store,
CandidateStore, SQLite, or filesystem output is touched; no Agent,
Gateway, OpenClaw, provider, transport, or application proof runs.
The behavioral suites referenced below exist on disk and are never
executed here, so every test runs on all platforms including Windows.
"""

import dataclasses
import inspect
import types
import typing
from pathlib import Path

import pytest

from trader.agents import contracts as agent_contracts
from trader.agents import routing as agent_routing
from trader.agents.contracts import AgentResult, AgentTask, TaskIdentity
from trader.agents.routing import AgentRouteSnapshot, RoutedAgentTask
from trader.application import (
    sidecar_child_binding_evidence as d3a_child_binding_evidence,
)
from trader.application import (
    sidecar_child_routed_task_projection as c5c_projection,
)
from trader.application import (
    sidecar_prepare_evidence_lineage as c5b_lineage,
)
from trader.application.sidecar_prepare_evidence_lineage import (
    verify_sidecar_prepare_task_binding_evidence_lineage,
)
from trader.jobs import daily_review_sidecar_prepare_evidence as c5b_prepare_evidence
from trader.jobs.daily_review_sidecar_prepare_evidence import (
    SidecarPrepareTaskBindingEvidence,
    SidecarPrepareTaskBindingEvidenceBatch,
    SidecarPrepareTaskBindingEvidenceRecord,
)
from trader.persistence import agent_publication as c2b_contracts
from trader.persistence import agent_receipt as c2a_contracts
from trader.persistence.agent_acceptance import AgentAcceptanceRepository
from trader.persistence.agent_publication import (
    AgentPublicationCommit,
    AgentPublicationIntent,
    AgentPublicationRecord,
    AgentPublicationRequestV1,
)
from trader.persistence.agent_receipt import AgentAcceptanceReceipt
from trader.persistence.publication_repository import AgentPublicationRepository

pytestmark = pytest.mark.v3_characterization

#: Behavioral suites that already prove each side in isolation. The
#: c5b behavioral proof spans the child-binding evidence suite plus
#: the prepare task-binding evidence and prepare evidence lineage
#: suites, not only the d3a child-binding codec suite. They are
#: referenced by path and never executed by this characterization.
_REFERENCED_SUITES = (
    "test_v3_agent_acceptance.py",
    "test_v3_agent_publication.py",
    "test_v3_sidecar_child_binding_evidence.py",
    "test_v3_sidecar_child_routed_task_projection.py",
    "test_v3_sidecar_prepare_evidence_lineage.py",
    "test_v3_sidecar_prepare_task_binding_evidence.py",
)

#: Closed public field set of the C2a receipt value (version 1).
_RECEIPT_FIELDS = (
    "receipt_schema_version",
    "receipt_id",
    "idempotency_key",
    "semantic_fingerprint",
    "task",
    "result",
    "output_schema",
    "outputs",
    "checked_at",
    "recorded_at",
)

#: Field-name fragments no receipt-side value may carry: the receipt
#: records an accepted invocation, never a child/binding/route fact.
_RECEIPT_FORBIDDEN_FRAGMENTS = (
    "child",
    "job",
    "binding",
    "spec",
    "route",
    "occurrence",
    "unit",
    "batch",
    "parent",
)

#: Closed public field sets of the accepted task snapshot and identity.
_TASK_FIELDS = (
    "contract_version",
    "identity",
    "model_request",
    "input_refs",
    "created_at",
    "decision_cutoff",
    "deadline",
    "tool_policy",
    "output_schema",
    "expected_provenance",
)
_TASK_IDENTITY_FIELDS = ("task_id", "task_type", "subject_id")

#: Fragments no task-side field may carry: the task is a caller request
#: envelope with no child, route, or acceptance association.
_TASK_FORBIDDEN_FRAGMENTS = (
    "child",
    "job",
    "route",
    "binding",
    "receipt",
    "idempotency",
    "acceptance",
    "publication",
    "occurrence",
    "unit",
)

#: Closed public field sets of the C2b values (version 1).
_PUBLICATION_REQUEST_FIELDS = (
    "idempotency_key",
    "receipt_id",
    "selected_output_ref",
    "sources",
    "target_path",
)
_PUBLICATION_INTENT_FIELDS = (
    "intent_schema_version",
    "publication_id",
    "idempotency_key",
    "semantic_fingerprint",
    "receipt_id",
    "receipt_fingerprint",
    "sources",
    "selected_index",
    "selected_output_ref",
    "selected_output_sha256",
    "root_identity",
    "resolved_root",
    "root_device",
    "root_inode",
    "target_path",
    "marker_path",
    "snapshot_path",
    "nonce",
    "prepared_at",
)
_PUBLICATION_COMMIT_FIELDS = (
    "commit_schema_version",
    "publication_id",
    "intent_fingerprint",
    "receipt_id",
    "receipt_fingerprint",
    "selected_output_ref",
    "selected_output_sha256",
    "root_identity",
    "target_identity",
    "target_bytes",
    "target_device",
    "target_inode",
    "committed_at",
)
_PUBLICATION_RECORD_FIELDS = ("publication_id", "state", "intent", "commit")

#: Fragments no C2b value may carry: publication binds a committed
#: receipt's output and paths, never a child, task, or route fact.
_PUBLICATION_FORBIDDEN_FRAGMENTS = (
    "child",
    "job",
    "route",
    "binding",
    "spec",
    "task",
    "occurrence",
    "unit",
    "parent",
)

#: Closed public field set of the c5b per-task binding evidence value —
#: the original routed-task binding captured at assembly, including its
#: route id/fingerprint and recomputed task-spec digest.
_PREPARE_TASK_BINDING_EVIDENCE_FIELDS = (
    "ordinal",
    "work_item_ordinal",
    "role",
    "work_item_id",
    "candidate_id",
    "source_sha256",
    "task_id",
    "subject_id",
    "input_refs",
    "created_at",
    "decision_cutoff",
    "deadline",
    "invocation_id",
    "code_revision",
    "route_id",
    "route_fingerprint",
    "blind_packet_id",
    "blind_packet_sha256",
    "task_spec_sha256",
)
_PREPARE_TASK_BINDING_EVIDENCE_BATCH_FIELDS = (
    "evidence_schema_version",
    "occurrence_id",
    "intent_checkpoint_id",
    "intent_fingerprint",
    "manifest_id",
    "manifest_fingerprint",
    "work_plan_id",
    "work_plan_sha256",
    "tasks",
    "evidence_fingerprint",
    "evidence_id",
)

#: Closed public field set of the typed committed-evidence read the
#: lineage verifier returns — the batch, its exact manifest, the
#: authorized attempt count, and the acceptance/record times only.
_PREPARE_TASK_BINDING_EVIDENCE_RECORD_FIELDS = (
    "evidence",
    "manifest",
    "authorized_attempt_count",
    "accepted_at",
    "recorded_at",
)

#: Closed public field set of the d3a child-binding row structure.
_BINDING_ROW_FIELDS = (
    "unit_ordinal",
    "unit_id",
    "spec_id",
    "child_job_id",
    "child_input_ref",
    "child_input_hash",
    "child_max_attempts",
    "child_created_at",
    "child_scheduled_at",
    "child_deadline_at",
    "policy_contract",
    "policy_contract_version",
)
_PROJECTION_RESULT_FIELDS = (
    "routed_task",
    "child_job_id",
    "occurrence_id",
    "unit_ordinal",
    "batch_unit_count",
    "transition_event_count",
    "event_head_fingerprint",
    "source_batch_fingerprint",
    "task_spec_sha256",
)
_ROUTE_SNAPSHOT_FIELDS = (
    "contract_version",
    "identity",
    "task_type",
    "backend",
    "agent_profile_id",
    "model_request",
    "tool_policy",
    "output_schema",
    "prompt_policy",
    "route_fingerprint",
)

#: Fragments the child-side values may never carry: they prove
#: child↔input↔task-spec↔route, never acceptance or publication.
_CHILD_SIDE_FORBIDDEN_FRAGMENTS = (
    "receipt",
    "idempotency",
    "acceptance",
    "publication",
)
_PROJECTION_FORBIDDEN_FRAGMENTS = _CHILD_SIDE_FORBIDDEN_FRAGMENTS + (
    "output",
    "result",
    "gateway",
    "provider",
    "transport",
)
_ROUTE_FORBIDDEN_FRAGMENTS = _CHILD_SIDE_FORBIDDEN_FRAGMENTS + (
    "child",
    "job",
    "occurrence",
    "unit",
)


def _public_field_names(cls: type) -> tuple[str, ...]:
    """The declared public dataclass field names, in declaration order."""

    return tuple(
        field.name
        for field in dataclasses.fields(cls)
        if not field.name.startswith("_")
    )


def _assert_closed_fields(cls: type, expected: tuple[str, ...]) -> None:
    """Pin one contract's exact public field set."""

    assert _public_field_names(cls) == expected, cls.__name__


def _assert_no_fragments(
    names: tuple[str, ...], fragments: tuple[str, ...], label: str
) -> None:
    """No name may contain any forbidden association fragment."""

    for name in names:
        for fragment in fragments:
            assert fragment not in name, (label, name, fragment)


def _public_methods(cls: type) -> frozenset[str]:
    """The exact public method-name surface of one repository class."""

    return frozenset(
        name for name in dir(cls) if not name.startswith("_")
    )


def _method_parameter_names(cls: type, name: str) -> tuple[str, ...]:
    """The public parameter names of one method, ``self`` excluded."""

    signature = inspect.signature(getattr(cls, name))
    return tuple(
        parameter.name
        for parameter in signature.parameters.values()
        if parameter.name != "self"
    )


def _method_return_hint(cls: type, name: str) -> object:
    """The resolved return annotation of one method."""

    return typing.get_type_hints(getattr(cls, name))["return"]


def _function_parameters(function) -> tuple[str, ...]:
    """The exact parameter names of one module-level function."""

    return tuple(
        parameter.name
        for parameter in inspect.signature(function).parameters.values()
    )


def _module_defined_public_names(module) -> tuple[str, ...]:
    """Sorted public names a module itself defines; imports and
    imported submodules excluded."""

    return tuple(
        sorted(
            name
            for name, value in vars(module).items()
            if not name.startswith("_")
            and not isinstance(value, types.ModuleType)
            and getattr(value, "__module__", None) in (None, module.__name__)
        )
    )


def test_c2a_receipt_value_carries_no_child_route_or_binding_field():
    """(a) The receipt records an accepted invocation, nothing else."""

    _assert_closed_fields(AgentAcceptanceReceipt, _RECEIPT_FIELDS)
    _assert_no_fragments(
        _public_field_names(AgentAcceptanceReceipt),
        _RECEIPT_FORBIDDEN_FRAGMENTS,
        "AgentAcceptanceReceipt",
    )
    hints = typing.get_type_hints(AgentAcceptanceReceipt)
    assert hints["task"] is AgentTask
    assert hints["result"] is AgentResult

    # The embedded task snapshot is the complete business envelope plus
    # task identity — it can prove this exact task was accepted, and it
    # carries no association fact in either direction.
    _assert_closed_fields(AgentTask, _TASK_FIELDS)
    _assert_closed_fields(TaskIdentity, _TASK_IDENTITY_FIELDS)
    _assert_no_fragments(
        _public_field_names(AgentTask), _TASK_FORBIDDEN_FRAGMENTS, "AgentTask"
    )
    _assert_no_fragments(
        _public_field_names(TaskIdentity),
        _TASK_FORBIDDEN_FRAGMENTS,
        "TaskIdentity",
    )


def test_receipt_identity_inputs_are_caller_keyed_not_child_derivable():
    """(b) The receipt id needs caller entropy no child side exposes."""

    derive = c2a_contracts.derive_agent_acceptance_receipt_id
    assert _function_parameters(derive) == (
        "idempotency_key",
        "semantic_fingerprint",
    )
    assert typing.get_type_hints(derive)["return"] is str
    _assert_no_fragments(
        _function_parameters(derive),
        _RECEIPT_FORBIDDEN_FRAGMENTS,
        "derive_agent_acceptance_receipt_id",
    )

    fingerprint = c2a_contracts.agent_acceptance_semantic_fingerprint
    assert _function_parameters(fingerprint) == ("task", "result", "checked_at")

    # No child-side contract field carries any idempotency-key or
    # receipt-id spelling, so a child/task/route holder cannot compute
    # the caller's key, the derived receipt id, or the unique receipt.
    child_side_fields = (
        _public_field_names(AgentTask)
        + _public_field_names(TaskIdentity)
        + _public_field_names(AgentRouteSnapshot)
        + _public_field_names(RoutedAgentTask)
        + _public_field_names(SidecarPrepareTaskBindingEvidence)
        + _public_field_names(SidecarPrepareTaskBindingEvidenceBatch)
        + _public_field_names(
            d3a_child_binding_evidence.SidecarChildBindingRowStructure
        )
        + _public_field_names(
            c5c_projection.SidecarStartedChildRoutedAgentTaskProjection
        )
    )
    _assert_no_fragments(
        child_side_fields, ("idempotency", "receipt"), "child-side fields"
    )


def test_c2a_public_read_api_is_identifier_keyed_only():
    """(c) Two identifier-keyed reads; no task/child/list lookup."""

    assert _public_methods(AgentAcceptanceRepository) == frozenset(
        {"accept", "get", "get_by_idempotency_key"}
    )
    assert _method_parameter_names(AgentAcceptanceRepository, "get") == (
        "receipt_id",
    )
    assert _method_parameter_names(
        AgentAcceptanceRepository, "get_by_idempotency_key"
    ) == ("idempotency_key",)
    # Single-value reads only: a receipt or None, never an enumeration.
    assert _method_return_hint(AgentAcceptanceRepository, "get") == (
        AgentAcceptanceReceipt | None
    )
    assert _method_return_hint(
        AgentAcceptanceRepository, "get_by_idempotency_key"
    ) == (AgentAcceptanceReceipt | None)
    _assert_no_fragments(
        tuple(_public_methods(AgentAcceptanceRepository)),
        ("task", "child", "job", "route", "list", "find", "search"),
        "AgentAcceptanceRepository methods",
    )


def test_c2b_values_bind_receipt_and_output_only():
    """(d) Publication connects a receipt's output to paths, nothing else."""

    _assert_closed_fields(AgentPublicationRequestV1, _PUBLICATION_REQUEST_FIELDS)
    _assert_closed_fields(AgentPublicationIntent, _PUBLICATION_INTENT_FIELDS)
    _assert_closed_fields(AgentPublicationCommit, _PUBLICATION_COMMIT_FIELDS)
    _assert_closed_fields(AgentPublicationRecord, _PUBLICATION_RECORD_FIELDS)
    for cls in (
        AgentPublicationRequestV1,
        AgentPublicationIntent,
        AgentPublicationCommit,
        AgentPublicationRecord,
    ):
        _assert_no_fragments(
            _public_field_names(cls),
            _PUBLICATION_FORBIDDEN_FRAGMENTS,
            cls.__name__,
        )
    # The positive binding that does exist: receipt identity plus the
    # selected output hash, on both the intent and the commit.
    intent_fields = _public_field_names(AgentPublicationIntent)
    commit_fields = _public_field_names(AgentPublicationCommit)
    assert "receipt_id" in intent_fields and "receipt_id" in commit_fields
    assert "receipt_fingerprint" in intent_fields
    assert "receipt_fingerprint" in commit_fields
    assert "selected_output_sha256" in intent_fields
    assert "selected_output_sha256" in commit_fields

    # The intent fingerprint's entire semantic input set is
    # receipt/output/root/target facts — no child, task-spec, or route
    # input exists even to fingerprint.
    fingerprint = c2b_contracts.publication_intent_semantic_fingerprint
    assert frozenset(_function_parameters(fingerprint)) == frozenset(
        {
            "receipt_id",
            "receipt_fingerprint",
            "sources",
            "selected_index",
            "selected_output_ref",
            "selected_output_sha256",
            "root_identity",
            "root_device",
            "root_inode",
            "target_path",
        }
    )
    # The publication id is caller-keyed again: a C2b idempotency key
    # plus the fingerprint, not something a receipt holder derives.
    derive = c2b_contracts.derive_agent_publication_id
    assert _function_parameters(derive) == (
        "idempotency_key",
        "semantic_fingerprint",
    )
    assert typing.get_type_hints(derive)["return"] is str


def test_c2b_public_read_api_is_single_record_and_child_association_free():
    """(e) Publication-id reads plus the one exact receipt/output pair.

    The f1a slice (``docs/architecture/2026-10-24-v3-04v3f1a-c2b-
    receipt-keyed-publication-read-adr.md``) added exactly one
    receipt/output-keyed record lookup beside the publication-id
    reads: a single-record handoff over the immutable
    ``UNIQUE (receipt_id, selected_output_ref)`` intent edge — never
    an enumeration, never a task/child lookup, and never a child
    association claim. The f1b2 slice (``docs/architecture/
    2026-10-24-v3-04v3f1b2-c2b-current-target-inspection-adr.md``)
    added exactly one bool-only current-target observation keyed by
    the same pair: it returns one fixed value-free fact and no record,
    list, or child surface.
    """

    assert _public_methods(AgentPublicationRepository) == frozenset(
        {
            "publish",
            "recover",
            "get",
            "get_by_receipt_output",
            "inspect_current_target_by_receipt_output",
        }
    )
    for name in ("get", "recover"):
        assert _method_parameter_names(AgentPublicationRepository, name) == (
            "publication_id",
        )
        assert _method_return_hint(AgentPublicationRepository, name) == (
            AgentPublicationRecord | None
        )
    assert _method_parameter_names(
        AgentPublicationRepository, "get_by_receipt_output"
    ) == ("receipt_id", "selected_output_ref")
    assert _method_return_hint(
        AgentPublicationRepository, "get_by_receipt_output"
    ) == (AgentPublicationRecord | None)
    assert _method_parameter_names(
        AgentPublicationRepository, "inspect_current_target_by_receipt_output"
    ) == ("receipt_id", "selected_output_ref")
    assert _method_return_hint(
        AgentPublicationRepository, "inspect_current_target_by_receipt_output"
    ) is bool
    # Single-record reads only: no listing, searching, or task/child
    # lookup exists anywhere on the repository surface.
    _assert_no_fragments(
        tuple(_public_methods(AgentPublicationRepository)),
        ("task", "child", "list", "find", "search"),
        "AgentPublicationRepository methods",
    )


def test_child_side_contracts_prove_binding_route_and_chain_without_receipts():
    """(f) Child↔input↔task-spec↔route is proven; receipts are absent."""

    evidence = SidecarPrepareTaskBindingEvidence
    _assert_closed_fields(evidence, _PREPARE_TASK_BINDING_EVIDENCE_FIELDS)
    evidence_fields = _public_field_names(evidence)
    for bound in ("task_id", "route_id", "route_fingerprint", "task_spec_sha256"):
        assert bound in evidence_fields
    _assert_no_fragments(
        evidence_fields,
        _CHILD_SIDE_FORBIDDEN_FRAGMENTS,
        "SidecarPrepareTaskBindingEvidence",
    )

    batch = SidecarPrepareTaskBindingEvidenceBatch
    _assert_closed_fields(batch, _PREPARE_TASK_BINDING_EVIDENCE_BATCH_FIELDS)
    _assert_no_fragments(
        _public_field_names(batch),
        _CHILD_SIDE_FORBIDDEN_FRAGMENTS,
        "SidecarPrepareTaskBindingEvidenceBatch",
    )

    record = SidecarPrepareTaskBindingEvidenceRecord
    _assert_closed_fields(record, _PREPARE_TASK_BINDING_EVIDENCE_RECORD_FIELDS)
    _assert_no_fragments(
        _public_field_names(record),
        _CHILD_SIDE_FORBIDDEN_FRAGMENTS,
        "SidecarPrepareTaskBindingEvidenceRecord",
    )

    binding_row = d3a_child_binding_evidence.SidecarChildBindingRowStructure
    _assert_closed_fields(binding_row, _BINDING_ROW_FIELDS)
    assert "child_job_id" in _public_field_names(binding_row)
    assert "child_input_hash" in _public_field_names(binding_row)
    _assert_no_fragments(
        _public_field_names(binding_row),
        _CHILD_SIDE_FORBIDDEN_FRAGMENTS,
        "SidecarChildBindingRowStructure",
    )

    projection = c5c_projection.SidecarStartedChildRoutedAgentTaskProjection
    _assert_closed_fields(projection, _PROJECTION_RESULT_FIELDS)
    projection_fields = _public_field_names(projection)
    assert "routed_task" in projection_fields
    assert "task_spec_sha256" in projection_fields
    _assert_no_fragments(
        projection_fields,
        _PROJECTION_FORBIDDEN_FRAGMENTS,
        "SidecarStartedChildRoutedAgentTaskProjection",
    )

    _assert_closed_fields(AgentRouteSnapshot, _ROUTE_SNAPSHOT_FIELDS)
    assert "route_fingerprint" in _public_field_names(AgentRouteSnapshot)
    _assert_no_fragments(
        _public_field_names(AgentRouteSnapshot),
        _ROUTE_FORBIDDEN_FRAGMENTS,
        "AgentRouteSnapshot",
    )
    routed_fields = _public_field_names(RoutedAgentTask)
    assert routed_fields == ("snapshot", "task")
    _assert_no_fragments(routed_fields, _ROUTE_FORBIDDEN_FRAGMENTS, "RoutedAgentTask")


def test_c5b_lineage_verifier_surface_is_store_occurrence_and_root_only():
    """The read-only c5b lineage verifier holds no receipt lookup.

    Its module defines exactly one public name — the verifier — whose
    signature takes a store and an occurrence id plus one keyword-only
    private child-input root and returns the typed evidence record:
    a single occurrence-scoped read, never a receipt, publication, or
    any other association lookup.
    """

    assert _module_defined_public_names(c5b_lineage) == (
        "verify_sidecar_prepare_task_binding_evidence_lineage",
    )
    signature = inspect.signature(
        verify_sidecar_prepare_task_binding_evidence_lineage
    )
    parameters = signature.parameters
    assert tuple(parameters) == ("store", "occurrence_id", "root")
    assert parameters["root"].kind is inspect.Parameter.KEYWORD_ONLY
    _assert_no_fragments(
        tuple(parameters),
        ("receipt", "idempotency", "acceptance", "publication"),
        "lineage verifier parameters",
    )
    hints = typing.get_type_hints(
        verify_sidecar_prepare_task_binding_evidence_lineage
    )
    assert hints["return"] is SidecarPrepareTaskBindingEvidenceRecord


def test_no_registered_contract_module_expresses_the_association():
    """No module-defined public name binds receipt to child/route or
    child to receipt/acceptance/publication — the association exists
    in no registered pure contract module."""

    expectations = (
        (c2a_contracts, ("child", "job", "route", "binding")),
        (c2b_contracts, ("child", "job", "route", "task", "binding")),
        (c5b_prepare_evidence, _CHILD_SIDE_FORBIDDEN_FRAGMENTS),
        (d3a_child_binding_evidence, _CHILD_SIDE_FORBIDDEN_FRAGMENTS),
        (c5c_projection, _CHILD_SIDE_FORBIDDEN_FRAGMENTS),
        (agent_routing, ("receipt", "acceptance", "publication", "child", "job")),
        (agent_contracts, ("receipt", "acceptance", "publication", "child", "job")),
    )
    for module, fragments in expectations:
        names = _module_defined_public_names(module)
        _assert_no_fragments(names, fragments, module.__name__)
        assert not any("association" in name for name in names), module.__name__

    # The characterized contract types and identity functions are the
    # modules' own registered public surface (no private codec names).
    assert set(
        {
            "AgentAcceptanceReceipt",
            "derive_agent_acceptance_receipt_id",
            "agent_acceptance_semantic_fingerprint",
            "decode_agent_acceptance_receipt",
            "encode_agent_acceptance_payload",
        }
    ) <= set(_module_defined_public_names(c2a_contracts))
    assert set(
        {
            "AgentPublicationRequestV1",
            "AgentPublicationIntent",
            "AgentPublicationCommit",
            "AgentPublicationRecord",
            "derive_agent_publication_id",
            "publication_intent_semantic_fingerprint",
            "build_publication_intent",
        }
    ) <= set(_module_defined_public_names(c2b_contracts))
    assert set(
        {
            "SidecarPrepareTaskBindingEvidence",
            "SidecarPrepareTaskBindingEvidenceBatch",
            "SidecarPrepareTaskBindingEvidenceRecord",
        }
    ) <= set(_module_defined_public_names(c5b_prepare_evidence))
    assert set(
        {
            "SidecarChildBindingCanonicalPayload",
            "SidecarChildBindingRowStructure",
            "SidecarChildBindingEvidenceStructure",
            "validate_sidecar_child_binding_evidence_rows",
            "encode_sidecar_child_binding_envelope",
        }
    ) <= set(_module_defined_public_names(d3a_child_binding_evidence))
    assert set(
        {
            "SidecarStartedChildRoutedAgentTaskProjection",
            "SidecarChildRoutedTaskProjectionRejection",
            "project_started_sidecar_child_routed_agent_task",
        }
    ) <= set(_module_defined_public_names(c5c_projection))


def test_referenced_behavioral_suites_exist():
    """The suites holding each side's behavioral proof exist on disk.

    They are referenced, never executed: the POSIX-only store scenes
    stay in their own suites and this characterization remains
    store-free on every platform including Windows.
    """

    suite_directory = Path(__file__).resolve().parent
    for suite in _REFERENCED_SUITES:
        assert (suite_directory / suite).is_file(), suite
