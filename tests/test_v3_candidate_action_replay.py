"""V3-09A3: single-source candidate required-action replay tests.

Frozen synthetic ``tmp_path`` coverage of the revised slice: the byte
decision entry that decodes its only business input once and projects
the decoded value once before any fallible evidence operation; the
typed capture-failure surface that always keeps the computed action and
an explicitly absent reference; verbatim byte binding with noncanonical
whitespace; idempotent redecide and rival-bytes poisoning; offline
replay through one concrete internally constructed reader with the
grade derived from the same verified envelope; strict rejections
(duplicate JSON keys at any nesting, non-UTF-8, unpaired surrogates,
ambiguous or submicrosecond instants, out-of-vocabulary recorded
actions, snapshot context beyond the pre-match field set); identity,
cutoff, and item-time relationships including the schema observation
instant; the frozen seven-state policy pin downgrading capture and
replay under semantic drift, table widening, or a tampered pin; and
verification failures — including raw ``OSError``/``ValueError``
escaping store construction, submit, read, or a null-byte root — as
fixed safe insufficient outcomes that echo no path or input. Every
literal is fixed and synthetic; no DB, network, git, producer runtime,
model call, or production data participates, and L-014 stays
incomplete.
"""

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

import trader.decision_evidence_store as store_module
import trader.domain.candidate_actions as candidate_actions_module
from trader.agents.contracts import ArtifactRef
from trader.application import candidate_action_replay as module
from trader.application.candidate_action_replay import (
    CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
    CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
    CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
    CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
    PRE_MATCH_CANDIDATE_STATES,
    PRE_MATCH_REQUIRED_ACTIONS,
    REASON_ACTION_REJECTED,
    REASON_DIVERGED,
    REASON_IDENTITY_MISBOUND,
    REASON_INPUT_REJECTED,
    REASON_ITEM_TIMES,
    REASON_POLICY_DRIFT,
    REASON_POST_CUTOFF,
    REASON_UNSUPPORTED_CODE_REVISION,
    REASON_UNSUPPORTED_CONTENT_PROFILE,
    REASON_VERIFICATION_FAILED,
    SUPPORTED_CODE_REVISIONS,
    CandidateActionCaptureFailureKind,
    CandidateActionCaptureRequest,
    CandidateActionReplayStatus,
    candidate_action_decision_id,
    decide_candidate_required_action,
    decode_pre_match_candidate_input,
    render_pre_match_candidate_input,
    replay_candidate_action_decision,
)
from trader.decision_evidence import (
    DecisionEvidenceItem,
    DecisionEvidenceRole,
    DecisionIdentity,
    seal_decision_evidence,
)
from trader.decision_evidence_store import (
    DecisionEvidenceReference,
    DecisionEvidenceStore,
    DecisionEvidenceStoreReader,
    ReplayMode,
    decision_identity_key,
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
)

SUPPORTED_REVISION = next(iter(SUPPORTED_CODE_REVISIONS))
OTHER_REVISION = "f" * 64

CREATED_AT = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
UPDATED_AT = datetime(2026, 12, 9, 8, 30, 0, 250000, tzinfo=UTC)
OBSERVED_AT = datetime(2026, 12, 9, 11, 50, tzinfo=UTC)
CONSUMED_AT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
BEIJING = timezone(timedelta(hours=8))


def _identity(**overrides: object) -> CandidateIdentity:
    fields: dict[str, object] = {
        "candidate_id": "cand-09a3",
        "workflow_id": "wf-09a3",
        "candidate_key": "key-09a3",
        "market_id": "mkt-09a3",
        "event_id": None,
    }
    fields.update(overrides)
    return CandidateIdentity(**fields)  # type: ignore[arg-type]


def _candidate(
    state: CandidateState = CandidateState.DISCOVERED,
    *,
    key: str = "key-09a3",
    version: int = 0,
    identity: CandidateIdentity | None = None,
    updated_at: datetime = UPDATED_AT,
    strategy_id: str | None = None,
) -> Candidate:
    return Candidate(
        identity=identity if identity is not None else _identity(candidate_key=key),
        state=state,
        version=version,
        created_at=CREATED_AT,
        updated_at=updated_at,
        strategy_id=strategy_id,
    )


def _uncandidate(**overrides: object) -> Candidate:
    """A structurally complete Candidate that bypasses domain validation.

    Only for rejection fixtures: combinations the public constructor
    itself refuses (a pre-match state carrying terminal or approval
    context) must still be rejected by the renderer, never rendered
    with that context silently dropped.
    """

    fields: dict[str, object] = {
        "identity": _identity(),
        "state": CandidateState.DISCOVERED,
        "version": 0,
        "created_at": CREATED_AT,
        "updated_at": UPDATED_AT,
        "terminal_reason": None,
        "strategy_id": None,
        "approval_fingerprint": None,
    }
    fields.update(overrides)
    instance = object.__new__(Candidate)
    for name, value in fields.items():
        object.__setattr__(instance, name, value)
    return instance


def _request(root: Path, **overrides: object) -> CandidateActionCaptureRequest:
    fields: dict[str, object] = {
        "root": root,
        "code_revision": SUPPORTED_REVISION,
        "consumed_at": CONSUMED_AT,
        "observed_at": OBSERVED_AT,
    }
    fields.update(overrides)
    return CandidateActionCaptureRequest(**fields)  # type: ignore[arg-type]


def _decide(
    root: Path,
    candidate: Candidate | None = None,
    *,
    input_bytes: bytes | None = None,
    **capture_overrides: object,
) -> object:
    candidate = candidate if candidate is not None else _candidate()
    if input_bytes is None:
        input_bytes = render_pre_match_candidate_input(candidate)
    return decide_candidate_required_action(
        input_bytes, capture=_request(root, **capture_overrides)
    )


def _replay(root: Path, reference: DecisionEvidenceReference) -> object:
    return replay_candidate_action_decision(reference, root)


def _item(
    role: DecisionEvidenceRole,
    ref: str,
    content: bytes,
    observed_at: datetime = OBSERVED_AT,
) -> DecisionEvidenceItem:
    return DecisionEvidenceItem(
        role=role,
        observed_at=observed_at,
        artifact=ArtifactRef(ref=ref, sha256=hashlib.sha256(content).hexdigest()),
        content=content,
    )


def _supported_items(
    input_bytes: bytes,
    action: CandidateRequiredAction,
    *,
    configuration_ref: str = CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
    schema_ref: str = CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
    output_ref: str = CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
    schema_bytes: bytes = CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
    configuration_observed: datetime = OBSERVED_AT,
    schema_observed: datetime = OBSERVED_AT,
    output_observed: datetime = CONSUMED_AT,
) -> tuple[DecisionEvidenceItem, ...]:
    """The exact supported profile, with optional tampering."""

    return (
        _item(
            DecisionEvidenceRole.CONFIGURATION,
            configuration_ref,
            input_bytes,
            configuration_observed,
        ),
        _item(DecisionEvidenceRole.SCHEMA, schema_ref, schema_bytes, schema_observed),
        _item(
            DecisionEvidenceRole.PRODUCER_OUTPUT,
            output_ref,
            json.dumps(
                {"contract_version": 1, "required_action": action.value},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8"),
            output_observed,
        ),
    )


def _seal_record(
    root: Path,
    items: tuple[DecisionEvidenceItem, ...],
    *,
    decision_id: str | None = None,
    code_revision: str = SUPPORTED_REVISION,
) -> DecisionEvidenceReference:
    """Hand-seal and submit one record, returning its external reference."""

    identity = DecisionIdentity(
        decision_id=decision_id or candidate_action_decision_id(_candidate()),
        code_revision=code_revision,
        consumed_at=CONSUMED_AT,
    )
    envelope = seal_decision_evidence(identity, items)
    reference = DecisionEvidenceReference(identity=identity, digest=envelope.digest)
    DecisionEvidenceStore(root).submit(reference, envelope)
    return reference


def _input_document(candidate: Candidate) -> dict:
    """The closed input document shape, mirrored for tamper fixtures."""

    return json.loads(render_pre_match_candidate_input(candidate))


def _render(document: dict, **overrides: object) -> bytes:
    kwargs: dict[str, object] = {
        "sort_keys": True,
        "separators": (",", ":"),
        "ensure_ascii": False,
    }
    kwargs.update(overrides)
    return json.dumps(document, **kwargs).encode("utf-8")  # type: ignore[arg-type]


def _insufficient(result: object, reason: str) -> None:
    assert result.status is CandidateActionReplayStatus.INSUFFICIENT
    assert result.reasons == (reason,)
    assert result.recomputed_action is None
    assert result.recorded_action is None


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "evidence-09a3"


# -- 1. single-source decision entry ------------------------------------------


def test_decide_decodes_and_projects_exactly_once(root: Path, monkeypatch) -> None:
    payload = render_pre_match_candidate_input(_candidate())
    calls = {"decode": 0, "project": 0}
    real_decode = module.decode_pre_match_candidate_input
    real_project = module.project_candidate_required_action

    def counting_decode(payload_bytes: bytes) -> Candidate:
        calls["decode"] += 1
        return real_decode(payload_bytes)

    def counting_project(decoded: Candidate) -> CandidateRequiredAction:
        calls["project"] += 1
        return real_project(decoded)

    monkeypatch.setattr(module, "decode_pre_match_candidate_input", counting_decode)
    monkeypatch.setattr(module, "project_candidate_required_action", counting_project)
    decision = decide_candidate_required_action(payload, capture=_request(root))
    assert calls == {"decode": 1, "project": 1}
    # The direct return value is the projector's own result; the caller
    # never recomputes and no parallel Candidate is accepted.
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_failure is None
    assert decision.already_committed is False
    assert decision.capture_reference.identity.code_revision == SUPPORTED_REVISION

    plain = decide_candidate_required_action(payload)
    assert plain.required_action is CandidateRequiredAction.RESEARCH_T24
    assert plain.capture_reference is None
    assert plain.already_committed is None
    assert plain.capture_failure is None


def test_bad_business_bytes_fail_without_a_decision(root: Path) -> None:
    for payload in (
        bytearray(b"{}"),  # type: ignore[arg-type]
        b"not json",
        b'{"contract_version":1}',
        b'{"contract_version":1,"candidate":null}',
    ):
        with pytest.raises(ValueError):
            decide_candidate_required_action(payload, capture=_request(root))
    # Nothing was constructed or published: the failure predates capture.
    assert not root.exists()


def test_oversized_json_integer_is_a_safe_business_rejection(root: Path) -> None:
    limit = sys.int_info.str_digits_check_threshold
    payload = render_pre_match_candidate_input(_candidate()).replace(
        b'"version":0', b'"version":' + b"1" * (limit + 1)
    )
    previous_limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    try:
        with pytest.raises(
            ValueError, match="^payload JSON integer exceeds the supported limit$"
        ):
            decide_candidate_required_action(payload, capture=_request(root))
    finally:
        sys.set_int_max_str_digits(previous_limit)
    assert not root.exists()


def test_duplicate_json_key_retains_its_safe_rejection() -> None:
    with pytest.raises(ValueError, match="^payload must not repeat a JSON key$"):
        decode_pre_match_candidate_input(b'{"candidate":{"version":0,"version":1}}')


def test_capture_binds_exact_bytes_verbatim_not_reconstructed(
    root: Path, tmp_path: Path
) -> None:
    candidate = _candidate()
    compact = render_pre_match_candidate_input(candidate)
    pretty = _render(_input_document(candidate), indent=2)
    assert pretty != compact
    assert decode_pre_match_candidate_input(pretty) == candidate

    compact_decision = _decide(root, candidate)
    pretty_root = tmp_path / "evidence-09a3-pretty"
    pretty_decision = _decide(pretty_root, candidate, input_bytes=pretty)

    envelope = DecisionEvidenceStoreReader(pretty_root).read(
        pretty_decision.capture_reference
    )
    items = {item.role: item for item in envelope.items}
    assert items[DecisionEvidenceRole.CONFIGURATION].content == pretty
    assert b"research_t24" not in pretty  # result physically separate
    # Noncanonical whitespace is decodable evidence: it replays.
    assert _replay(pretty_root, pretty_decision.capture_reference).status is (
        CandidateActionReplayStatus.MATCH
    )
    # Byte-different renderings are different evidence records.
    assert pretty_decision.capture_reference.digest != (
        compact_decision.capture_reference.digest
    )


def test_every_pre_match_state_decides_captures_and_replays(
    root: Path,
) -> None:
    observed: set[CandidateRequiredAction] = set()
    for state in sorted(PRE_MATCH_CANDIDATE_STATES, key=lambda item: item.value):
        candidate = _candidate(state, key=f"key-{state.value}")
        decision = _decide(root, candidate)
        assert decision.required_action is CANDIDATE_REQUIRED_ACTIONS[state]
        result = _replay(root, decision.capture_reference)
        assert result.status is CandidateActionReplayStatus.MATCH
        assert result.recomputed_action is CANDIDATE_REQUIRED_ACTIONS[state]
        observed.add(result.recomputed_action)
    assert observed == PRE_MATCH_REQUIRED_ACTIONS


def test_decision_id_binding_is_deterministic_and_sensitive() -> None:
    base = _candidate()
    assert candidate_action_decision_id(base) == candidate_action_decision_id(
        _candidate()
    )
    base_id = candidate_action_decision_id(base)
    assert base_id.startswith("candidate-action-required-action:v1:")
    changed = [
        _candidate(version=1),
        _candidate(identity=_identity(candidate_id="other")),
        _candidate(identity=_identity(workflow_id="other")),
        _candidate(identity=_identity(candidate_key="other")),
        _candidate(identity=_identity(market_id="other")),
        _candidate(identity=_identity(event_id="event-09a3")),
    ]
    for candidate in changed:
        assert candidate_action_decision_id(candidate) != base_id


def test_render_rejects_context_beyond_the_pre_match_snapshot() -> None:
    # A nonterminal strategy_id is legal upstream; it is still outside
    # the closed snapshot contract and must be rejected, not dropped.
    with pytest.raises(ValueError):
        render_pre_match_candidate_input(_candidate(strategy_id="strategy-09a3"))
    for overrides in (
        {"terminal_reason": TerminalReason(code="backtest-gap")},
        {"approval_fingerprint": "a" * 64},
    ):
        with pytest.raises(ValueError):
            render_pre_match_candidate_input(_uncandidate(**overrides))


@pytest.mark.parametrize("version", [True, 1.5], ids=["bool", "float"])
def test_render_rejects_noninteger_versions(version: object) -> None:
    candidate = _candidate(version=version)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^version must be a non-negative integer$"):
        render_pre_match_candidate_input(candidate)


def test_render_roundtrips_a_valid_integer_version() -> None:
    candidate = _candidate(version=3)
    payload = render_pre_match_candidate_input(candidate)
    assert decode_pre_match_candidate_input(payload) == candidate


# -- 2. capture failures keep the computed action ------------------------------


@pytest.mark.parametrize("use_subclass", [False, True], ids=["wrong-type", "subclass"])
def test_invalid_capture_request_type_keeps_the_action(
    root: Path, monkeypatch: pytest.MonkeyPatch, use_subclass: bool
) -> None:
    class DerivedCaptureRequest(CandidateActionCaptureRequest):
        pass

    capture: object
    if use_subclass:
        capture = DerivedCaptureRequest(
            root, SUPPORTED_REVISION, CONSUMED_AT, OBSERVED_AT
        )
    else:
        capture = "unexpected capture payload"

    projected = []
    real_project = module.project_candidate_required_action

    def counting_project(candidate: Candidate) -> CandidateRequiredAction:
        projected.append(candidate)
        return real_project(candidate)

    def forbidden_store(*_args: object, **_kwargs: object) -> None:
        pytest.fail("invalid capture request reached the evidence store")

    monkeypatch.setattr(module, "project_candidate_required_action", counting_project)
    monkeypatch.setattr(module, "DecisionEvidenceStore", forbidden_store)
    candidate = _candidate()
    decision = decide_candidate_required_action(
        render_pre_match_candidate_input(candidate),
        capture=capture,  # type: ignore[arg-type]
    )
    assert projected == [candidate]
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.already_committed is None
    assert (
        decision.capture_failure.kind
        is CandidateActionCaptureFailureKind.INVALID_METADATA
    )
    assert (
        decision.capture_failure.detail
        == "capture must be a CandidateActionCaptureRequest"
    )
    assert not root.exists()


@pytest.mark.parametrize(
    ("capture_overrides", "kind"),
    [
        (
            {"code_revision": OTHER_REVISION},
            CandidateActionCaptureFailureKind.INVALID_METADATA,
        ),
        (
            {"code_revision": 7},
            CandidateActionCaptureFailureKind.INVALID_METADATA,
        ),
        (
            {"consumed_at": datetime(2026, 12, 9, 12, 0)},
            CandidateActionCaptureFailureKind.INVALID_METADATA,
        ),
        (
            {"consumed_at": CONSUMED_AT.astimezone(BEIJING)},
            CandidateActionCaptureFailureKind.INVALID_METADATA,
        ),
        (
            {"observed_at": CONSUMED_AT + timedelta(microseconds=1)},
            CandidateActionCaptureFailureKind.INVALID_METADATA,
        ),
        ({}, CandidateActionCaptureFailureKind.POST_CUTOFF),
    ],
    ids=[
        "wrong-revision",
        "non-string-revision",
        "naive-consumed-at",
        "offset-consumed-at",
        "observed-after-consumed",
        "snapshot-after-observed",
    ],
)
def test_capture_metadata_failures_return_action_with_typed_failure(
    root: Path, capture_overrides: dict, kind: CandidateActionCaptureFailureKind
) -> None:
    updated_at = (
        OBSERVED_AT + timedelta(microseconds=1)
        if kind is CandidateActionCaptureFailureKind.POST_CUTOFF
        else UPDATED_AT
    )
    candidate = _candidate(updated_at=updated_at)
    decision = _decide(root, candidate, **capture_overrides)
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.already_committed is None
    assert decision.capture_failure.kind is kind
    assert decision.capture_failure.detail  # fixed text, never bytes
    # Nothing was constructed or published for any metadata failure.
    assert not root.exists()


def test_unopenable_root_is_a_typed_store_open_failure(tmp_path: Path) -> None:
    file_root = tmp_path / "file-root"
    file_root.write_text("occupied", encoding="utf-8")
    decision = decide_candidate_required_action(
        render_pre_match_candidate_input(_candidate()),
        capture=_request(file_root),
    )
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.capture_failure.kind is CandidateActionCaptureFailureKind.STORE_OPEN


def test_null_byte_root_is_a_typed_store_open_failure(tmp_path: Path) -> None:
    decision = decide_candidate_required_action(
        render_pre_match_candidate_input(_candidate()),
        capture=_request(tmp_path / "bad\x00path"),
    )
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.capture_failure.kind is CandidateActionCaptureFailureKind.STORE_OPEN


def test_injected_raw_os_error_on_store_open_is_typed(root: Path, monkeypatch) -> None:
    def injected(*_args: object, **_kwargs: object) -> object:
        raise PermissionError(13, "injected open failure")

    monkeypatch.setattr(store_module, "_open_lock_file", injected)
    decision = _decide(root)
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.capture_failure.kind is CandidateActionCaptureFailureKind.STORE_OPEN
    assert "injected" not in decision.capture_failure.detail


def test_storage_failure_is_a_typed_store_submit_failure(
    root: Path, monkeypatch
) -> None:
    def injected(*_args: object, **_kwargs: object) -> object:
        raise store_module.DecisionEvidenceStoreError("injected staged failure")

    monkeypatch.setattr(store_module, "_write_staged", injected)
    decision = _decide(root)
    monkeypatch.undo()
    assert decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.STORE_SUBMIT
    )
    assert decision.capture_reference is None
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    # The failed capture promised nothing: a clean retry commits and replays.
    retry = _decide(root)
    assert retry.already_committed is False
    assert _replay(root, retry.capture_reference).status is (
        CandidateActionReplayStatus.MATCH
    )


def test_injected_raw_os_error_on_submit_is_typed(root: Path, monkeypatch) -> None:
    def injected(*_args: object, **_kwargs: object) -> object:
        raise OSError("injected submit failure")

    monkeypatch.setattr(store_module, "_write_staged", injected)
    decision = _decide(root)
    assert decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.STORE_SUBMIT
    )
    assert decision.capture_reference is None
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert "injected" not in decision.capture_failure.detail


def test_redecide_is_idempotent_then_rival_bytes_poison(root: Path) -> None:
    candidate = _candidate()
    first = _decide(root, candidate)
    second = _decide(root, candidate)
    assert second.already_committed is True
    assert second.capture_reference == first.capture_reference
    assert second.capture_failure is None

    rival = _render(_input_document(candidate), indent=2)
    rival_decision = _decide(root, candidate, input_bytes=rival)
    assert rival_decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert rival_decision.capture_reference is None
    assert rival_decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.STORE_SUBMIT
    )
    # The conflict poisoned the shared identity: the incumbent record is
    # no longer verifiable evidence.
    _insufficient(_replay(root, first.capture_reference), REASON_VERIFICATION_FAILED)


def test_cutoff_boundary_snapshot_is_accepted(root: Path) -> None:
    at_cutoff = _candidate(updated_at=CONSUMED_AT)
    decision = _decide(root, at_cutoff, observed_at=CONSUMED_AT)
    assert decision.capture_failure is None
    assert _replay(root, decision.capture_reference).status is (
        CandidateActionReplayStatus.MATCH
    )


# -- 3. replay: one read, derived grade, verdicts -------------------------------


def test_replay_reads_exactly_once_through_the_concrete_reader(
    root: Path, monkeypatch
) -> None:
    decision = _decide(root)
    assert module.DecisionEvidenceStoreReader is (
        store_module.DecisionEvidenceStoreReader
    )
    real_reader = module.DecisionEvidenceStoreReader
    reads: list[int] = []

    class CountingReader:
        def __init__(self, root_path: Path) -> None:
            self._reader = real_reader(root_path)

        def read(self, reference: DecisionEvidenceReference) -> object:
            reads.append(1)
            return self._reader.read(reference)

    monkeypatch.setattr(module, "DecisionEvidenceStoreReader", CountingReader)
    matched = _replay(root, decision.capture_reference)
    assert matched.status is CandidateActionReplayStatus.MATCH
    assert matched.readiness.grade is not None
    absent = _replay(
        root,
        DecisionEvidenceReference(
            identity=DecisionIdentity(
                decision_id="decision-09a3-absent",
                code_revision=SUPPORTED_REVISION,
                consumed_at=CONSUMED_AT,
            ),
            digest="0" * 64,
        ),
    )
    assert absent.status is CandidateActionReplayStatus.INSUFFICIENT
    assert reads == [1, 1]  # exactly one read per replay, never two


def test_supported_records_grade_partial_and_physically_exclude_prompt(
    root: Path,
) -> None:
    decision = _decide(root)
    result = _replay(root, decision.capture_reference)
    assert result.status is CandidateActionReplayStatus.MATCH
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL
    reader = DecisionEvidenceStoreReader(root)
    envelope = reader.read(decision.capture_reference)
    assert envelope.missing_roles == frozenset({DecisionEvidenceRole.PROMPT})
    research = reader.assess_replay_readiness(
        decision.capture_reference, ReplayMode.FROZEN_CONTEXT_RESEARCH
    )
    assert research.grade is store_module.ReplayReadinessGrade.NON_REPLAYABLE
    assert "roles.prompt" in research.missing_requirements


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"configuration_ref": "other-ref"}, REASON_UNSUPPORTED_CONTENT_PROFILE),
        ({"schema_ref": "other-ref"}, REASON_UNSUPPORTED_CONTENT_PROFILE),
        ({"output_ref": "other-ref"}, REASON_UNSUPPORTED_CONTENT_PROFILE),
        (
            {"schema_bytes": b'{"type":"object"}'},
            REASON_UNSUPPORTED_CONTENT_PROFILE,
        ),
    ],
    ids=["configuration-ref", "schema-ref", "output-ref", "schema-bytes"],
)
def test_wrong_refs_or_schema_bytes_are_not_the_supported_profile(
    tmp_path: Path, overrides: dict, reason: str
) -> None:
    bad_root = tmp_path / "wrong-profile"
    reference = _seal_record(
        bad_root,
        _supported_items(
            render_pre_match_candidate_input(_candidate()),
            CandidateRequiredAction.RESEARCH_T24,
            **overrides,  # type: ignore[arg-type]
        ),
    )
    result = _replay(bad_root, reference)
    _insufficient(result, reason)
    # The verified legacy grade stays observable beside the verdict.
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


def test_wrong_role_sets_are_not_the_supported_profile(tmp_path: Path) -> None:
    input_bytes = render_pre_match_candidate_input(_candidate())
    two_roles = _supported_items(input_bytes, CandidateRequiredAction.RESEARCH_T24)[:2]
    four_roles = _supported_items(input_bytes, CandidateRequiredAction.RESEARCH_T24) + (
        _item(DecisionEvidenceRole.PROMPT, "prompt-09a3", b"synthetic prompt"),
    )
    for index, items in enumerate((two_roles, four_roles)):
        bad_root = tmp_path / f"roles-{index}"
        reference = _seal_record(bad_root, items)
        result = _replay(bad_root, reference)
        _insufficient(result, REASON_UNSUPPORTED_CONTENT_PROFILE)
        assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


def test_unsupported_code_revision_is_insufficient_not_diverged(
    tmp_path: Path,
) -> None:
    bad_root = tmp_path / "wrong-revision"
    reference = _seal_record(
        bad_root,
        _supported_items(
            render_pre_match_candidate_input(_candidate()),
            CandidateRequiredAction.RESEARCH_T24,
        ),
        code_revision=OTHER_REVISION,
    )
    result = _replay(bad_root, reference)
    _insufficient(result, REASON_UNSUPPORTED_CODE_REVISION)
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


def test_legacy_generic_records_keep_their_verified_grade(tmp_path: Path) -> None:
    legacy_root = tmp_path / "legacy"
    cases = (
        (
            (
                _item(
                    DecisionEvidenceRole.CONFIGURATION,
                    "legacy-config",
                    b'{"mode":"paper"}',
                ),
            ),
            store_module.ReplayReadinessGrade.PARTIAL,
        ),
        (
            (_item(DecisionEvidenceRole.PROMPT, "legacy-prompt", b"prompt"),),
            store_module.ReplayReadinessGrade.NON_REPLAYABLE,
        ),
    )
    for index, (items, grade) in enumerate(cases):
        reference = _seal_record(
            legacy_root, items, decision_id=f"decision-09a2-generic-{index}"
        )
        result = _replay(legacy_root, reference)
        _insufficient(result, REASON_UNSUPPORTED_CONTENT_PROFILE)
        assert result.readiness.grade is grade


# -- 4. strict content contracts over verified records -------------------------


#: One reviewed tampering of the canonical input document, as bytes.
INPUT_TAMPERERS = {
    "extra-grade": lambda d: _render({**d, "grade": "FULL"}),
    "extra-settlement": lambda d: _render(
        {**d, "candidate": {**d["candidate"], "settlement": "home_win"}}
    ),
    "extra-hindsight": lambda d: _render(
        {**d, "candidate": {**d["candidate"], "hindsight": True}}
    ),
    "terminal-state": lambda d: _render(
        {**d, "candidate": {**d["candidate"], "state": "settled"}}
    ),
    "bool-version": lambda d: _render(
        {**d, "candidate": {**d["candidate"], "version": True}}
    ),
    "offset-instant": lambda d: _render(
        {
            **d,
            "candidate": {**d["candidate"], "created_at": "2026-12-09T16:00:00+08:00"},
        }
    ),
    "space-separator": lambda d: _render(
        {
            **d,
            "candidate": {
                **d["candidate"],
                "updated_at": "2026-12-09 08:30:00.250000Z",
            },
        }
    ),
    "submicrosecond-instant": lambda d: _render(
        {
            **d,
            "candidate": {
                **d["candidate"],
                "updated_at": "2026-12-09T08:30:00.2500009Z",
            },
        }
    ),
    # A duplicated top-level contract_version beside the canonical one.
    "duplicate-top-key": lambda d: _render(d).replace(
        b'"contract_version":1}', b'"contract_version":1,"contract_version":2}'
    ),
    # A duplicated snapshot field inside the candidate object.
    "duplicate-nested-key": lambda d: _render(d).replace(
        b'"version":0},', b'"version":0,"version":1},'
    ),
    # A duplicated candidate key whose first subtree carries hindsight and
    # would be silently overwritten by a clean last-wins parse.
    "overwritten-subtree-with-hindsight": lambda d: (
        b'{"candidate":'
        + _render({**d["candidate"], "hindsight": True})
        + b',"candidate":'
        + _render(d["candidate"])
        + b',"contract_version":1}'
    ),
    # JSON escapes decoding to unpaired surrogate identifiers.
    "surrogate-identity": lambda d: _render(d).replace(b"cand-09a3", b"cand-\\ud800"),
    "surrogate-event-id": lambda d: _render(d).replace(
        b'"event_id":null', b'"event_id":"event-\\ud800"'
    ),
    "not-utf8": lambda d: b"\xff" + _render(d),
    "utf16": lambda d: _render(d).decode("utf-8").encode("utf-16"),
    "bom": lambda d: b"\xef\xbb\xbf" + _render(d),
}


@pytest.mark.parametrize("name", sorted(INPUT_TAMPERERS))
def test_tampered_input_documents_fail_the_strict_contract(name: str) -> None:
    with pytest.raises(ValueError):
        decode_pre_match_candidate_input(
            INPUT_TAMPERERS[name](_input_document(_candidate()))
        )


def test_tampered_verified_inputs_are_insufficient(tmp_path: Path) -> None:
    bad_root = tmp_path / "tampered-input"
    payload = _render({**_input_document(_candidate()), "grade": "FULL"})
    reference = _seal_record(
        bad_root,
        _supported_items(payload, CandidateRequiredAction.RESEARCH_T24),
    )
    result = _replay(bad_root, reference)
    _insufficient(result, REASON_INPUT_REJECTED)
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


@pytest.mark.parametrize(
    "action_bytes",
    [
        b'{"contract_version":1,"required_action":"research_t24","grade":"FULL"}',
        b'{"contract_version":1,"required_action":"approve_trade"}',
        b'{"contract_version":1,"required_action":"none"}',
        b'{"contract_version":1,"required_action":"hindsight"}',
        b'{"contract_version":2,"required_action":"research_t24"}',
        b'{"required_action":"research_t24"}',
        b'{"contract_version":1,"required_action":"research_t24",'
        b'"required_action":"wait_t2"}',
        b"\xff\xfe",
    ],
    ids=[
        "extra-grade",
        "approve-trade",
        "none",
        "unknown-value",
        "wrong-version",
        "missing-version",
        "duplicate-key",
        "not-utf8",
    ],
)
def test_tampered_recorded_actions_are_insufficient(
    tmp_path: Path, action_bytes: bytes
) -> None:
    bad_root = tmp_path / "tampered-action"
    reference = _seal_record(
        bad_root,
        (
            _item(
                DecisionEvidenceRole.CONFIGURATION,
                CANDIDATE_ACTION_INPUT_ARTIFACT_REF,
                render_pre_match_candidate_input(_candidate()),
            ),
            _item(
                DecisionEvidenceRole.SCHEMA,
                CANDIDATE_ACTION_INPUT_SCHEMA_ARTIFACT_REF,
                CANDIDATE_ACTION_INPUT_SCHEMA_BYTES,
            ),
            _item(
                DecisionEvidenceRole.PRODUCER_OUTPUT,
                CANDIDATE_ACTION_REQUIRED_ACTION_ARTIFACT_REF,
                action_bytes,
                CONSUMED_AT,
            ),
        ),
    )
    result = _replay(bad_root, reference)
    _insufficient(result, REASON_ACTION_REJECTED)
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


# -- 5. identity binding and time relationships --------------------------------


def test_replay_time_relationships(tmp_path: Path) -> None:
    post_cutoff = _candidate(updated_at=CONSUMED_AT + timedelta(microseconds=1))
    assert candidate_action_decision_id(post_cutoff) == candidate_action_decision_id(
        _candidate()
    )  # the fixture isolates the cutoff: identity is unchanged
    late_reference = _seal_record(
        tmp_path / "post-cutoff",
        _supported_items(
            render_pre_match_candidate_input(post_cutoff),
            CandidateRequiredAction.RESEARCH_T24,
        ),
    )
    _insufficient(_replay(tmp_path / "post-cutoff", late_reference), REASON_POST_CUTOFF)

    late_observation = _candidate(updated_at=OBSERVED_AT + timedelta(microseconds=1))
    late_observed = _seal_record(
        tmp_path / "late-observed",
        _supported_items(
            render_pre_match_candidate_input(late_observation),
            CandidateRequiredAction.RESEARCH_T24,
        ),
    )
    _insufficient(_replay(tmp_path / "late-observed", late_observed), REASON_ITEM_TIMES)

    early_result = _seal_record(
        tmp_path / "early-result",
        _supported_items(
            render_pre_match_candidate_input(_candidate()),
            CandidateRequiredAction.RESEARCH_T24,
            output_observed=CONSUMED_AT - timedelta(microseconds=1),
        ),
    )
    _insufficient(_replay(tmp_path / "early-result", early_result), REASON_ITEM_TIMES)


@pytest.mark.parametrize(
    "schema_observed",
    [OBSERVED_AT - timedelta(microseconds=1), CONSUMED_AT],
    ids=["before-configuration", "after-configuration"],
)
def test_schema_observed_at_another_instant_is_insufficient(
    tmp_path: Path, schema_observed: datetime
) -> None:
    # SCHEMA is observed exactly when CONFIGURATION was, or not at all:
    # that is the only producer time profile this contract supports.
    schema_root = tmp_path / "schema-instant"
    reference = _seal_record(
        schema_root,
        _supported_items(
            render_pre_match_candidate_input(_candidate()),
            CandidateRequiredAction.RESEARCH_T24,
            schema_observed=schema_observed,
        ),
    )
    _insufficient(_replay(schema_root, reference), REASON_ITEM_TIMES)


def test_misbound_identity_is_insufficient(tmp_path: Path) -> None:
    misbound_root = tmp_path / "misbound"
    other = render_pre_match_candidate_input(
        _candidate(identity=_identity(candidate_key="other"))
    )
    reference = _seal_record(
        misbound_root,
        _supported_items(other, CandidateRequiredAction.RESEARCH_T2),
    )
    _insufficient(_replay(misbound_root, reference), REASON_IDENTITY_MISBOUND)


def test_resealed_record_diverges_only_after_recomputation(tmp_path: Path) -> None:
    input_bytes = render_pre_match_candidate_input(_candidate())
    consistent = _seal_record(
        tmp_path / "consistent",
        _supported_items(input_bytes, CandidateRequiredAction.RESEARCH_T24),
    )
    assert _replay(tmp_path / "consistent", consistent).status is (
        CandidateActionReplayStatus.MATCH
    )

    divergent_root = tmp_path / "divergent"
    divergent = _seal_record(
        divergent_root,
        _supported_items(input_bytes, CandidateRequiredAction.RESEARCH_T2),
    )
    result = _replay(divergent_root, divergent)
    assert result.status is CandidateActionReplayStatus.DIVERGED
    assert result.reasons == (REASON_DIVERGED,)
    assert result.recomputed_action is CandidateRequiredAction.RESEARCH_T24
    assert result.recorded_action is CandidateRequiredAction.RESEARCH_T2
    assert result.readiness.grade is store_module.ReplayReadinessGrade.PARTIAL


# -- 6. verification failures and store untouched -------------------------------


def test_verification_failures_are_insufficient(root: Path) -> None:
    decision = _decide(root)
    identity = decision.capture_reference.identity
    absent = DecisionEvidenceReference(
        identity=DecisionIdentity(
            decision_id="decision-09a3-absent",
            code_revision=SUPPORTED_REVISION,
            consumed_at=CONSUMED_AT,
        ),
        digest=decision.capture_reference.digest,
    )
    wrong_digest = DecisionEvidenceReference(identity=identity, digest="0" * 64)
    wrong_identity = DecisionEvidenceReference(
        identity=DecisionIdentity(
            decision_id=identity.decision_id,
            code_revision=SUPPORTED_REVISION,
            consumed_at=CONSUMED_AT + timedelta(microseconds=1),
        ),
        digest=decision.capture_reference.digest,
    )
    for reference in (absent, wrong_digest, wrong_identity):
        result = _replay(root, reference)
        _insufficient(result, REASON_VERIFICATION_FAILED)
        assert (
            result.readiness.grade is store_module.ReplayReadinessGrade.NON_REPLAYABLE
        )

    object_path = (
        root / "objects" / decision_identity_key(identity)
    ) / decision.capture_reference.digest
    object_path.write_bytes(b"corrupted payload bytes")
    _insufficient(_replay(root, decision.capture_reference), REASON_VERIFICATION_FAILED)


def test_null_byte_root_replay_is_a_safe_insufficient(tmp_path: Path) -> None:
    good_root = tmp_path / "good-root"
    reference = _decide(good_root).capture_reference
    result = _replay(tmp_path / "bad\x00path", reference)
    _insufficient(result, REASON_VERIFICATION_FAILED)
    assert result.readiness.grade is store_module.ReplayReadinessGrade.NON_REPLAYABLE


def test_injected_raw_os_error_on_read_is_a_safe_insufficient(
    root: Path, monkeypatch
) -> None:
    def injected(*_args: object, **_kwargs: object) -> object:
        raise PermissionError("injected read failure")

    decision = _decide(root)
    monkeypatch.setattr(store_module, "_read_regular_bytes", injected)
    result = _replay(root, decision.capture_reference)
    _insufficient(result, REASON_VERIFICATION_FAILED)
    assert result.readiness.grade is store_module.ReplayReadinessGrade.NON_REPLAYABLE
    assert all("injected" not in line for line in result.readiness.missing_requirements)


def test_replay_never_writes_the_store(root: Path) -> None:
    decision = _decide(root)
    before = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    assert _replay(root, decision.capture_reference).status is (
        CandidateActionReplayStatus.MATCH
    )
    absent = DecisionEvidenceReference(
        identity=DecisionIdentity(
            decision_id="decision-09a3-absent",
            code_revision=SUPPORTED_REVISION,
            consumed_at=CONSUMED_AT,
        ),
        digest="0" * 64,
    )
    assert _replay(root, absent).status is CandidateActionReplayStatus.INSUFFICIENT
    after = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    assert after == before


# -- 7. the frozen pre-match policy pin ----------------------------------------


#: The v1 seven, spelled out independently of the module under test.
FROZEN_SEVEN = frozenset(
    {
        CandidateState.DISCOVERED,
        CandidateState.T24_FINALIZED,
        CandidateState.T24_RESEARCH_PENDING,
        CandidateState.T24_RESEARCH_VALID,
        CandidateState.T2_FINALIZED,
        CandidateState.T2_RESEARCH_PENDING,
        CandidateState.T2_SCHEDULED,
    }
)


def test_the_policy_pin_matches_the_unchanged_table() -> None:
    assert PRE_MATCH_CANDIDATE_STATES == FROZEN_SEVEN
    assert hashlib.sha256(module._pre_match_policy_bytes()).hexdigest() == (
        module.FROZEN_PRE_MATCH_POLICY_FINGERPRINT
    )
    assert module._pre_match_policy_intact() is True


def test_semantic_action_drift_preserving_vocabulary_downgrades(
    root: Path, monkeypatch
) -> None:
    incumbent = _decide(root).capture_reference
    drifted = dict(candidate_actions_module.CANDIDATE_REQUIRED_ACTIONS)
    drifted[CandidateState.T24_FINALIZED] = CandidateRequiredAction.RESEARCH_T2
    monkeypatch.setattr(candidate_actions_module, "CANDIDATE_REQUIRED_ACTIONS", drifted)
    # The projector's own drifted output is returned unmodified; only
    # the capture and the replay downgrade.
    decision = _decide(root, _candidate(CandidateState.T24_FINALIZED))
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T2
    assert decision.capture_reference is None
    assert decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.POLICY_DRIFT
    )
    _insufficient(_replay(root, incumbent), REASON_POLICY_DRIFT)


def test_table_widening_cannot_extend_the_frozen_states(
    root: Path, monkeypatch
) -> None:
    incumbent = _decide(root).capture_reference
    widened = dict(candidate_actions_module.CANDIDATE_REQUIRED_ACTIONS)
    widened[CandidateState.REVIEWED] = CandidateRequiredAction.WAIT_T2
    monkeypatch.setattr(candidate_actions_module, "CANDIDATE_REQUIRED_ACTIONS", widened)
    assert PRE_MATCH_CANDIDATE_STATES == FROZEN_SEVEN
    with pytest.raises(ValueError):
        render_pre_match_candidate_input(_candidate(CandidateState.REVIEWED))
    decision = _decide(root, _candidate())
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.POLICY_DRIFT
    )
    _insufficient(_replay(root, incumbent), REASON_POLICY_DRIFT)


def test_tampered_policy_pin_downgrades_capture_and_replay(
    root: Path, monkeypatch
) -> None:
    incumbent = _decide(root).capture_reference
    monkeypatch.setattr(module, "FROZEN_PRE_MATCH_POLICY_FINGERPRINT", "0" * 64)
    decision = _decide(root)
    assert decision.required_action is CandidateRequiredAction.RESEARCH_T24
    assert decision.capture_reference is None
    assert decision.capture_failure.kind is (
        CandidateActionCaptureFailureKind.POLICY_DRIFT
    )
    _insufficient(_replay(root, incumbent), REASON_POLICY_DRIFT)
