# Self-Evolution Documentation — Start Here

This directory documents the governed strategy self-evolution system introduced by issue #22.

If you are a new maintainer, operator, OpenClaw instance, or coding Agent, **do not start by editing strategy config**. Read the documents below in order.

## 1. Architecture

[`2026-08-11-self-evolution-shadow-loop.md`](./2026-08-11-self-evolution-shadow-loop.md)

Use this to understand:

- the trust boundary between OpenClaw, deterministic Python, and human authority;
- why proposals create shadow versions instead of mutating live;
- paired evaluation semantics;
- evidence/provenance binding;
- Promotion Gate behavior;
- stale-review protection;
- DB/ResearchBench snapshot binding;
- lifecycle locking, crash recovery, and audit;
- implementation mapping for #39/#40/#41/#42.

## 2. Operations runbook

[`self-evolution-runbook.md`](./self-evolution-runbook.md)

Use this when you need to **run the system**. It contains the complete operational path:

```text
default-off
→ safe isolated E2E
→ enable evolution
→ collect evidence
→ generate proposal
→ dry-run submission
→ materialize shadow
→ track experiment
→ accumulate live+shadow evidence
→ canonical evaluation
→ READY notification
→ explicit human PROMOTE / KEEP_SHADOW / RETIRE
→ audit / recovery
```

It also documents exact commands, runtime paths, status interpretation, failure handling, and rules an Agent must never bypass.

## 3. Orchestration details

[`orchestration-guide.md`](./orchestration-guide.md)

Use this for the OpenClaw orchestration modules, prompts, mutation budget, experiment states, and notification policy.

## 4. Paired-evaluation report schema

[`paired-eval-schema.md`](./paired-eval-schema.md)

Use this to understand the canonical live-vs-shadow evidence report and its provenance/metric fields.

## 5. Human promotion guide

[`../promotion-guide.md`](../promotion-guide.md)

Use this for the explicit `PROMOTE / KEEP_SHADOW / RETIRE` lifecycle boundary and operator-facing promotion semantics.

## 6. OpenClaw project prompts

Relevant project-scoped prompts:

- `openclaw/prompts/daily-review.md`
- `openclaw/prompts/evolution-review.md`
- `openclaw/prompts/proposal-generation.md`
- `openclaw/prompts/experiment-tracking.md`
- `openclaw/prompts/promotion-trigger.md`

These are project-specific. Do not generalize them into unrelated OpenClaw workspaces.

---

## Golden rule

```text
OpenClaw may propose.
Python may validate, materialize, and evaluate a shadow.
Only an explicit human action may make a candidate live.
```

If a deterministic guard blocks an evolution action, stop and report the reason. Do not find a lower-level path around the guard.
