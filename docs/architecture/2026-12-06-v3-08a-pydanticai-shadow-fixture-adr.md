# V3-08A PydanticAI synthetic shadow fixture

**Disposition:** FIXTURE for the V3-08 milestone table row in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md).

## Scope

This slice is one optional, local-only offline comparison for a synthetic
diagnostic label classification task. Its inputs are the fixed strings
`mip`, `QAZ`, and `vuk-7`. The closed labels are
`LOWERCASE_ONLY`, `HAS_UPPERCASE`, and
`HAS_DIGIT`. The expected subject-to-label pairs are
declared independently by the test evaluator.

The fixture runs each immutable input through the existing
`OpenClawBackend` with a one-call in-memory fake transport and a
test-only `PydanticAIBackend` using the real Pydantic AI SDK's in-memory
test models. Both results reuse the existing `AgentTask` /
`AgentResult` contracts and pass through the existing `AgentGateway`
and deterministic output validator. The Pydantic side calls
`Agent.run_sync` under `Agent.override`; no tools are registered, and
`models.ALLOW_MODEL_REQUESTS = False` blocks requests to non-test models.
`TestModel(call_tools=[])` produces controlled structured outputs, including an
intentional wrong label for the validation rejection. `FunctionModel`
raises a sentinel-bearing fixture exception that is converted into the
closed `FAILED + INTERNAL` result state with no exception text exposed. No
files or external services participate in fixture execution.

## Fixed observed batch

For each of the three strings, the two adapters received the same exact
input artifact reference and independently passed the same expected label
assertion. The accepted output bytes matched exactly:

| Synthetic input | Expected label | OpenClaw fake | PydanticAI TestModel |
| --- | --- | --- | --- |
| `mip` | `LOWERCASE_ONLY` | accepted | accepted |
| `QAZ` | `HAS_UPPERCASE` | accepted | accepted |
| `vuk-7` | `HAS_DIGIT` | accepted | accepted |

An intentionally incorrect but schema-shaped PydanticAI output was rejected
by the independent gateway validator as `validation_error`. A separate
FunctionModel exception mapped to `backend_failed` with no bundle and without
leaking its sentinel text. Fixture timestamps, provenance identifiers, and
code revision are fixed test constants. Usage is unobserved and omitted.

## Reproduction and evidence

The SDK API was checked against the official
[Pydantic AI testing guide](https://pydantic.dev/docs/ai/guides/testing/) and
[installation guide](https://pydantic.dev/docs/ai/overview/install/). The
local isolated environment ran Python 3.12.8 with
`pydantic-ai-slim==2.79.0`. That exact SDK version was also smoke-tested
in memory with model requests disabled before the fixture was implemented.
The dedicated command is:

```powershell
$env:RUN_V3_08A_PYDANTICAI = "1"
$env:PYTHONPATH = "D:\Dev\cache\temp\codex-v3-08a-pydanticai-shadow-fixture"
D:\Dev\cache\temp\codex-v3-08a-pydanticai-shadow-fixture-test-cache\venv\Scripts\python.exe -m pytest -q tests\test_v3_08a_pydanticai_shadow_fixture.py
```

Final focused local validation on the implementation files passed the
four opt-in V3-08A tests with zero skips and the directly affected existing
OpenClaw backend and Agent Gateway tests; combined result: **306 passed**.
Ruff on the two new Python files and `git diff --check` passed.

The module is skipped before importing the optional SDK unless the opt-in
environment variable is exactly `1`. An opted-in run fails if
Pydantic AI is missing. Ordinary tests and the unchanged remote Linux CI
jobs do not install or claim to exercise Pydantic AI; their coverage remains
the existing OpenClaw/Gateway fixture suite. The local opt-in run supplies
the additional SDK-integration evidence.

## Limits and governance

All model outputs in this ADR are deterministic synthetic fixture outputs.
The result does not establish real model quality, provider behavior, latency
or cost equivalence, recovery behavior, or production authority. It adds no
production composition, routing, dependency, runtime configuration, CI
configuration, or strategy/research behavior, and does not complete the
V3-08 phase. It creates no new #181 semantic-port ledger item: the fixture
has no V2 production incident or business semantic to port.
