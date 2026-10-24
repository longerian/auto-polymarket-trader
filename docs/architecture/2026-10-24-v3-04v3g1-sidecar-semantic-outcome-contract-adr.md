# V3-04V3g1 — daily-review-sidecar semantic outcome contract ADR

- Date: 2026-10-24
- Base: `origin/v3` at `93fd52fa1b7ceedce4b2a896cc0f14ddc321744a` (PR #472 squash)
- Umbrella: #143 and #181
- Disposition: additive isolated V3 domain contract; production behavior change: no

## Decision

Freeze an immutable, serializable vocabulary that keeps three independent facts
separate:

1. operational execution/flow completion;
2. existing `DomainJob` status and durable sidecar checkpoint progress;
3. claimed semantic outcome and the evidence references that a future,
   independent verifier would need to assess it.

The vocabulary is descriptive only. This slice adds no reducer, reconciliation,
completeness rule, evidence verifier, outcome inference, success/GREEN decision,
runtime integration, persistence, or consumer. Existing `DomainJob`, checkpoint,
sidecar, and Product Control state machines and error semantics remain unchanged.

## Frozen public names and values

- `SidecarOperationalCompletion`: `NOT_STARTED`, `RUNNING`, `COMPLETED`,
  `FAILED`, `UNKNOWN`. This reports only the operational task/flow observation;
  it does not carry DomainJob/checkpoint or semantic authority.
- `SidecarSemanticOutcome`: `GREEN`, `DEGRADED`, `PARTIAL`, `NO_OP`, `UNKNOWN`.
  `GREEN` is the vocabulary token for semantic success; it is not independently
  verified by construction, enum membership, operational status, process exit,
  Prefect state, or checkpoint completion.
- `SidecarSemanticEvidenceRefs`: immutable references for the expected coverage
  description, observed coverage evidence, and independent verification
  evidence. References are opaque non-empty strings, never evidence contents.
- `DailyReviewSidecarSemanticOutcome`: immutable pair of a semantic outcome and
  its evidence references. `GREEN` structurally requires all three references;
  the record remains an unverified claim until a future independent verifier
  validates freshness, lineage, complete expected provider/candidate/source
  coverage, and consistency. Presence of a reference is not proof.

The coverage reference is opaque here. This ADR does not invent coverage keys,
thresholds, cardinality, source/provider/candidate relationships, or rules for
classifying `NO_OP`, `PARTIAL`, or `DEGRADED`. A future verifier must resolve the
references and independently establish the expected coverage set and its full
match before it can accept `GREEN`. Missing, stale, malformed, contradictory,
or unresolvable evidence cannot establish `GREEN`; until a separately approved
verifier contract exists, consumers must treat the claim as unverified/unknown.

## Module and data boundary

- New pure domain module: `trader/jobs/sidecar_semantic_outcome.py`.
- New hermetic tests: `tests/test_v3_sidecar_semantic_outcome.py`.
- Imports are limited to Python standard library and existing pure
  `trader.jobs` types if required. No storage, application, persistence,
  Product Control, Agent, runtime, scheduler, Prefect, OpenClaw, configuration,
  CLI, filesystem, network, or clock dependency.
- Frozen/slots records and strict exact-type validation; canonical JSON
  round-trip/strict decoding is included only if it can be implemented without
  adding new serialization conventions or evidence semantics. No mutable
  containers or raw evidence bodies.
- The new module is imported through its explicit module path and does not
  widen `trader.jobs.__all__`. The existing exact package/import-boundary
  characterization in `tests/test_v3_jobs_error_taxonomy.py` may be amended
  only to account for Python's new `sidecar_semantic_outcome` module binding;
  its semantic exports and allowed import boundary otherwise remain unchanged.
- Existing `JobStatus`, `DailyReviewSidecarOccurrence`, checkpoint records,
  checkpoint append/continuation rules, and error mappings are read-only
  references in the contract; do not edit or widen them.

## Acceptance matrix

| Case | Required contract result |
|---|---|
| Operational `COMPLETED` or exit-success observation alone | Never creates or implies `GREEN` |
| DomainJob `COMPLETED` and all eight checkpoints | Still no semantic outcome inference |
| `GREEN` without expected coverage, observed coverage, or independent verifier reference | Reject construction |
| `GREEN` with all references present | Represent only an unverified claim; do not assert verifier pass or coverage match |
| Missing evidence / absent outcome | `UNKNOWN` is representable; never upgrade to `GREEN` |
| Stale, contradictory, or unverifiable evidence | Contract cannot validate it; no API returns `GREEN` as a verified result |
| `NO_OP`, `PARTIAL`, `DEGRADED` | Distinct values, with no invented business classification rule |
| Booleans, strings in place of enums, blank/non-string refs, extra or malformed serialized fields | Reject deterministically and without echoing supplied values |
| Existing sidecar/domain state | No state-machine or error-semantic changes |

Tests use pure values and `tmp_path` only. No test opens `data/` or
`data/trader.db`. Include regression characterizations for #142/#226 zero-spawn
or non-finalize, #233/#247 operational-complete with stale/missing semantic
evidence, and source-set shrink/contradiction as input descriptions; do not
copy production data or claim trajectory proof.

## Explicitly excluded

No Prefect package/dependency/flow/deployment/schedule/worker, no production or
OpenClaw/Gateway/Agent invocation, no C2a/C2b write or sidecar phase execution,
no checkpoint append, no child/parent terminalization, no report delivery, no
Product Control API/UI wiring, no production runtime/cron/DB/data access, no
V2/`master` edits or merge, and no trading/strategy/research regime/risk/
approval/execution changes. Do not consume d5d2 trust-anchor choices or invent a
C6a child-to-receipt bridge.

## Review and validation gate

Claude Code implements only this ADR's files and resolves Codex findings.
Codex performs an independent exact-head adversarial review. The PR targets
`v3` only. Required evidence: focused contract tests, V3 characterization,
packaging checks, Ruff, compile checks, diff/scope review, and exact-head Linux
`focused-tests`, `v3-characterization`, and `full-suite` all green. Preserve the
existing 35-minute full-suite budget. Merge only after Codex explicitly records
review PASS and required CI is green.
