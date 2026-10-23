# V3-04V3e1b sequence-4 terminal-inventory pair audit

Status: **FROZEN CODEX PLAN — implementation pending**  
Date: 2026-10-23  
Parent / semantic ledger: #143 / #181  
Predecessor: V3-04V3e1a, PR #464, merged to isolated `v3` at
`a00dc1df0c333268654d7f25eb786f6db4423aae`  
Base and sole merge target: `v3` at that exact commit  
Plan, module/safety boundaries, acceptance criteria, and independent review: Codex  
Concrete code/tests and review fixes: Claude Code, operator-configured model

## Decision and feasibility

Extend the e1a occurrence-scoped read-only audit so its sequence-4
`SPAWN COMPLETED` observation is positive only after independently rebuilding
the complete c4c1 terminal inventory from the same SQLite read snapshot and
matching the recomputed classification, canonical inventory fingerprint, and
derived inventory id to the exact c4c1 pair carried in sequence 4. The e1a
manifest-bound descriptor proof remains a prerequisite, not an inventory
trust anchor. The resulting observation remains an audit observation and says
only that the sequence-4 inventory pair is independently verified; downstream
work remains unproven.

**Feasibility: GO, read-only characterization is sufficient to proceed.** The
current V3 schema durably stores all inputs needed for this bounded
reconstruction:

- c4b2 provider-attempt authorization rows retain the canonical request
  payload, occurrence and unit/descriptor bindings, identity/fingerprint
  columns, and store `recorded_at`;
- c4b2 immutable provider-outcome rows retain the original accepted/rejected/
  unknown result, handle/reason, complete bindings, canonical payload, and
  store `recorded_at`;
- c4b3a reconciliation rows retain each immutable observation, its complete
  request/original-outcome binding, canonical payload and recorded time.

The e1a transaction seam can read these occurrence-scoped tables alongside its
existing registration, parent/event chain, checkpoints, manifest, and attempt
requests. Existing strict c4b2/c4b3a row decoders recompute payload
fingerprints and compare every redundant column. Existing c4b3b terminal
truth rules derive original-versus-reconciled classification and the
unit-proof identities; existing c4c1 contracts define unit ordering,
inventory classification, canonical fingerprint payload, and domain-separated
inventory id. Characterization must pin that a full recomputation from these
persisted inputs equals a genuine fixture inventory's pair, while the
implementation must never use the fixture's pair/proofs as its evidence.
Unknown outcomes without a terminal c4b3a decision remain unproven and block a
positive inventory result. No schema migration or additional persistent field
is required.

The one source of trust is the exact validated durable scene read in this
invocation. Do not trust or adopt a caller-supplied genuine completion,
terminal proof, or inventory; any capability/result created transiently to
reuse an unchanged predecessor verifier must be freshly regenerated from the
decoded rows of this exact snapshot and cannot substitute for those rows.
Never copy the sequence-4 pair and re-hash it as a trust anchor. Do not use
mutable parent status, process/service memory, provider calls, or separate
transactions as evidence.

## Frozen module and safety boundaries

Allowed implementation scope:

- extend `trader/persistence/sidecar_prepare_spawn_audit_read.py` and its plain
  scene value contract to include the complete bounded occurrence-scoped
  provider attempt, original outcome, and reconciliation rows from the same
  existing `BEGIN`/`COMMIT` read transaction;
- extend `trader/application/sidecar_prepare_spawn_audit.py` to independently
  validate those decoded facts, derive the complete descriptor-ordered
  terminal proof projection and c4c1 inventory classification/fingerprint/id,
  and compare all three to sequence-4 evidence;
- add/adjust the focused isolated tests and this ADR only, plus the narrow
  e1a-to-e1b public exports only if required by the established V3 module
  convention.

No new schema, table, write, public reader transaction, background worker,
provider/Agent invocation, reconciliation, repair, retry, dispatch, result
acceptance/publication, child execution, or downstream completion behavior.
No production callsite, CLI/API/UI, Product Control, Prefect, cron, alert,
notification, delivery gate, global GREEN, V2/master/live DB, trading, strategy,
risk, research, or approval changes. Never merge `master` and `v3`.

Provider rows are read by occurrence using finite SQL `LIMIT`s and cursor
iteration, with one overflow probe row per collection. Freeze the bounds from
the predecessor contracts: no more than 64 attempt rows, 64 outcome rows, 64
descriptor units, and 8 reconciliation observations per authorization (at
most 512 observation rows in the complete occurrence batch). Preflight
payload lengths and aggregate bytes before materializing payloads. Any
overflow, duplicate, orphan, extra, missing, reordered, cross-occurrence,
cross-unit, cross-authorization, wrong-outcome, or unknown-version fact is
visible corruption/unsupported evidence, never truncation, absence, or a
positive result. An outcome without an authorization, a reconciliation without
its exact original outcome, repeated terminal decisions, or any unresolved
UNKNOWN is never upgraded to terminal truth.

Retain the e1a one-read-view boundary, SQL-origin/rollback uncertainty
handling, fixed redacted failure vocabulary, and existing row-budget behavior.
No fetched value or hostile exception text may leak through the audit or repr.
All tests use `tmp_path` and isolated V3 stores only; never open or move
`data/` or `data/trader.db`.

## Implementation steps for Claude Code

1. Add a focused characterization of feasibility over a real isolated c4b2 →
   c4b3a → c4b3b → c4c1 fixture. Demonstrate that independently derived
   descriptor-ordered proof semantics yield the exact full c4c1 classification,
   canonical bytes/fingerprint, and id using only persisted rows plus the e1a
   read view. Record the exact durable columns/codecs and any tested limits.
2. Extend the e1a persistence seam with strict occurrence-bounded reads for
   attempt, outcome, and reconciliation tables. Reuse the predecessor codecs;
   keep all reads and redundant-column checks inside the existing single read
   transaction. Expose only a frozen plain scene, not raw connection/cursor or
   SQL capabilities.
3. Extend application validation to map each c4a descriptor unit to exactly
   one persisted c4b1 request, c4b2 authorization/outcome, and c4b3a terminal
   proof source. Reuse existing c4b3b terminal derivation and c4c1 canonical
   payload/id builders (extract a pure shared helper only if required to avoid
   duplicating their canonical contract). Derive the full inventory pair from
   those independently validated records, then byte-for-byte compare
   classification, fingerprint, and id against the sequence-4-carried pair.
4. Tighten the positive classification/result wording to “inventory pair
   independently verified; downstream unproven.” Keep absence, partial
   prefixes, UNKNOWN, wrong chain/outcome, forgery, limit overflow, locks,
   SQL, COMMIT, and rollback uncertainty fail-visible and never green.
5. Add adversarial tests for missing/extra/duplicate/orphan rows, wrong
   occurrence/unit/descriptor/authorization/outcome links, reordered and
   repeated reconciliation history, unresolved UNKNOWN, accepted-handle
   aliasing, forged sequence-4 inventory fingerprint or id, re-fingerprinted
   plausible but false rows, over-limit rows/payloads, injected hostile
   cursors/exceptions, and a competing writer proving one coherent read view.
6. Run focused audit/c4b2/c4b3a/c4b3b/c4c1 regressions, all V3 regressions,
   Ruff and diff/scope checks. Run the Agent fixture smoke only if Agent
   behavior/orchestration was touched. Report exact counts and exclusions;
   do not inspect or run against live data.

Claude Code must not approve its own changes. Codex independently reviews the
exact PR head adversarially and sends concrete findings back for repair. The
exact final PR head must have Linux `focused-tests`, `v3-characterization`, and
`full-suite` all green. The existing full-suite CI budget is 35 minutes and
must not be extended or bypassed. Merge only to `v3` after Codex records review
PASS and all required checks pass; then update #143/#181 consumed and
unconsumed semantics, fast-forward the clean primary `v3`, and safely archive
this task worktree/branch.

## Acceptance matrix

| Area | Required evidence |
|---|---|
| Feasibility | Independent reconstruction from persisted attempt/outcome/history rows matches a genuine fixture inventory pair; no copied pair/proof is used as the expected value. |
| Transaction | Occurrence registration, parent/checkpoint/manifest/attempt rows, and every provider attempt/outcome/reconciliation row come from one SQLite snapshot. A writer committing during the read cannot split fields across views. |
| Exact inventory | Complete ordered units and terminal proof semantics produce matching classification, canonical inventory fingerprint bytes, fingerprint, and derived id; sequence-4 pair is compared only afterward. |
| Fail visible | Missing, partial, extra, duplicate, orphan, malformed, unknown, unresolved UNKNOWN, contradictory, wrong-linked, forged, oversized, or hostile rows never become absence or positive classification. |
| Resource bounds | SQL/cursor/payload/aggregate budgets are enforced before unbounded iteration or payload materialization; one overflow probe detects excess. |
| Failure safety | BEGIN/read/COMMIT/ROLLBACK/lock uncertainty is `READ_UNAVAILABLE`; present corruption is `CORRUPT_OR_UNSUPPORTED`; errors and reprs remain fixed and value-free. |
| Scope | No writes/schema/production caller/runtime action/notification/delivery gate/V2/master/live DB/trading changes. Isolated `tmp_path` evidence only. |
| Review/release | Codex exact-head review PASS; exact-head Linux focused-tests, V3 characterization, and full suite green within 35 minutes; merge to `v3` only, ledger update, clean fast-forward. |

## Explicitly unconsumed

The audit proves only the sequence-4 c4c1 terminal-inventory pair against its
persisted per-unit source facts. It does not prove child registration/binding,
child execution, result acceptance/publication, final delivery, parent
finalization, cross-occurrence completeness, alerting, or any response to an
anomaly. It does not authorize a writer or complete the broader #260 audit.

## Codex independent review record

**Implementation exact-head review: PASS** on `957bc6e` (the implementation
commit, based on the frozen `a00dc1d` predecessor). Two review findings were
returned to Claude Code and fixed before PASS:

1. Occurrence-only provider row queries could hide a row whose redundant
   occurrence column was cross-wired while its association key still belonged
   to the audited chain. The bounded reads now include the requested
   occurrence or the same snapshot's known attempt/authorization keys, then
   fail visibly on a wrong redundant occurrence value. Adversarial tests cover
   attempt, outcome, and reconciliation rows and the terminal-original case.
2. SQLite `length(TEXT)` measures characters, not the UTF-8 byte ceilings used
   by the provider codecs. The three new provider preflights now measure
   `length(CAST(payload_json AS BLOB))`; multibyte tests prove the full payload
   query is not issued after a byte-bound rejection.

Final local validation on the implementation tree: focused e1b audit suite
**89 passed**; all V3 suites **5,817 passed / 482 skipped**; changed-file Ruff
**passed**; `git diff --check` **passed**. The exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks remain mandatory, with the
existing 35-minute full-suite budget unchanged. Merge remains blocked until
those checks are green.
