# V3-09A4 per-candidate research-result fixture contract (#650)

**Disposition:** `FIXTURE`/`CONTRACT`; first small synthetic semantic
absorption of issue #650 into the V3 track per the V3 implementation
plan's #654 alignment row. It does not complete V3-09A, capture a real
decision, port any V2 read-side fallback, or run any backfill.

## Scope and rollback

Three new files on this slice branch:
`trader/application/candidate_research_result.py` (inside the
guard-exempted V3 `application` package: no `V3_STANDALONE_MODULES`
registration, no package `__init__` import change),
`tests/test_v3_candidate_research_result.py`, and this note. No V2,
domain, store, config, CI, workflow, or `data/` file changes. No
migration is needed; rollback is deleting the three files.

## Design

The #650 failure mode: a valid v2 market-blind research artifact
silently disappeared from the consumer path when its producing
strategy's lifecycle changed to RETIRED. The absorbed contract pins the
opposite invariants, V3-natively and synthetically:

- **Exactly attributable per-candidate result.** One record is the
  typed tuple (artifact document, producer identity, artifact type,
  recorded instant). The document is the closed v2 forecast field set
  (schema_version=2, market_id, researched_at, forecast_probabilities
  home/draw/away as decimal strings in [0,1] summing to one within
  1e-6). A record whose market_id differs from the consumer's expected
  market fails typed attribution; it can never silently satisfy
  another candidate.
- **Producer/source identity is typed.** `ProducerIdentity(source,
  strategy_id, lifecycle)` with `RETIRED` a first-class
  `ProducerStrategyLifecycle` member. The lifecycle is bound at record
  construction and never re-derived.
- **Lifecycle independence (the core #650 invariant).** The
  completeness verdict projects from the record alone: it reads no
  workflow stage, no sibling candidate, no clock, and no producer
  lifecycle. Tests consume the same document bytes under ACTIVE,
  SHADOW, and RETIRED producers and before/after a lifecycle change;
  validity and completeness are unchanged.
- **Pinned artifact type and schema version.** Exactly one artifact
  type (`per-candidate-research-forecast`) and one consumed schema
  version (2); anything else is a typed failure, not a silent drop.
- **Strict decode at the trust boundary.** Duplicate JSON keys at any
  nesting, non-UTF-8, surrogates, floats, noncanonical integers, and
  non-object payloads raise `ValueError` before any verdict; bad
  document shape maps to one typed fixed-text failure kind that echoes
  no bytes.

## Trust limits

This fixture is architecture-decoupled from L-014 write-once
persistence: the module imports nothing from
`trader.decision_evidence` or `trader.decision_evidence_store` and
writes nothing. It authenticates nothing: a coherently altered document
with a matching market_id is indistinguishable from the original, and
producer identity is caller-supplied metadata, not a verified claim.
The V2 read-side fallback and `scripts/t24_v2_research_backfill.py`
stay in V2; nothing is ported or run here. Everything is synthetic and
in-process; no V2 history, live DB, cron, strategy, risk, approval
logic, or production research regime is touched.

## Gaps

Real capture at V2/V3 consumption points; negative-result field
absorption (veto_reasons/limitations/contrary_case as first-class
contract fields, per #104 semantics); binding the contract to a
workflow-projection agreement read model; evidence-store
integration if a later slice decides to couple this to L-014; and the
D2 trusted-source decision, which stays separate and untouched.
