"""V3-08A opt-in offline Pydantic AI shadow fixture.

Run only in the isolated local test environment with
RUN_V3_08A_PYDANTICAI=1. Ordinary and Linux CI runs skip this optional test
before importing the SDK; the opt-in run fails if the SDK is absent.
"""

from __future__ import annotations

import importlib.util
import json
import os

import pytest

if os.environ.get("RUN_V3_08A_PYDANTICAI") != "1":
    pytest.skip(
        "V3-08A is an opt-in local SDK fixture",
        allow_module_level=True,
    )

if importlib.util.find_spec("pydantic_ai") is None:
    pytest.fail(
        "RUN_V3_08A_PYDANTICAI=1 requires the optional Pydantic AI SDK",
        pytrace=False,
    )

from fixtures.v3_08a_pydanticai_shadow_fixture import (
    BACKEND_FINISHED,
    BACKEND_STARTED,
    EXPECTED_LABELS,
    ITEM_BYTES,
    LABELS,
    SYNTHETIC_ITEMS,
    DiagnosticOutputValidator,
    FixedClock,
    MemoryOpenClawTransport,
    MemoryStore,
    PydanticAIBackend,
    incorrect_test_model,
    make_gateway,
    make_task,
    make_test_model_for,
    pydantic_agent,
    wrong_subject_test_model,
)
from pydantic_ai import models
from pydantic_ai.models.function import FunctionModel

from trader.agents.backends.openclaw import OpenClawBackend
from trader.agents.contracts import ResultStatus, SafeErrorCode
from trader.agents.gateway import GatewayReason

# Fail closed if this module accidentally uses a configured real model.
models.ALLOW_MODEL_REQUESTS = False


def _pydantic_gateway(
    store: MemoryStore,
    *,
    model_for=make_test_model_for,
):
    agent = pydantic_agent()
    backend = PydanticAIBackend(
        agent,
        store,
        FixedClock(BACKEND_STARTED, BACKEND_FINISHED),
        model_for,
    )
    validator = DiagnosticOutputValidator(store)
    gateway = make_gateway(backend, store, validator)
    return gateway, backend, validator


def _openclaw_gateway(store: MemoryStore):
    transport = MemoryOpenClawTransport(store)
    backend = OpenClawBackend(
        transport=transport,
        clock=FixedClock(BACKEND_STARTED, BACKEND_FINISHED),
    )
    validator = DiagnosticOutputValidator(store)
    gateway = make_gateway(backend, store, validator)
    return gateway, transport, validator


def test_offline_shadow_batch_matches_independent_labels() -> None:
    """Compare only fixed synthetic outputs; this is not a model quality eval."""
    models.ALLOW_MODEL_REQUESTS = False
    assert LABELS == (
        "LOWERCASE_ONLY",
        "HAS_UPPERCASE",
        "HAS_DIGIT",
    )
    assert tuple(ITEM_BYTES) == tuple(EXPECTED_LABELS)

    for subject_id, text in SYNTHETIC_ITEMS:
        openclaw_task = make_task(subject_id, "openclaw")
        pydantic_task = make_task(subject_id, "pydantic-ai")
        assert openclaw_task.input_refs == pydantic_task.input_refs
        assert json.loads(ITEM_BYTES[subject_id]) == {"text": text}

        baseline_store = MemoryStore()
        baseline, transport, baseline_validator = _openclaw_gateway(baseline_store)
        baseline_outcome = baseline.run(openclaw_task)

        trial_store = MemoryStore()
        trial, backend, trial_validator = _pydantic_gateway(trial_store)
        trial_outcome = trial.run(pydantic_task)

        assert baseline_outcome.reason is GatewayReason.ACCEPTED
        assert trial_outcome.reason is GatewayReason.ACCEPTED
        assert baseline_outcome.bundle is not None
        assert trial_outcome.bundle is not None

        baseline_payload = json.loads(
            baseline_outcome.bundle.outputs[0].content
        )
        trial_payload = json.loads(trial_outcome.bundle.outputs[0].content)
        expected = EXPECTED_LABELS[subject_id]
        assert baseline_payload["label"] == expected
        assert trial_payload["label"] == expected
        assert baseline_outcome.bundle.outputs[0].content == (
            trial_outcome.bundle.outputs[0].content
        )
        assert len(transport.calls) == 1
        assert backend.calls == 1
        assert baseline_validator.calls == trial_validator.calls == 1
        assert trial_outcome.bundle.result.validation_state.value == "unvalidated"


def test_gateway_rejects_sdk_structured_output_with_wrong_label() -> None:
    """The local evaluator rejects a well-formed but intentionally wrong tag."""
    models.ALLOW_MODEL_REQUESTS = False
    task = make_task("case-lower", "pydantic-ai")
    store = MemoryStore()
    gateway, backend, validator = _pydantic_gateway(
        store,
        model_for=incorrect_test_model,
    )

    outcome = gateway.run(task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert outcome.bundle is None
    assert backend.calls == 1
    assert validator.calls == 1


def test_function_model_failure_maps_to_fixed_safe_status() -> None:
    """A called FunctionModel maps to exactly FAILED plus INTERNAL."""
    models.ALLOW_MODEL_REQUESTS = False
    task = make_task("case-lower", "pydantic-ai")
    store = MemoryStore()
    callback_calls: list[bool] = []

    def failing_model(_messages, _info):
        callback_calls.append(True)
        raise RuntimeError("fixture failure SECRET-MUST-NOT-ESCAPE")

    def model_for_failure(_task, _text):
        return FunctionModel(failing_model)

    gateway, backend, validator = _pydantic_gateway(
        store,
        model_for=model_for_failure,
    )

    outcome = gateway.run(task)

    assert callback_calls == [True]
    assert outcome.reason is GatewayReason.BACKEND_FAILED
    assert outcome.bundle is None
    assert backend.calls == 1
    assert len(backend.results) == 1
    result = backend.results[0]
    assert result.task is task
    assert result.status is ResultStatus.FAILED
    assert result.errors == (SafeErrorCode.INTERNAL,)
    assert validator.calls == 0
    assert "SECRET-MUST-NOT-ESCAPE" not in repr(outcome)
    assert "SECRET-MUST-NOT-ESCAPE" not in repr(result)


def test_gateway_rejects_sdk_output_bound_to_other_subject() -> None:
    """The gateway checks the SDK-reported subject independently."""
    models.ALLOW_MODEL_REQUESTS = False
    task = make_task("case-lower", "pydantic-ai")
    store = MemoryStore()
    gateway, backend, validator = _pydantic_gateway(
        store,
        model_for=wrong_subject_test_model,
    )

    outcome = gateway.run(task)

    assert outcome.reason is GatewayReason.VALIDATION_ERROR
    assert outcome.bundle is None
    assert backend.calls == 1
    assert validator.calls == 1
    assert backend.results[0].status is ResultStatus.COMPLETED
