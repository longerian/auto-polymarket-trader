"""V3-02A: pure error-taxonomy contracts (trader/jobs/).

Coverage for the smallest V3-02 slice: the exact ``ErrorClass``/
``ErrorScope`` vocabularies, the frozen/slots ``ErrorClassification``
pairing one actual member of each (fail-closed on direct construction —
raw lowercase strings, cross-enum members, member names, None, bool,
and int inputs are rejected with no coercion, and both fields are
required with no defaults; the rejection messages are fixed text naming
only the expected member type and never echo the supplied value, so a
mistyped secret-like payload cannot leak into logs), the full 8x5
class/scope matrix — including
``REMOTE_STATE_UNKNOWN`` + ``SYSTEM`` for #127 evidence — with no
forbidden combination, the descriptive-evidence-only boundary (no pair
exposes any retry/halt/backoff/terminal/execution/message surface), and
the AST dependency boundary: ``trader/jobs`` imports nothing beyond the
exact stdlib allowlist and its own modules — proven by a synthetic
rejected ``trader.execution``/``trader.domain`` import and by
``from trader import <module>`` root aliases that cannot smuggle a
submodule past the scanner — the errors module exposes exactly the
three contract names, and no V2 production module imports
``trader.jobs``.

The taxonomy itself grants no account-halt, retry, or scheduling
authority (#120/#127/#131); the V3-02B1 immutable DomainJob snapshot
contracts (covered by test_v3_jobs_domain_job.py) and the V3-02B2
pure lifecycle transition kernel (covered by
test_v3_jobs_transitions.py) extend the package without touching the
taxonomy surface, and persistence and V2 adapters stay pending
(V3-02C+). No production behavior changes.
"""

import ast
import dataclasses
from enum import StrEnum
from pathlib import Path

import pytest

from trader.jobs import ErrorClass, ErrorClassification, ErrorScope

EXPECTED_ERROR_CLASSES = (
    "transient",
    "deterministic",
    "invalid_output",
    "deadline_expired",
    "remote_state_unknown",
    "auth",
    "quota",
    "internal_invariant",
)
ALL_PAIRS = [
    (error_class, error_scope)
    for error_class in ErrorClass
    for error_scope in ErrorScope
]

# No pair may expose any execution/scheduler/authority surface, and no
# error text field exists in this phase.
FORBIDDEN_SURFACE = (
    "retry retryable should_retry retry_after backoff halt should_halt"
    " open_halt close_halt resume terminal is_terminal fatal action"
    " execute submit reschedule deadline authority authorize classify"
    " from_exception from_message message detail last_error"
).split()


def test_error_class_vocabulary_is_exact():
    assert issubclass(ErrorClass, StrEnum)
    assert [member.value for member in ErrorClass] == list(
        EXPECTED_ERROR_CLASSES
    )
    assert len(ErrorClass) == 8
    assert ErrorClass.REMOTE_STATE_UNKNOWN == "remote_state_unknown"


def test_error_scope_vocabulary_is_exact():
    assert issubclass(ErrorScope, StrEnum)
    assert [member.value for member in ErrorScope] == [
        "task",
        "candidate",
        "occurrence",
        "provider",
        "system",
    ]
    assert len(ErrorScope) == 5
    assert ErrorScope.SYSTEM == "system"


def test_classification_is_frozen_slots_with_exactly_two_fields():
    assert ErrorClassification.__dataclass_params__.frozen is True
    assert ErrorClassification.__slots__ == ("error_class", "error_scope")
    assert [field.name for field in dataclasses.fields(ErrorClassification)] == [
        "error_class",
        "error_scope",
    ]
    for field in dataclasses.fields(ErrorClassification):
        assert field.default is dataclasses.MISSING
        assert field.default_factory is dataclasses.MISSING

    evidence = ErrorClassification(
        error_class=ErrorClass.TRANSIENT, error_scope=ErrorScope.TASK
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        evidence.error_class = ErrorClass.AUTH
    # Unknown attributes cannot be attached either; slots+frozen raises
    # TypeError here (the generated setattr falls through to a stale
    # super() binding), which still proves the record is closed.
    with pytest.raises((AttributeError, TypeError)):
        evidence.detail = "must not be attachable"
    with pytest.raises(TypeError, match="missing 2 required positional"):
        ErrorClassification()


@pytest.mark.parametrize(("error_class", "error_scope"), ALL_PAIRS)
def test_every_class_scope_pair_constructs_and_round_trips(
    error_class, error_scope
):
    evidence = ErrorClassification(error_class=error_class, error_scope=error_scope)

    assert evidence.error_class is error_class
    assert evidence.error_scope is error_scope


def test_remote_state_unknown_with_system_is_representable_evidence():
    evidence = ErrorClassification(
        error_class=ErrorClass.REMOTE_STATE_UNKNOWN, error_scope=ErrorScope.SYSTEM
    )
    same = ErrorClassification(
        error_class=ErrorClass.REMOTE_STATE_UNKNOWN, error_scope=ErrorScope.SYSTEM
    )

    assert evidence == same
    assert hash(evidence) == hash(same)


def test_no_pair_grants_execution_scheduler_or_halt_authority():
    for error_class, error_scope in ALL_PAIRS:
        evidence = ErrorClassification(
            error_class=error_class, error_scope=error_scope
        )
        assert {name for name in dir(evidence) if not name.startswith("_")} == {
            "error_class",
            "error_scope",
        }
        for name in FORBIDDEN_SURFACE:
            assert not hasattr(evidence, name)

    public_class = {
        name for name in vars(ErrorClassification) if not name.startswith("__")
    }
    assert public_class == {"error_class", "error_scope"}
    for name in FORBIDDEN_SURFACE:
        assert not hasattr(ErrorClassification, name)


@pytest.mark.parametrize(
    ("error_class", "error_scope"),
    [
        ("transient", ErrorScope.TASK),
        (ErrorClass.TRANSIENT, "task"),
        ("remote_state_unknown", "system"),
        ("TRANSIENT", ErrorScope.TASK),
        ("", ErrorScope.TASK),
        (None, ErrorScope.TASK),
        (ErrorClass.TRANSIENT, None),
        (True, ErrorScope.TASK),
        (ErrorClass.TRANSIENT, 1),
        (0, ErrorScope.SYSTEM),
        (ErrorScope.PROVIDER, ErrorScope.TASK),
        (ErrorClass.AUTH, ErrorClass.QUOTA),
    ],
)
def test_direct_construction_fails_closed_without_coercion(
    error_class, error_scope
):
    with pytest.raises(ValueError):
        ErrorClassification(error_class=error_class, error_scope=error_scope)


# Synthetic stand-ins shaped like the real secret-bearing payloads a
# mistyped caller could pass (API key, provider auth header). Distinctive
# markers so absence from the message is a meaningful assertion.
SECRET_LIKE_ERROR_CLASS = "sk-live-v3tax-0f1e2d3c-SECRET-never-log-me"
SECRET_LIKE_ERROR_SCOPE = "Bearer polymarket-live-payload-97531-SECRET-never-log-me"


def test_rejection_messages_are_fixed_text_that_never_echo_error_class():
    with pytest.raises(ValueError) as excinfo:
        ErrorClassification(
            error_class=SECRET_LIKE_ERROR_CLASS, error_scope=ErrorScope.TASK
        )

    assert str(excinfo.value) == "error_class must be an ErrorClass member"
    assert SECRET_LIKE_ERROR_CLASS not in str(excinfo.value)
    assert "SECRET" not in str(excinfo.value)


def test_rejection_messages_are_fixed_text_that_never_echo_error_scope():
    with pytest.raises(ValueError) as excinfo:
        ErrorClassification(
            error_class=ErrorClass.TRANSIENT, error_scope=SECRET_LIKE_ERROR_SCOPE
        )

    assert str(excinfo.value) == "error_scope must be an ErrorScope member"
    assert SECRET_LIKE_ERROR_SCOPE not in str(excinfo.value)
    assert "SECRET" not in str(excinfo.value)


def test_package_exports_exactly_the_contract_surface():
    import trader.jobs
    import trader.jobs.errors

    # V3-02B1 extends the package with the immutable job snapshot
    # contracts, V3-02B2 with the pure lifecycle transition kernel,
    # V3-04V1 with the pure daily-review sidecar occurrence/checkpoint
    # contracts, and V3-04V3a with the pure deterministic continuation
    # projection; the error-taxonomy surface itself is unchanged.
    assert sorted(trader.jobs.__all__) == [
        "AcceptSidecarPrepareManifestCommand",
        "DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION",
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT",
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION",
        "DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION",
        "DAILY_REVIEW_SIDECAR_JOB_TYPE",
        "DailyReviewSidecarContinuationProjection",
        "DailyReviewSidecarOccurrence",
        "DailyReviewSidecarPrepareManifest",
        "DomainJob",
        "ErrorClass",
        "ErrorClassification",
        "ErrorScope",
        "IllegalEdgeRejection",
        "JobIdentity",
        "JobStatus",
        "JobSubjectType",
        "JobTransition",
        "JobTransitionKind",
        "JobTransitionRejection",
        "JobTransitionResult",
        "SIDECAR_CHECKPOINT_SCHEMA_VERSION",
        "SIDECAR_CHECKPOINT_SEQUENCE",
        "SIDECAR_OCCURRENCE_SCHEMA_VERSION",
        "SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX",
        "SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA",
        "SIDECAR_PREPARE_JUDGE_A_ROLE",
        "SIDECAR_PREPARE_JUDGE_B_ROLE",
        "SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA",
        "SIDECAR_PREPARE_MANIFEST_ID_PREFIX",
        "SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA",
        "SIDECAR_PREPARE_ROUTE_ID_PREFIX",
        "SIDECAR_PREPARE_ROUTE_ID_SCHEMA",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA",
        "SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA",
        "SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX",
        "SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA",
        "SidecarCheckpointCommand",
        "SidecarCheckpointKind",
        "SidecarCheckpointProgress",
        "SidecarCheckpointRecord",
        "SidecarContinuationAction",
        "SidecarContinuationReason",
        "SidecarEvidenceRef",
        "SidecarOperationalPrerequisite",
        "SidecarPhase",
        "SidecarPrepareBlindPacketRef",
        "SidecarPrepareInputRef",
        "SidecarPrepareManifestRecord",
        "SidecarPrepareOutputExpectation",
        "SidecarPrepareRouteRef",
        "SidecarPrepareTask",
        "SidecarPrepareTaskBindingEvidence",
        "SidecarPrepareTaskBindingEvidenceBatch",
        "SidecarPrepareTaskBindingEvidenceRecord",
        "SidecarPrepareTaskInputRef",
        "SidecarPrepareWorkItem",
        "SidecarPrepareWorkPlanRef",
        "StaleAttemptRejection",
        "TransitionInvariantRejection",
        "apply_job_transition",
        "build_daily_review_sidecar_prepare_manifest",
        "build_sidecar_prepare_task_binding_evidence",
        "derive_sidecar_prepare_blind_packet_id",
        "derive_sidecar_prepare_manifest_id",
        "derive_sidecar_prepare_route_id",
        "derive_sidecar_prepare_task_binding_evidence_id",
        "derive_sidecar_prepare_work_plan_id",
        "project_daily_review_sidecar_continuation",
        "require_sidecar_parent_contract",
        "sidecar_boundary_for_sequence",
        "sidecar_prepare_manifest_payload",
        "sidecar_prepare_manifest_payload_json",
        "sidecar_prepare_task_binding_evidence_payload_json",
        "sidecar_prepare_task_spec_sha256",
    ]
    # The package namespace carries exactly the contracts plus
    # the unavoidable submodule bindings Python adds for its modules.
    package_public = {
        name for name in vars(trader.jobs) if not name.startswith("_")
    }
    assert package_public - {
        "errors",
        "job",
        "job_transitions",
        "daily_review_sidecar",
        "daily_review_sidecar_continuation",
        "daily_review_sidecar_prepare",
        "daily_review_sidecar_prepare_evidence",
        # Narrowly extended (V3-04V3g1): the pure semantic outcome
        # contract module binds its own submodule name once imported;
        # its public names stay outside the package exports.
        "sidecar_semantic_outcome",
    } == {
        "AcceptSidecarPrepareManifestCommand",
        "DAILY_REVIEW_PREPARE_MANIFEST_SCHEMA_VERSION",
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT",
        "DAILY_REVIEW_PREPARE_PRODUCER_CONTRACT_VERSION",
        "DAILY_REVIEW_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA_VERSION",
        "DAILY_REVIEW_SIDECAR_JOB_TYPE",
        "DailyReviewSidecarContinuationProjection",
        "DailyReviewSidecarOccurrence",
        "DailyReviewSidecarPrepareManifest",
        "DomainJob",
        "ErrorClass",
        "ErrorClassification",
        "ErrorScope",
        "IllegalEdgeRejection",
        "JobIdentity",
        "JobStatus",
        "JobSubjectType",
        "JobTransition",
        "JobTransitionKind",
        "JobTransitionRejection",
        "JobTransitionResult",
        "SIDECAR_CHECKPOINT_SCHEMA_VERSION",
        "SIDECAR_CHECKPOINT_SEQUENCE",
        "SIDECAR_OCCURRENCE_SCHEMA_VERSION",
        "SIDECAR_PREPARE_BLIND_PACKET_ID_PREFIX",
        "SIDECAR_PREPARE_BLIND_PACKET_ID_SCHEMA",
        "SIDECAR_PREPARE_JUDGE_A_ROLE",
        "SIDECAR_PREPARE_JUDGE_B_ROLE",
        "SIDECAR_PREPARE_MANIFEST_IDENTITY_SCHEMA",
        "SIDECAR_PREPARE_MANIFEST_ID_PREFIX",
        "SIDECAR_PREPARE_MANIFEST_SEMANTIC_SCHEMA",
        "SIDECAR_PREPARE_ROUTE_ID_PREFIX",
        "SIDECAR_PREPARE_ROUTE_ID_SCHEMA",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_PREFIX",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_ID_SCHEMA",
        "SIDECAR_PREPARE_TASK_BINDING_EVIDENCE_SCHEMA",
        "SIDECAR_PREPARE_TASK_SPEC_PAYLOAD_SCHEMA",
        "SIDECAR_PREPARE_WORK_PLAN_ID_PREFIX",
        "SIDECAR_PREPARE_WORK_PLAN_ID_SCHEMA",
        "SidecarCheckpointCommand",
        "SidecarCheckpointKind",
        "SidecarCheckpointProgress",
        "SidecarCheckpointRecord",
        "SidecarContinuationAction",
        "SidecarContinuationReason",
        "SidecarEvidenceRef",
        "SidecarOperationalPrerequisite",
        "SidecarPhase",
        "SidecarPrepareBlindPacketRef",
        "SidecarPrepareInputRef",
        "SidecarPrepareManifestRecord",
        "SidecarPrepareOutputExpectation",
        "SidecarPrepareRouteRef",
        "SidecarPrepareTask",
        "SidecarPrepareTaskBindingEvidence",
        "SidecarPrepareTaskBindingEvidenceBatch",
        "SidecarPrepareTaskBindingEvidenceRecord",
        "SidecarPrepareTaskInputRef",
        "SidecarPrepareWorkItem",
        "SidecarPrepareWorkPlanRef",
        "StaleAttemptRejection",
        "TransitionInvariantRejection",
        "apply_job_transition",
        "build_daily_review_sidecar_prepare_manifest",
        "build_sidecar_prepare_task_binding_evidence",
        "derive_sidecar_prepare_blind_packet_id",
        "derive_sidecar_prepare_manifest_id",
        "derive_sidecar_prepare_route_id",
        "derive_sidecar_prepare_task_binding_evidence_id",
        "derive_sidecar_prepare_work_plan_id",
        "project_daily_review_sidecar_continuation",
        "require_sidecar_parent_contract",
        "sidecar_boundary_for_sequence",
        "sidecar_prepare_manifest_payload",
        "sidecar_prepare_manifest_payload_json",
        "sidecar_prepare_task_binding_evidence_payload_json",
        "sidecar_prepare_task_spec_sha256",
    }
    # The error-taxonomy module still defines exactly its three
    # contracts; imported helpers (the dataclass decorator) are
    # implementation details.
    defined = {
        name
        for name, obj in vars(trader.jobs.errors).items()
        if not name.startswith("_")
        and getattr(obj, "__module__", None) == "trader.jobs.errors"
    }
    assert defined == {"ErrorClass", "ErrorClassification", "ErrorScope"}


JOBS_PACKAGE_DIR = Path("trader", "jobs")
ALLOWED_STDLIB_IMPORTS = frozenset(
    {"__future__", "dataclasses", "datetime", "enum", "hashlib", "json"}
)
ALLOWED_JOBS_IMPORTS = frozenset(
    {
        "trader.jobs",
        "trader.jobs.errors",
        "trader.jobs.job",
        "trader.jobs.job_transitions",
        # Narrowly extended (V3-04V1) to recognize the own-package pure
        # daily-review sidecar occurrence/checkpoint contracts.
        "trader.jobs.daily_review_sidecar",
        # Narrowly extended (V3-04V3a) to recognize the own-package pure
        # deterministic sidecar continuation projection.
        "trader.jobs.daily_review_sidecar_continuation",
        # Narrowly extended (V3-04V3c1) to recognize the own-package
        # pure daily-review PREPARE manifest contracts, and
        # (V3-04V3d4c5b) the own-package pure source-bound PREPARE
        # task-binding evidence contracts.
        "trader.jobs.daily_review_sidecar_prepare",
        "trader.jobs.daily_review_sidecar_prepare_evidence",
    }
)
FORBIDDEN_IMPORT_ROOTS = (
    "trader.execution",
    "trader.auto_execution",
    "trader.automation",
    "trader.operations",
    "trader.net_recovery",
    "trader.recovery_dispatch",
    "trader.cli",
    "trader.domain",
    "trader.persistence",
    "trader.compat",
)
# ``from trader import x`` may bind the ``trader.x`` submodule rather
# than a root-package attribute, so the scanner must record such
# aliases or the boundary could be evaded through the root package.
ROOT_PACKAGE = "trader"


def test_jobs_imports_stay_within_the_exact_stdlib_boundary():
    jobs_root = Path(__file__).resolve().parents[1] / JOBS_PACKAGE_DIR
    paths = sorted(jobs_root.glob("*.py"))
    assert {
        "__init__.py",
        "errors.py",
        "job.py",
        "job_transitions.py",
        "daily_review_sidecar.py",
        "daily_review_sidecar_prepare.py",
        "daily_review_sidecar_prepare_evidence.py",
    } <= {path.name for path in paths}

    violations: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        violations.extend(
            _import_violations(path.name, _imported_modules("trader.jobs", tree))
        )

    assert violations == []


def test_boundary_rejects_production_and_domain_imports_synthetic():
    # Synthetic proof that the exact allowlist cannot be evaded: the two
    # permitted stdlib modules pass while execution/domain/third-party
    # imports are rejected.
    tree = ast.parse(
        "from dataclasses import dataclass\n"
        "import trader.execution\n"
        "from trader.domain.candidate import Candidate\n"
        "import requests\n"
    )

    violations = _import_violations(
        "synthetic_jobs.py", _imported_modules("trader.jobs", tree)
    )

    assert violations == [
        "synthetic_jobs.py: unexpected import requests",
        "synthetic_jobs.py: forbidden import trader.domain.candidate",
        "synthetic_jobs.py: forbidden import trader.execution",
    ]


def test_boundary_cannot_be_evaded_by_root_package_from_imports():
    # Regression: ``from trader import x`` used to record only the
    # ``trader`` root, so a V2 module could import the jobs package and
    # a jobs module could import a forbidden production root through a
    # bare alias. Both forms must resolve to the aliased submodule.
    v2_names = _imported_modules("trader", ast.parse("from trader import jobs"))
    assert v2_names == {"trader", "trader.jobs"}

    jobs_names = _imported_modules(
        "trader.jobs", ast.parse("from trader import execution")
    )
    assert jobs_names == {"trader", "trader.execution"}
    assert _import_violations("synthetic_jobs.py", jobs_names) == [
        "synthetic_jobs.py: unexpected import trader",
        "synthetic_jobs.py: forbidden import trader.execution",
    ]

    # Stdlib and nested from-imports bind names inside an
    # already-recorded module and stay unexpanded.
    normal_names = _imported_modules(
        "trader.jobs",
        ast.parse(
            "from dataclasses import dataclass\n"
            "from trader.jobs.errors import ErrorClassification\n"
        ),
    )
    assert normal_names == {"dataclasses", "trader.jobs.errors"}


V3_PACKAGES = {"application", "compat", "domain", "jobs", "persistence"}
V2_COMPOSITION_ROOTS = {
    "cli.py",
    "operations.py",
    "automation.py",
    "storage.py",
    "execution.py",
    "approvals.py",
}


def test_no_v2_production_module_imports_jobs():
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
        for name in sorted(_imported_modules(package, tree)):
            if name == "trader.jobs" or name.startswith("trader.jobs."):
                violations.append(f"{path}: imports {name}")

    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(root_entry.read_text(encoding="utf-8"), filename="trader.py")
    for name in sorted(_imported_modules("trader", tree)):
        if name == "trader.jobs" or name.startswith("trader.jobs."):
            violations.append(f"{root_entry}: imports {name}")

    assert V2_COMPOSITION_ROOTS <= scanned
    assert violations == []


def _root_matches(name: str, roots: tuple[str, ...]) -> bool:
    return any(name == root or name.startswith(root + ".") for root in roots)


def _import_violations(filename: str, names: set[str]) -> list[str]:
    """Classify one module's imports against the boundary rules.

    Forbidden V2 production and V3 sibling roots fail first; every other
    ``trader`` import must be the package's own module; everything else
    must be one of the exact allowed stdlib modules.
    """

    violations: list[str] = []
    for name in sorted(names):
        if _root_matches(name, FORBIDDEN_IMPORT_ROOTS):
            violations.append(f"{filename}: forbidden import {name}")
        elif name.startswith("trader"):
            if name not in ALLOWED_JOBS_IMPORTS:
                violations.append(f"{filename}: unexpected import {name}")
        elif name not in ALLOWED_STDLIB_IMPORTS:
            violations.append(f"{filename}: unexpected import {name}")
    return violations


def _imported_modules(package: str, tree: ast.Module) -> set[str]:
    """Collect every module path the tree's import statements can bind."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _absolute_from_target(package, node)
            if target is None:
                continue
            names.add(target)
            if target == ROOT_PACKAGE:
                # An alias imported directly from the root package may
                # bind a submodule (``from trader import jobs`` is
                # statically indistinguishable from a root-attribute
                # import), so record each alias as a module path.
                names.update(f"{target}.{alias.name}" for alias in node.names)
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
