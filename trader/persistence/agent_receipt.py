"""Canonical V3-03C2a agent acceptance receipt value and codec.

This module owns the durable half of one authority boundary: the
exact frozen receipt value one accepted gateway invocation commits to
the isolated V3 store, and the one canonical serialization authority
for it. A receipt is pre-cutover evidence only: it records that the
trusted V3-03B ``AgentGateway`` accepted one cognitive invocation at
one point in time. It grants no research or trade eligibility,
advances no Candidate or DomainJob, schedules or retries nothing,
publishes nothing to the filesystem, and executes no capital. The
future filesystem publication protocol (V3-03C2b) is a separately
reviewed authority that must re-bind the exact immutable bytes and
hashes before any release; this module performs no filesystem
operation at all.

A receipt is built exclusively from a gateway-accepted
``ValidatedBundle``'s complete immutable ``AgentTask`` and
``AgentResult`` snapshots plus the gateway ``checked_at``: contract
and schema versions, task/type/subject identity, ordered input refs,
requested primary and allowed fallback models, cutoff/deadline window,
tool policy, prompt/code/invocation provenance, result status, exact
attempt interval, requested/effective/fallback evidence, execution
evidence, ordered output refs/hashes, usage, validation state, safe
error codes, the exact output schema identity bound to
digest-verified schema bytes, and the checked time. It stores no
output or schema bytes, prompt text, transcript, exception text,
credential, path, URL permission, or free-form error; the contract's
opaque refs are retained as evidence, never resolved and never
treated as write permission for any destination.

Serialization is one codec: UTF-8 JSON with sorted keys, compact
separators, ``ensure_ascii=False``, no NaN/Infinity, exact key sets
at every level, canonical UTC text, exact integers (never bool), raw
closed enum values, and ordered arrays. Decoding rejects duplicate
keys, unknown or missing keys, noncanonical JSON or timestamps, wrong
types/enums/versions, duplicate or conflicting refs, and any
reconstructed contract inconsistency; re-encoding a decoded row is
byte-identical to the stored payload text. The semantic fingerprint
is SHA-256 over that canonical payload — every receipt semantic
except ``receipt_id``, ``idempotency_key``, ``semantic_fingerprint``,
and the store-observed ``recorded_at`` — so operational replay time
never changes semantics and a replayed key returns the originally
recorded receipt. The deterministic receipt id is SHA-256 over a
separate domain-separated canonical tuple of the idempotency key and
the fingerprint, with an opaque fixed prefix; delimiter concatenation
is forbidden.

Corrupt or noncanonical rows raise the typed secret-safe
:class:`~trader.persistence.errors.AgentAcceptanceCorruption` with
value-bearing exception chaining suppressed — the fixed message never
echoes ids, keys, refs, hashes, payloads, or SQLite text, and neither
``__cause__`` nor ``__context__`` can carry a value-bearing rejection
into any traceback or log rendering. Nothing is normalized, inferred,
or repaired. The module imports only the standard library and
``trader.agents``/``trader.persistence`` contracts; it performs no
I/O and owns no transaction, connection, or policy.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, NoReturn

from trader.agents.contracts import (
    IDENTIFIER_MAX_LENGTH,
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    FallbackReason,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    Usage,
    ValidationState,
)
from trader.persistence.errors import AgentAcceptanceCorruption
from trader.persistence.serialization import (
    format_utc,
    parse_exact_utc,
    require_hex64,
    sha256_hex,
)

#: Exact receipt schema version this codec reads and writes.
AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION = 1

#: Canonical payload schema tag for the complete stored receipt.
AGENT_ACCEPTANCE_PAYLOAD_SCHEMA = "v3.agent-acceptance.receipt.v1"

#: Domain-separation tag for the deterministic receipt id tuple.
AGENT_ACCEPTANCE_IDENTITY_SCHEMA = "v3.agent-acceptance.identity.v1"

#: Opaque fixed prefix of every derived receipt id.
AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX = "agrec_"

_HEX_DIGITS = frozenset("0123456789abcdef")

_PAYLOAD_KEYS = frozenset(
    {"$schema", "receipt_schema_version", "task", "result", "checked_at"}
)
_TASK_KEYS = frozenset(
    {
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
    }
)
_IDENTITY_KEYS = frozenset({"task_id", "task_type", "subject_id"})
_MODEL_REQUEST_KEYS = frozenset({"primary", "capability", "fallbacks"})
_MODEL_KEYS = frozenset({"provider", "model"})
_TOOL_POLICY_KEYS = frozenset({"capabilities"})
_SCHEMA_KEYS = frozenset({"name", "version", "sha256"})
_EXPECTED_PROVENANCE_KEYS = frozenset({"invocation_id", "prompt", "code_revision"})
_RESULT_KEYS = frozenset(
    {
        "contract_version",
        "status",
        "started_at",
        "finished_at",
        "validation_state",
        "errors",
        "fallback_evidence",
        "provenance",
        "outputs",
        "usage",
    }
)
_FALLBACK_KEYS = frozenset({"layer", "reason", "proof"})
_RESULT_PROVENANCE_KEYS = frozenset({"expected", "requested", "effective", "execution"})
_USAGE_KEYS = frozenset({"input_tokens", "output_tokens"})
_ARTIFACT_KEYS = frozenset({"ref", "sha256"})


@dataclass(frozen=True, slots=True)
class AgentAcceptanceReceipt:
    """One immutable durable gateway acceptance receipt (version 1).

    Construction is fail-closed and fully self-verifying: every field
    accepts only its exact declared type — the receipt schema version
    is the exact integer this codec reads and writes, never a bool or
    any other spelling — the snapshots and
    projections must agree (``result.task`` equals ``task``,
    ``output_schema`` equals the task's pinned schema, ``outputs``
    equals the result's ordered output refs), the recorded result is
    exactly a completed non-invalid one, the gateway bundle's time
    window must hold (``result.finished_at <= checked_at <
    task.deadline``), the fingerprint must equal
    the recomputed canonical semantics, and the receipt id must equal
    the deterministic derivation from the idempotency key and that
    fingerprint. ``recorded_at`` is store-observed operational time:
    it never participates in the fingerprint or the derived id. A
    receipt is evidence, never permission to write a path, advance a
    job or candidate, or trade.
    """

    receipt_schema_version: int
    receipt_id: str
    idempotency_key: str
    semantic_fingerprint: str
    task: AgentTask
    result: AgentResult
    output_schema: SchemaIdentity
    outputs: tuple[ArtifactRef, ...]
    checked_at: datetime
    recorded_at: datetime

    def __post_init__(self) -> None:
        if (
            type(self.receipt_schema_version) is not int
            or self.receipt_schema_version
            != AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION
        ):
            _reject(
                "receipt_schema_version must be the exact integer "
                f"{AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION}"
            )
        require_agent_acceptance_receipt_id("receipt_id", self.receipt_id)
        require_receipt_idempotency_key("idempotency_key", self.idempotency_key)
        require_hex64("semantic_fingerprint", self.semantic_fingerprint)
        if type(self.task) is not AgentTask:
            _reject("task must be an AgentTask")
        if type(self.result) is not AgentResult:
            _reject("result must be an AgentResult")
        if self.result.task != self.task:
            _reject("result must carry exactly the receipt task snapshot")
        if self.result.status is not ResultStatus.COMPLETED:
            _reject("a receipt records exactly a completed result")
        if self.result.validation_state is ValidationState.INVALID:
            _reject("a receipt never records a declared-invalid result")
        if type(self.output_schema) is not SchemaIdentity:
            _reject("output_schema must be a SchemaIdentity")
        if self.output_schema != self.task.output_schema:
            _reject("output_schema must equal the task output schema")
        if type(self.outputs) is not tuple:
            _reject("outputs must be a tuple")
        for item in self.outputs:
            if type(item) is not ArtifactRef:
                _reject("outputs items must be ArtifactRef values")
        if tuple(output.artifact for output in self.result.outputs) != self.outputs:
            _reject("outputs must equal the result outputs in order")
        _require_exact_utc("checked_at", self.checked_at)
        _require_exact_utc("recorded_at", self.recorded_at)
        if self.checked_at < self.result.finished_at:
            _reject("checked_at cannot precede the result finished_at")
        if self.checked_at >= self.task.deadline:
            _reject("checked_at must precede the task deadline")
        if (
            agent_acceptance_semantic_fingerprint(
                self.task, self.result, self.checked_at
            )
            != self.semantic_fingerprint
        ):
            _reject("semantic_fingerprint must match the receipt semantics")
        if (
            derive_agent_acceptance_receipt_id(
                self.idempotency_key, self.semantic_fingerprint
            )
            != self.receipt_id
        ):
            _reject("receipt_id must be derived from the key and fingerprint")


def require_receipt_idempotency_key(name: str, value: str) -> None:
    """Require a bounded canonical nonblank receipt idempotency key."""
    if (
        type(value) is not str
        or not value
        or len(value) > IDENTIFIER_MAX_LENGTH
        or any(char.isspace() or not char.isprintable() for char in value)
    ):
        _reject(f"{name} must be a bounded canonical identifier")


def agent_acceptance_semantic_fingerprint(
    task: AgentTask, result: AgentResult, checked_at: datetime
) -> str:
    """Fingerprint the complete receipt semantics of one acceptance.

    SHA-256 over the domain-separated, versioned canonical payload of
    the task, the result, and the gateway ``checked_at``: every
    receipt semantic except the receipt id, the idempotency key, the
    fingerprint itself, and the store-observed ``recorded_at``.
    Operational replay time never changes semantics; any task,
    result, invocation, schema, output, or checked-at difference does.
    """
    return sha256_hex(encode_agent_acceptance_payload(task, result, checked_at))


def encode_agent_acceptance_payload(
    task: AgentTask, result: AgentResult, checked_at: datetime
) -> str:
    """Freeze the canonical complete receipt payload text."""
    return _canonical_dumps(_agent_acceptance_payload(task, result, checked_at))


def derive_agent_acceptance_receipt_id(
    idempotency_key: str, semantic_fingerprint: str
) -> str:
    """Derive the deterministic opaque receipt id for one acceptance.

    SHA-256 over a separate domain-separated canonical tuple of the
    idempotency key and the semantic fingerprint, carrying an opaque
    fixed prefix. The tuple is canonical JSON, never delimiter
    concatenation, so key and digest boundaries can never alias.
    """
    require_receipt_idempotency_key("idempotency_key", idempotency_key)
    require_hex64("semantic_fingerprint", semantic_fingerprint)
    payload = {
        "$schema": AGENT_ACCEPTANCE_IDENTITY_SCHEMA,
        "idempotency_key": idempotency_key,
        "semantic_fingerprint": semantic_fingerprint,
    }
    return AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX + sha256_hex(_canonical_dumps(payload))


def decode_agent_acceptance_receipt(row: Any) -> AgentAcceptanceReceipt:
    """Strictly decode one persisted receipt row; fail closed on
    anything the encoder would not have produced.

    The full payload is re-decoded and every duplicated lookup column,
    the fingerprint, the derived receipt id, and the canonical
    re-encoding are verified. Corrupt rows are never normalized or
    repaired; the fixed secret-safe rejection is raised only after the
    value-bearing decoder failure has been fully handled, so neither
    ``__cause__`` nor ``__context__`` can chain the decoder text into
    any traceback or log rendering. A malformed payload that breaks
    the JSON parser itself — including recursion-depth nesting — is
    the same typed corruption, never an untyped parser escape.
    """
    try:
        return _decode_receipt(row)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        # The decoder's rejections can echo rejected stored values
        # (enum, isoformat, and JSON parsers include them). Handling
        # the failure completely before raising keeps every renderer
        # on the fixed secret-safe text below; ``from None`` also
        # suppresses any outer value-bearing handler still active at
        # the raise site, so no chained context can travel either.
        pass
    raise AgentAcceptanceCorruption(
        "a persisted agent acceptance receipt does not reconstruct as "
        "its canonical frozen semantics; corrupt receipts are never "
        "normalized or repaired"
    ) from None


# -- encode -----------------------------------------------------------------


def _agent_acceptance_payload(
    task: AgentTask, result: AgentResult, checked_at: datetime
) -> dict[str, Any]:
    if type(task) is not AgentTask:
        raise TypeError("the receipt payload requires an exact AgentTask") from None
    if type(result) is not AgentResult:
        raise TypeError("the receipt payload requires an exact AgentResult") from None
    _require_exact_utc("checked_at", checked_at)
    return {
        "$schema": AGENT_ACCEPTANCE_PAYLOAD_SCHEMA,
        "receipt_schema_version": AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        "task": _task_payload(task),
        "result": _result_payload(result),
        "checked_at": format_utc(checked_at),
    }


def _task_payload(task: AgentTask) -> dict[str, Any]:
    return {
        "contract_version": task.contract_version,
        "identity": {
            "task_id": task.identity.task_id,
            "task_type": task.identity.task_type,
            "subject_id": task.identity.subject_id,
        },
        "model_request": {
            "primary": _model_payload(task.model_request.primary),
            "capability": task.model_request.capability,
            "fallbacks": [
                _model_payload(model) for model in task.model_request.fallbacks
            ],
        },
        "input_refs": [_artifact_payload(ref) for ref in task.input_refs],
        "created_at": format_utc(task.created_at),
        "decision_cutoff": format_utc(task.decision_cutoff),
        "deadline": format_utc(task.deadline),
        "tool_policy": {
            "capabilities": [
                capability.value for capability in task.tool_policy.capabilities
            ]
        },
        "output_schema": _schema_payload(task.output_schema),
        "expected_provenance": _expected_provenance_payload(task.expected_provenance),
    }


def _result_payload(result: AgentResult) -> dict[str, Any]:
    provenance: dict[str, Any] | None = None
    if result.provenance is not None:
        provenance = {
            "expected": _expected_provenance_payload(result.provenance.expected),
            "requested": _model_payload(result.provenance.requested),
            "effective": _model_payload(result.provenance.effective),
            "execution": _artifact_payload(result.provenance.execution),
        }
    fallback = result.fallback_evidence
    return {
        "contract_version": result.contract_version,
        "status": result.status.value,
        "started_at": format_utc(result.started_at),
        "finished_at": format_utc(result.finished_at),
        "validation_state": result.validation_state.value,
        "errors": [error.value for error in result.errors],
        "fallback_evidence": {
            "layer": fallback.layer.value,
            "reason": (None if fallback.reason is None else fallback.reason.value),
            "proof": (
                None if fallback.proof is None else _artifact_payload(fallback.proof)
            ),
        },
        "provenance": provenance,
        "outputs": [_artifact_payload(output.artifact) for output in result.outputs],
        "usage": (
            None
            if result.usage is None
            else {
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
            }
        ),
    }


def _artifact_payload(ref: ArtifactRef) -> dict[str, str]:
    return {"ref": ref.ref, "sha256": ref.sha256}


def _model_payload(identity: ModelIdentity) -> dict[str, str]:
    return {"provider": identity.provider, "model": identity.model}


def _schema_payload(schema: SchemaIdentity) -> dict[str, Any]:
    return {
        "name": schema.name,
        "version": schema.version,
        "sha256": schema.sha256,
    }


def _expected_provenance_payload(
    provenance: ExpectedProvenance,
) -> dict[str, Any]:
    return {
        "invocation_id": provenance.invocation_id,
        "prompt": _artifact_payload(provenance.prompt),
        "code_revision": provenance.code_revision,
    }


# -- decode -----------------------------------------------------------------


def _decode_receipt(row: Any) -> AgentAcceptanceReceipt:
    receipt_id = _row_text(row, "receipt_id")
    idempotency_key = _row_text(row, "idempotency_key")
    fingerprint = _row_text(row, "semantic_fingerprint")
    require_hex64("semantic_fingerprint", fingerprint)
    task_id = _row_text(row, "task_id")
    invocation_id = _row_text(row, "invocation_id")
    schema_name = _row_text(row, "schema_name")
    schema_version = _row_int(row, "schema_version")
    schema_sha256 = _row_text(row, "schema_sha256")
    require_hex64("schema_sha256", schema_sha256)
    checked_at_text = _row_text(row, "checked_at")
    recorded_at_text = _row_text(row, "recorded_at")
    payload_text = _row_text(row, "payload_json")

    payload = _load_payload(payload_text)
    _require_keys("receipt", payload, _PAYLOAD_KEYS)
    if payload["$schema"] != AGENT_ACCEPTANCE_PAYLOAD_SCHEMA:
        raise ValueError("receipt payload carries an unknown schema tag")
    if (
        type(payload["receipt_schema_version"]) is not int
        or payload["receipt_schema_version"] != AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION
    ):
        raise ValueError("receipt payload carries an unsupported version")

    task = _decode_task(payload["task"])
    result = _decode_result(payload["result"], task)
    checked_at = parse_exact_utc("checked_at", _payload_text(payload, "checked_at"))

    # Canonical spelling: the reconstructed semantics must re-encode
    # to the exact stored text.
    canonical = _canonical_dumps(_agent_acceptance_payload(task, result, checked_at))
    if canonical != payload_text:
        raise ValueError("receipt payload is not canonical")
    # The stored fingerprint must be exactly the recomputed semantics.
    if sha256_hex(canonical) != fingerprint:
        raise ValueError("fingerprint does not match the receipt payload")
    # The receipt id must be exactly the derived identity of this row.
    require_receipt_idempotency_key("idempotency_key", idempotency_key)
    if derive_agent_acceptance_receipt_id(idempotency_key, fingerprint) != receipt_id:
        raise ValueError("receipt id is not the derived identity")
    # Every duplicated lookup column must agree with the payload.
    if task.identity.task_id != task_id:
        raise ValueError("task_id column does not match the payload")
    if task.expected_provenance.invocation_id != invocation_id:
        raise ValueError("invocation_id column does not match the payload")
    schema = task.output_schema
    if (
        schema.name != schema_name
        or schema.version != schema_version
        or schema.sha256 != schema_sha256
    ):
        raise ValueError("schema columns do not match the payload")
    if format_utc(checked_at) != checked_at_text:
        raise ValueError("checked_at column is not canonical")
    recorded_at = parse_exact_utc("recorded_at", recorded_at_text)
    if format_utc(recorded_at) != recorded_at_text:
        raise ValueError("recorded_at column is not canonical")

    return AgentAcceptanceReceipt(
        receipt_schema_version=payload["receipt_schema_version"],
        receipt_id=receipt_id,
        idempotency_key=idempotency_key,
        semantic_fingerprint=fingerprint,
        task=task,
        result=result,
        output_schema=schema,
        outputs=tuple(output.artifact for output in result.outputs),
        checked_at=checked_at,
        recorded_at=recorded_at,
    )


def _decode_task(payload: Any) -> AgentTask:
    _require_keys("receipt task", payload, _TASK_KEYS)
    return AgentTask(
        contract_version=_payload_int(payload, "contract_version"),
        identity=_decode_identity(payload["identity"]),
        model_request=_decode_model_request(payload["model_request"]),
        input_refs=_decode_artifacts(payload["input_refs"], nonempty=True),
        created_at=_payload_utc(payload, "created_at"),
        decision_cutoff=_payload_utc(payload, "decision_cutoff"),
        deadline=_payload_utc(payload, "deadline"),
        tool_policy=_decode_tool_policy(payload["tool_policy"]),
        output_schema=_decode_schema(payload["output_schema"]),
        expected_provenance=_decode_expected_provenance(payload["expected_provenance"]),
    )


def _decode_result(payload: Any, task: AgentTask) -> AgentResult:
    _require_keys("receipt result", payload, _RESULT_KEYS)
    provenance = payload["provenance"]
    usage = payload["usage"]
    return AgentResult(
        contract_version=_payload_int(payload, "contract_version"),
        task=task,
        status=_payload_enum(payload, "status", ResultStatus),
        started_at=_payload_utc(payload, "started_at"),
        finished_at=_payload_utc(payload, "finished_at"),
        validation_state=_payload_enum(payload, "validation_state", ValidationState),
        errors=_decode_errors(payload["errors"]),
        fallback_evidence=_decode_fallback(payload["fallback_evidence"]),
        provenance=(
            None if provenance is None else _decode_result_provenance(provenance)
        ),
        outputs=tuple(
            OutputArtifact(schema=task.output_schema, artifact=ref)
            for ref in _decode_artifacts(payload["outputs"])
        ),
        usage=None if usage is None else _decode_usage(usage),
    )


def _decode_identity(payload: Any) -> TaskIdentity:
    _require_keys("task identity", payload, _IDENTITY_KEYS)
    return TaskIdentity(
        task_id=_payload_text(payload, "task_id"),
        task_type=_payload_text(payload, "task_type"),
        subject_id=_payload_text(payload, "subject_id"),
    )


def _decode_model_request(payload: Any) -> ModelRequest:
    _require_keys("model request", payload, _MODEL_REQUEST_KEYS)
    fallbacks = payload["fallbacks"]
    if type(fallbacks) is not list:
        raise ValueError("fallbacks must be a JSON array")
    capability = payload["capability"]
    return ModelRequest(
        primary=_decode_model(payload["primary"]),
        capability=(
            None if capability is None else _payload_text(payload, "capability")
        ),
        fallbacks=tuple(_decode_model(item) for item in fallbacks),
    )


def _decode_model(payload: Any) -> ModelIdentity:
    _require_keys("model identity", payload, _MODEL_KEYS)
    return ModelIdentity(
        provider=_payload_text(payload, "provider"),
        model=_payload_text(payload, "model"),
    )


def _decode_tool_policy(payload: Any) -> ToolPolicy:
    _require_keys("tool policy", payload, _TOOL_POLICY_KEYS)
    capabilities = payload["capabilities"]
    if type(capabilities) is not list:
        raise ValueError("capabilities must be a JSON array")
    return ToolPolicy(
        capabilities=tuple(
            ToolCapability(_payload_text_value(item)) for item in capabilities
        )
    )


def _decode_schema(payload: Any) -> SchemaIdentity:
    _require_keys("schema identity", payload, _SCHEMA_KEYS)
    return SchemaIdentity(
        name=_payload_text(payload, "name"),
        version=_payload_int(payload, "version"),
        sha256=_payload_text(payload, "sha256"),
    )


def _decode_expected_provenance(payload: Any) -> ExpectedProvenance:
    _require_keys("expected provenance", payload, _EXPECTED_PROVENANCE_KEYS)
    return ExpectedProvenance(
        invocation_id=_payload_text(payload, "invocation_id"),
        prompt=_decode_artifact(payload["prompt"]),
        code_revision=_payload_text(payload, "code_revision"),
    )


def _decode_fallback(payload: Any) -> FallbackEvidence:
    _require_keys("fallback evidence", payload, _FALLBACK_KEYS)
    reason = payload["reason"]
    proof = payload["proof"]
    return FallbackEvidence(
        layer=_payload_enum(payload, "layer", FallbackLayer),
        reason=(
            None if reason is None else FallbackReason(_payload_text(payload, "reason"))
        ),
        proof=None if proof is None else _decode_artifact(proof),
    )


def _decode_result_provenance(payload: Any) -> ResultProvenance:
    _require_keys("result provenance", payload, _RESULT_PROVENANCE_KEYS)
    return ResultProvenance(
        expected=_decode_expected_provenance(payload["expected"]),
        requested=_decode_model(payload["requested"]),
        effective=_decode_model(payload["effective"]),
        execution=_decode_artifact(payload["execution"]),
    )


def _decode_usage(payload: Any) -> Usage:
    _require_keys("usage", payload, _USAGE_KEYS)
    return Usage(
        input_tokens=_payload_int(payload, "input_tokens"),
        output_tokens=_payload_int(payload, "output_tokens"),
    )


def _decode_errors(payload: Any) -> tuple[SafeErrorCode, ...]:
    if type(payload) is not list:
        raise ValueError("errors must be a JSON array")
    return tuple(SafeErrorCode(_payload_text_value(item)) for item in payload)


def _decode_artifacts(
    payload: Any, *, nonempty: bool = False
) -> tuple[ArtifactRef, ...]:
    if type(payload) is not list:
        raise ValueError("artifact arrays must be a JSON array")
    if nonempty and not payload:
        raise ValueError("input_refs must not be empty")
    refs = tuple(_decode_artifact(item) for item in payload)
    seen: dict[str, str] = {}
    for ref in refs:
        previous = seen.setdefault(ref.ref, ref.sha256)
        if previous != ref.sha256:
            raise ValueError("artifact arrays conflict on one ref identity")
    return refs


def _decode_artifact(payload: Any) -> ArtifactRef:
    _require_keys("artifact ref", payload, _ARTIFACT_KEYS)
    return ArtifactRef(
        ref=_payload_text(payload, "ref"),
        sha256=_payload_text(payload, "sha256"),
    )


# -- strict JSON ------------------------------------------------------------


def _canonical_dumps(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _reject_constant(value: str) -> None:
    raise ValueError("receipt payloads carry no nonfinite numbers")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("receipt payloads repeat no object key")
        obj[key] = value
    return obj


def _load_payload(text: str) -> dict[str, Any]:
    payload = json.loads(
        text,
        object_pairs_hook=_no_duplicate_keys,
        parse_constant=_reject_constant,
    )
    if not isinstance(payload, dict):
        raise ValueError("payload_json must be a JSON object")
    return payload


# -- shared field checks ------------------------------------------------------


def _require_keys(name: str, payload: Any, keys: frozenset[str]) -> None:
    if not isinstance(payload, dict):
        raise ValueError(f"the {name} payload must be a JSON object")
    if set(payload) != keys:
        raise ValueError(f"the {name} payload has an unknown field set")


def _payload_text(payload: dict[str, Any], name: str) -> str:
    value = payload[name]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be non-empty text")
    return value


def _payload_text_value(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("enum values must be non-empty text")
    return value


def _payload_int(payload: dict[str, Any], name: str) -> int:
    value = payload[name]
    if type(value) is not int:
        raise ValueError(f"{name} must be an exact integer")
    return value


def _payload_enum(payload: dict[str, Any], name: str, enum: type) -> Any:
    return enum(_payload_text(payload, name))


def _payload_utc(payload: dict[str, Any], name: str) -> datetime:
    return parse_exact_utc(name, _payload_text(payload, name))


def _row_text(row: Any, name: str) -> str:
    value = row[name]
    if not isinstance(value, str):
        raise ValueError(f"persisted agent_acceptance_receipts.{name} must be text")
    return value


def _row_int(row: Any, name: str) -> int:
    value = row[name]
    if type(value) is not int:
        raise ValueError(
            f"persisted agent_acceptance_receipts.{name} must be an integer"
        )
    return value


def require_agent_acceptance_receipt_id(name: str, value: str) -> None:
    """Require one exact derived agent acceptance receipt id.

    The public lookup-identifier check consumed by the repository's
    read handoff: only the exact opaque prefix plus 64 lowercase hex
    digits is a receipt id, so a malformed identifier is refused
    before any SQL, and the fixed rejection never echoes the value.
    """

    prefix = AGENT_ACCEPTANCE_RECEIPT_ID_PREFIX
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(char not in _HEX_DIGITS for char in value[len(prefix) :])
    ):
        _reject(f"{name} must be a derived agent acceptance receipt id")


def _require_exact_utc(name: str, value: datetime) -> None:
    """Require the exact ``datetime`` with an immutable zero-UTC zone."""

    if (
        type(value) is not datetime
        or type(value.tzinfo) is not timezone
        or value.utcoffset() != timedelta(0)
    ):
        _reject(f"{name} must be a UTC-aware datetime")


def _reject(message: str) -> NoReturn:
    """Raise the one fixed secret-safe rejection, never a rendered value."""

    raise ValueError(message) from None
