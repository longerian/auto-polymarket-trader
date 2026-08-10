# Dual-Judge Orchestration

## Architecture

The dual-judge system enforces a strict boundary between model execution and deterministic evaluation:

```
OpenClaw main orchestration (daily-review cron)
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

### From OpenClaw daily-review orchestration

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

Judge sub-agents MUST be spawned **without** web/search/browser tools. The
``sessions_spawn`` call for each judge must only include the minimal tools
needed to read the blind packet and return structured JSON.

**Forbidden tools for judge sub-agents:**

- `web_search`, `web_fetch`, `browser`
- `tavily`, `twitter`
- Any tool that could access external information beyond the blind packet

**Rationale**: A judge with web access could discover the match result
(hindsight), violating the core no-hindsight constraint of the dual-judge
system.

**Enforcement**: This is an architectural constraint documented for the
OpenClaw orchestrator. The Python side cannot enforce tool availability,
but the daily-review prompt must specify restricted tools when spawning
judge sub-agents.
