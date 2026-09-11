# Dual-Judge Orchestration

## Architecture

The dual-judge system enforces a strict boundary between model execution and deterministic evaluation:

```
OpenClaw main orchestration (daily-review-sidecar cron, issue #142 P0-A split)
  -> prepare blind packet (Python: strips hindsight fields)
  -> spawn isolated Judge A subagent/session (OpenClaw)
  -> spawn isolated Judge B subagent/session (OpenClaw)
  -> each receives the same blind packet only
  -> each returns structured JSON independently
  -> persist both outputs under data/research-bench/judges/
  -> Python validates schema + no-hindsight constraints
  -> Python deterministically adjudicates Silver vs human-review
```

### Boundary

| Layer | Owner | Responsibility |
|-------|-------|---------------|
| Model execution | **OpenClaw** | Spawning isolated judge sub-agents, routing prompts/responses |
| Blind packet | **Python** (`dual_judge.prepare_blind_packet`) | Strip hindsight fields |
| Validation | **Python** (`dual_judge.validate_judge_output`) | Schema, enum, confidence, no-hindsight |
| Adjudication | **Python** (`dual_judge.adjudicate`, `dual_judge.run_dual_judge_offline`) | Silver vs human-review |
| Persistence | **Python** (`dual_judge.persist_judge_results`, `persist_adjudication`) | Write to runtime dirs |

`trader/dual_judge.py` must NOT become a second LLM runtime/provider layer.
No OpenAI/Anthropic SDK calls belong in Python.

## How to run a dual-judge evaluation

### From OpenClaw daily-review-sidecar orchestration

1. Python prepares the blind packet:
```python
from trader.dual_judge import prepare_blind_packet, format_blind_packet_for_prompt
blind = prepare_blind_packet(research_case)
prompt = format_blind_packet_for_prompt(research_case, cutoff_at, "judge-a")
```

2. OpenClaw spawns two isolated sub-agents:
```
sessions_spawn(task=<judge prompt with blind packet>, model=<model-a>)
sessions_spawn(task=<judge prompt with blind packet>, model=<model-b>)
```

3. Collect both JSON outputs and pass to Python for adjudication:
```python
from trader.dual_judge import run_dual_judge_offline, persist_judge_results, persist_adjudication

result = run_dual_judge_offline(case, judge_a_json, judge_b_json)
if result.all_succeeded:
    persist_judge_results(case_id, result)
    persist_adjudication(case_id, result)
```

### Silver auto-promotion

Two judges agreeing with confidence >= 0.75 → Silver auto-promotion.
Disagreement / low confidence / duplicate judge IDs → human review queue.

## Judge prompt template

See `evals/research/judge-prompt-template.md` for the versioned prompt.

## Judge sub-agent tool isolation

Judge sub-agents MUST operate **without** web/search/browser/exec tools.
Tool isolation is enforced via **dedicated judge agent configurations**
in OpenClaw, not via per-spawn parameters.

**Architecture: dedicated judge agents**

Configure two dedicated OpenClaw agents (e.g. `polymarket-judge-a`,
`polymarket-judge-b`) in the gateway config.  Each agent's
`agents.entries.*.tools` policy allows only the minimal tools needed to
read a blind packet and return structured JSON.

**Forbidden tools for judge agents** (must NOT appear in the agent's
`tools.allow` list):

- `web_search`, `web_fetch`, `browser`
- `tavily`, `twitter`
- `exec`, or any shell/runtime tool
- Any filesystem tool that could escape the blind packet directory
- Any tool that could access external information beyond the blind packet

**Spawning judge sub-agents**:

```
sessions_spawn(
  agentId: "polymarket-judge-a",
  task: <judge prompt with blind packet>,
  model: <model-a>
)
sessions_spawn(
  agentId: "polymarket-judge-b",
  task: <judge prompt with blind packet>,
  model: <model-b>
)
```

The `agentId` parameter selects the pre-configured agent entry, whose
`tools` policy is defined in the gateway config and cannot be overridden
by the spawning session.  This ensures tool restriction is enforced at
the agent policy level, not by per-call parameters.

**Rationale**: A judge with web access could discover the match result
(hindsight), violating the core no-hindsight constraint of the dual-judge
system.  Dedicated agents with scoped tool policies provide defence in
depth — even if the daily-review-sidecar prompt is buggy, the judge agent
cannot access forbidden tools.

**Runtime verification**: After configuring judge agents, verify the
effective tool list once via `/tools` or equivalent inspection in a
test spawn.  The effective tool list must NOT include any of the
forbidden tools listed above.

The Python side cannot enforce tool availability at the OpenClaw level,
but the daily-review-sidecar prompt must spawn judge sub-agents using the
correct `agentId` values (`polymarket-judge-a` / `polymarket-judge-b`).

**Provenance**: Each judge result persisted to
`data/research-bench/judges/` must include an external provenance
envelope with:

- `session_key` — the OpenClaw session key of the judge sub-agent
- `run_id` — the OpenClaw run ID
- `model` — the model identifier used for the judge

These fields are **externally bound** (assigned by OpenClaw
orchestration), not self-reported by the model.  `persist_judge_results()`
accepts a `provenance` dict and injects it into each stored file.
