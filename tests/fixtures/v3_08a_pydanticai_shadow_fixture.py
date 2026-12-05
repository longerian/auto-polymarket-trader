"""V3-08A deterministic in-memory adapter fixtures.

Every value and output here is synthetic. This module is imported only by
the explicitly opted-in local test and has no provider, network, tool,
filesystem-output, or production composition path.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel

from trader.agents.backend import AgentBackend
from trader.agents.backends.openclaw import (
    OPENCLAW_RESPONSE_SCHEMA,
    OPENCLAW_TRANSPORT_CONTRACT_VERSION,
    OpenClawTransportRequest,
)
from trader.agents.contracts import (
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SafeErrorCode,
    SchemaIdentity,
    TaskIdentity,
    ToolPolicy,
    ValidationState,
)
from trader.agents.gateway import (
    AgentGateway,
    ArtifactContent,
)

# These strings, expected labels, and identifiers are intentionally fixed
# and unrelated to any sport, market, research, or production data.
SYNTHETIC_ITEMS = (
    ("case-lower", "mip"),
    ("case-upper", "QAZ"),
    ("case-digit", "vuk-7"),
)
EXPECTED_LABELS = {
    "case-lower": "LOWERCASE_ONLY",
    "case-upper": "HAS_UPPERCASE",
    "case-digit": "HAS_DIGIT",
}
BASELINE_LABELS = {
    "mip": "LOWERCASE_ONLY",
    "QAZ": "HAS_UPPERCASE",
    "vuk-7": "HAS_DIGIT",
}
PYDANTIC_FIXTURE_LABELS = {
    "mip": "LOWERCASE_ONLY",
    "QAZ": "HAS_UPPERCASE",
    "vuk-7": "HAS_DIGIT",
}
LABELS = ("LOWERCASE_ONLY", "HAS_UPPERCASE", "HAS_DIGIT")
PROMPT_BYTES = b"V3-08A synthetic diagnostic classification fixture v1"
PROMPT_REF = ArtifactRef("v3-08a-synthetic-prompt", sha256(PROMPT_BYTES).hexdigest())
CODE_REVISION = "c" * 40

SCHEMA_DOCUMENT = {
    "name": "v3_synthetic_diagnostic_label",
    "version": 1,
    "required": ["subject_id", "label", "schema"],
    "labels": list(LABELS),
}
SCHEMA_BYTES = json.dumps(
    SCHEMA_DOCUMENT, sort_keys=True, separators=(",", ":")
).encode("utf-8")
SCHEMA = SchemaIdentity(
    name=SCHEMA_DOCUMENT["name"],
    version=SCHEMA_DOCUMENT["version"],
    sha256=sha256(SCHEMA_BYTES).hexdigest(),
)

ITEM_BYTES = {
    subject_id: json.dumps(
        {"text": text}, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    for subject_id, text in SYNTHETIC_ITEMS
}
INPUT_REFS = {
    subject_id: ArtifactRef(f"v3-08a-{subject_id}", sha256(content).hexdigest())
    for subject_id, content in ITEM_BYTES.items()
}

TASK_CREATED = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)
TASK_CUTOFF = datetime(2026, 12, 6, 8, 20, tzinfo=UTC)
TASK_DEADLINE = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
BACKEND_STARTED = datetime(2026, 12, 6, 8, 5, tzinfo=UTC)
BACKEND_FINISHED = datetime(2026, 12, 6, 8, 6, tzinfo=UTC)
GATEWAY_TIMES = tuple(
    datetime(2026, 12, 6, 8, minute, tzinfo=UTC)
    for minute in (4, 7, 8, 9, 10, 11, 12)
)


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _ref(name: str, content: bytes) -> ArtifactRef:
    return ArtifactRef(name, sha256(content).hexdigest())


def make_task(subject_id: str, lane: Literal["openclaw", "pydantic-ai"]) -> AgentTask:
    task_id = f"v3-08a-{subject_id}-{lane}"
    invocation_id = f"v3-08a-invoke-{subject_id}-{lane}"
    model = (
        ModelIdentity("openclaw-fixture", "synthetic-diagnostic-v1")
        if lane == "openclaw"
        else ModelIdentity("pydantic-ai", "testmodel-2.79.0")
    )
    return AgentTask(
        contract_version=1,
        identity=TaskIdentity(
            task_id, "synthetic_diagnostic_classification", subject_id
        ),
        model_request=ModelRequest(primary=model),
        input_refs=(INPUT_REFS[subject_id],),
        created_at=TASK_CREATED,
        decision_cutoff=TASK_CUTOFF,
        deadline=TASK_DEADLINE,
        tool_policy=ToolPolicy(),
        output_schema=SCHEMA,
        expected_provenance=ExpectedProvenance(
            invocation_id, PROMPT_REF, CODE_REVISION
        ),
    )


class MemoryStore:
    """In-memory synthetic bytes; never touches the filesystem."""

    def __init__(self) -> None:
        self._content = {
            INPUT_REFS[key].ref: ITEM_BYTES[key] for key, _ in SYNTHETIC_ITEMS
        }
        self._content[PROMPT_REF.ref] = PROMPT_BYTES

    def add(self, ref: ArtifactRef, content: bytes) -> None:
        if sha256(content).hexdigest() != ref.sha256:
            raise AssertionError("fixture digest mismatch")
        self._content[ref.ref] = content

    def read(self, ref: ArtifactRef) -> bytes:
        return self._content[ref.ref]


class FixedClock:
    def __init__(self, *values: datetime) -> None:
        self._values = values
        self._index = 0

    def now(self) -> datetime:
        value = self._values[min(self._index, len(self._values) - 1)]
        self._index += 1
        return value


def _output_document(
    task: AgentTask,
    label: str,
    subject_id: str | None = None,
) -> dict[str, object]:
    return {
        "schema": [SCHEMA.name, SCHEMA.version],
        "subject_id": (
            task.identity.subject_id if subject_id is None else subject_id
        ),
        "label": label,
    }


def _execution_document(
    task: AgentTask,
    started_at: datetime,
    finished_at: datetime,
    outputs: tuple[ArtifactRef, ...],
) -> dict[str, object]:
    model = task.model_request.primary
    return {
        "invocation_id": task.expected_provenance.invocation_id,
        "prompt_sha256": task.expected_provenance.prompt.sha256,
        "code_revision": task.expected_provenance.code_revision,
        "requested": [model.provider, model.model],
        "effective": [model.provider, model.model],
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "output_bindings": [[item.ref, item.sha256] for item in outputs],
    }


class PydanticAIBackend(AgentBackend):
    """Test-only AgentBackend adapter around a real in-memory Pydantic AI Agent."""

    def __init__(
        self,
        agent: Agent,
        store: MemoryStore,
        clock: FixedClock,
        model_for: Callable[[AgentTask, str], object],
    ) -> None:
        self._agent = agent
        self._store = store
        self._clock = clock
        self._model_for = model_for
        self.calls = 0
        self.results: list[AgentResult] = []

    def run(self, task: AgentTask) -> AgentResult:
        self.calls += 1
        started_at = self._clock.now()
        try:
            if type(task) is not AgentTask:
                raise ValueError("invalid task")
            item = json.loads(self._store.read(task.input_refs[0]))
            text = item["text"]
            with self._agent.override(
                model=self._model_for(task, text)
            ):
                response = self._agent.run_sync(
                    "Classify this fixed synthetic diagnostic token: " + text
                )
            finished_at = self._clock.now()
            label = response.output.label
            output_bytes = _json_bytes(
                _output_document(
                    task,
                    label,
                    subject_id=response.output.subject_id,
                )
            )
            output_ref = _ref(
                f"v3-08a-output-{task.identity.subject_id}-pydantic-ai",
                output_bytes,
            )
            execution_bytes = _json_bytes(
                _execution_document(
                    task, started_at, finished_at, (output_ref,)
                )
            )
            execution_ref = _ref(
                f"v3-08a-execution-{task.identity.subject_id}-pydantic-ai",
                execution_bytes,
            )
            self._store.add(output_ref, output_bytes)
            self._store.add(execution_ref, execution_bytes)
            result = AgentResult(
                contract_version=1,
                task=task,
                status=ResultStatus.COMPLETED,
                started_at=started_at,
                finished_at=finished_at,
                validation_state=ValidationState.UNVALIDATED,
                errors=(),
                fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
                provenance=ResultProvenance(
                    expected=task.expected_provenance,
                    requested=task.model_request.primary,
                    effective=task.model_request.primary,
                    execution=execution_ref,
                ),
                outputs=(OutputArtifact(task.output_schema, output_ref),),
            )
            self.results.append(result)
            return result
        except Exception:
            # Closed, fixed error classification; never expose provider or
            # SDK exception content and never retry.
            finished_at = self._clock.now()
            result = AgentResult(
                contract_version=1,
                task=task,
                status=ResultStatus.FAILED,
                started_at=started_at,
                finished_at=finished_at,
                validation_state=ValidationState.UNVALIDATED,
                errors=(SafeErrorCode.INTERNAL,),
                fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
            )
            self.results.append(result)
            return result


class MemoryOpenClawTransport:
    """One-call OpenClaw fake that writes only to the injected memory store."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        self.calls: list[OpenClawTransportRequest] = []

    def run(self, request: OpenClawTransportRequest) -> bytes:
        self.calls.append(request)
        task = request.task
        item = json.loads(self._store.read(task.input_refs[0]))
        label = BASELINE_LABELS[item["text"]]
        output_bytes = _json_bytes(_output_document(task, label))
        output_ref = _ref(
            f"v3-08a-output-{task.identity.subject_id}-openclaw",
            output_bytes,
        )
        execution_bytes = _json_bytes(
            _execution_document(
                task,
                BACKEND_STARTED,
                BACKEND_FINISHED,
                (output_ref,),
            )
        )
        execution_ref = _ref(
            f"v3-08a-execution-{task.identity.subject_id}-openclaw",
            execution_bytes,
        )
        self._store.add(output_ref, output_bytes)
        self._store.add(execution_ref, execution_bytes)
        model = task.model_request.primary
        receipt = {
            "schema": [
                OPENCLAW_RESPONSE_SCHEMA,
                OPENCLAW_TRANSPORT_CONTRACT_VERSION,
            ],
            "task_id": task.identity.task_id,
            "invocation_id": task.expected_provenance.invocation_id,
            "session_key": request.session_key,
            "status": "completed",
            "started_at": BACKEND_STARTED.isoformat(),
            "finished_at": BACKEND_FINISHED.isoformat(),
            "requested": [model.provider, model.model],
            "effective": [model.provider, model.model],
            "fallback": {"layer": "none", "reason": None, "proof": None},
            "execution_evidence": [execution_ref.ref, execution_ref.sha256],
            "staging_outputs": [[output_ref.ref, output_ref.sha256]],
            "usage": None,
            "validation_state": "unvalidated",
            "errors": [],
        }
        return _json_bytes(receipt)


class MemoryExecutionVerifier:
    def verify(
        self,
        task: AgentTask,
        result: AgentResult,
        execution: bytes,
        fallback: bytes | None,
    ) -> bool:
        if fallback is not None or result.provenance is None:
            return False
        try:
            actual = json.loads(execution)
        except Exception:
            return False
        expected = _execution_document(
            task,
            result.started_at,
            result.finished_at,
            tuple(item.artifact for item in result.outputs),
        )
        return actual == expected


class DiagnosticOutputValidator:
    """Independent deterministic validator over the fixed synthetic batch."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        self.calls = 0

    def validate(
        self,
        task: AgentTask,
        schema: bytes,
        outputs: tuple[ArtifactContent, ...],
    ) -> bool:
        self.calls += 1
        if schema != SCHEMA_BYTES or len(outputs) != 1:
            return False
        try:
            input_value = json.loads(self._store.read(task.input_refs[0]))
            actual = json.loads(outputs[0].content)
        except Exception:
            return False
        expected_label = EXPECTED_LABELS[task.identity.subject_id]
        return actual == _output_document(task, expected_label) and input_value == {
            "text": dict(SYNTHETIC_ITEMS)[task.identity.subject_id]
        }


def make_gateway(
    backend: AgentBackend, store: MemoryStore, validator: DiagnosticOutputValidator
) -> AgentGateway:
    return AgentGateway(
        backend=backend,
        artifacts=store,
        schemas=_SchemaSource(),
        evidence=MemoryExecutionVerifier(),
        validator=validator,
        clock=FixedClock(*GATEWAY_TIMES),
    )


class _SchemaSource:
    def read(self, schema: SchemaIdentity) -> bytes:
        if schema != SCHEMA:
            raise ValueError("unknown synthetic schema")
        return SCHEMA_BYTES


def pydantic_agent() -> Agent:
    # No tools are registered. The agent's configured model is test-only;
    # each invocation overrides it with a fixed in-memory SDK model.
    return Agent(TestModel(call_tools=[]), output_type=DiagnosticLabel)


class DiagnosticLabel(BaseModel):
    subject_id: str
    label: Literal["LOWERCASE_ONLY", "HAS_UPPERCASE", "HAS_DIGIT"]


def make_test_model_for(task: AgentTask, text: str) -> TestModel:
    item = json.loads(ITEM_BYTES[task.identity.subject_id])
    label = PYDANTIC_FIXTURE_LABELS[item["text"]]
    return TestModel(
        call_tools=[],
        custom_output_args={
            "subject_id": task.identity.subject_id,
            "label": label,
        },
    )


def incorrect_test_model(
    task: AgentTask, _text: str
) -> TestModel:
    return TestModel(
        call_tools=[],
        custom_output_args={
            "subject_id": task.identity.subject_id,
            "label": "HAS_DIGIT",
        },
    )


def wrong_subject_test_model(
    task: AgentTask, _text: str
) -> TestModel:
    return TestModel(
        call_tools=[],
        custom_output_args={
            "subject_id": "case-upper",
            "label": "LOWERCASE_ONLY",
        },
    )
