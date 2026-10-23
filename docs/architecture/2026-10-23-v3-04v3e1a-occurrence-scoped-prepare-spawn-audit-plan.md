# V3-04V3e1a occurrence-scoped PREPARE/SPAWN evidence audit

Status: **FROZEN CODEX PLAN — implementation pending**  
Date: 2026-10-23  
Parent / semantic ledger: #143 / #181  
Base and sole merge target: `v3` at `18f8693e33797d92b8b1401eec43fb78c28344cc` (PR #463)  
Plan, safety boundary, acceptance criteria, and independent review: Codex  
Concrete code and tests: Claude Code, operator-configured model

## Decision

Add one explicit-occurrence, read-only audit of durable daily-review PREPARE
and SPAWN evidence. This is the first narrow out-of-band completeness
foundation for #260. It reports observations about the durable chain; it never
returns GREEN, complete, successful, or permission to continue work.

The occurrence identifier selects the audit scope only. It supplies no expected
task count, work plan, task identity, SPAWN evidence, or trust. Read one
SQLite-consistent view from the isolated V3 `CandidateStore` connection. In
that view, strictly prove the registered occurrence and parent/checkpoint
lineage, strictly decode the immutable V3-04V3c1 PREPARE manifest if present,
and inspect its expected task identities alongside the durable SPAWN INTENT and
SPAWN COMPLETED checkpoint evidence. Derive expected work exclusively from the
validated manifest's ordered work items and tasks. Never infer expected work
from caller counts, a `c4c2` completion object, parent job status, process exit,
or an empty collection.

The existing `get_prepare_manifest()` reader validates the content-addressed
manifest and its occurrence/parent/sequence-1 PREPARE INTENT binding, but owns
its own transaction. The existing d3c4a unified structural proof begins from a
genuine c4c2 SPAWN completion and therefore cannot audit the missing-SPAWN
case. Neither public reader may be composed after separate commits and called
one snapshot. The new audit needs a private persistence read seam that reuses
the existing strict decoders and pure validators without nesting transactions,
or it must stop at this plan with a documented feasibility gap. It must not
weaken either reader or make c4c2 completion a prerequisite for observing its
absence.

## Closed result vocabulary and interpretation

Return one immutable redacted observation with a closed classification and
manifest-derived expected task count/identities only when the manifest is
strictly present and valid:

- `MISSING_PLAN`: a registered occurrence with a strictly valid parent and
  checkpoint-chain view has no manifest row in the same read view. This
  includes the valid empty checkpoint prefix before PREPARE INTENT as well as
  a valid sequence-1 PREPARE INTENT with no manifest. It carries no expected
  task count or identity. A chain at or past sequence 2 without the manifest
  remains corruption, never absence.
- `EXPECTED_SPAWN_MISSING`: the validated manifest defines one or more tasks,
  but the durable SPAWN evidence required by the checkpoint contract is absent
  or has not reached its validated SPAWN COMPLETED boundary. This describes
  missing durable evidence only; it does not assert that no provider call
  happened.
- `SPAWN_EVIDENCE_PRESENT_BUT_DOWNSTREAM_UNPROVEN`: the exact checkpoint chain
  includes a valid SPAWN COMPLETED record bound to the PREPARE manifest. This
  says nothing about child registration, child execution, accepted outputs,
  delivery, or run completeness.
- `ZERO_EXPECTED_TASKS`: only if a strictly valid persisted manifest contract
  can represent this case; report it as an observation and never treat the
  empty set as success. If the current manifest contract disallows zero tasks,
  such a stored row is corruption, not a zero-count result.
- `READ_UNAVAILABLE` / `CORRUPT_OR_UNSUPPORTED`: fixed-text fail-visible
  categories for lock/SQL/transaction uncertainty and malformed, inconsistent,
  oversized, unknown-version, or cross-wired durable evidence. They are never
  downgraded to absence.

If SPAWN evidence is present but the chain is partial, duplicated, out of
order, linked to another occurrence/manifest, or otherwise invalid, return
corruption/unsupported rather than a missing or present classification. A
historical or terminal parent is reported as an observation/blocker and never
rewritten or interpreted as successful SPAWN. Extra or duplicate SPAWN units
relative to the exact manifest-derived task set are corruption. A valid
sequence-4 checkpoint proves only that checkpoint fact; it does not prove
child registration or downstream work.

The classification vocabulary is intentionally smaller than #260. It makes no
claim about expected judge transcripts/artifacts/deliveries, completeness over
multiple occurrences, alert routing, or any action following an anomaly.

## Persistence and safety boundary

- One repository-owned plain SQLite `BEGIN`/`COMMIT` read transaction covers
  occurrence registration, parent projection and complete bounded event chain,
  checkpoint prefix (including the valid empty prefix), PREPARE manifest row
  and its redundant columns, and any
  child registration/binding rows that this slice can safely validate through
  existing strict contracts. The first occurrence-scoped query starts the
  snapshot. No sequence of independently committed public readers is accepted.
- Reuse V3-04V1 occurrence/checkpoint decoders and chain validation,
  V3-04V3c1 manifest row decoder and binding validation, and existing SPAWN
  checkpoint/manifest linkage validators. Extract only private no-transaction
  helpers where necessary; retain public APIs and their behavior.
- Checkpoint and related-row reads are finite and fetch at most one row beyond
  each documented bound. Any overflow is no-proof corruption/unsupported
  history, never truncation. Keep manifest/task/payload sizes bounded before
  materializing nested data.
- Distinguish genuine row absence from present malformed or cross-wired rows.
  A valid occurrence with no manifest is `MISSING_PLAN` even before PREPARE
  INTENT exists; expected work remains unknown. A manifest absent after the
  sequence-2 boundary, an absent required parent projection, an invalid
  checkpoint prefix, or SQL uncertainty are separate fail-visible outcomes.
- Normalize all external exceptions and malformed port values to fixed
  value-free errors with no secret-bearing message, repr, cause, or context.
  Rollback uncertainty remains read-unavailable. Never echo ids, handles,
  refs, tokens, digests, SQL, payloads, or hostile exception text.
- Pure/read-only only: no schema or store writes, timer, cron, alert,
  notification, delivery, repair, retry, dispatch, Agent/Gateway/provider,
  Prefect, CLI, API, UI, production callsite, V2/master, trading, strategy,
  risk, research, or approval changes.
- Tests use `tmp_path` and isolated V3 stores only. Never open production
  `data/` or `data/trader.db`.

## Acceptance matrix

1. Valid occurrence with an empty checkpoint prefix + absent manifest, and
   valid occurrence + PREPARE INTENT + absent manifest, both yield
   `MISSING_PLAN` with no expected count; a present corrupt manifest row or a
   manifest missing after the sequence-2 boundary is corruption.
2. Valid manifest deriving N tasks, with no SPAWN INTENT/COMPLETED evidence
   (including zero observed SPAWN units) => `EXPECTED_SPAWN_MISSING`; no
   caller-supplied count is accepted or consulted.
3. Valid partial SPAWN prefix, valid SPAWN INTENT without SPAWN COMPLETED, and
   a completed checkpoint bound to another manifest/occurrence are handled
   distinctly as missing evidence or corruption per the chain contract.
4. Exact valid SPAWN COMPLETED evidence =>
   `SPAWN_EVIDENCE_PRESENT_BUT_DOWNSTREAM_UNPROVEN`; it never returns GREEN or
   complete and never infers child success from empty/absent child rows.
5. Exercise supported zero-task semantics; missing, partial, extra, duplicate,
   reordered, wrong-chain, stale/terminal-parent, and unknown-version cases.
   Invalid present structure is corruption, not absence.
6. A competing writer around the first scoped read proves every returned field
   came from one coherent SQLite snapshot. Lock, BEGIN, SQL, COMMIT, and
   rollback failures remain read-unavailable, never missing or proof.
7. Hostile identifiers, rows, cursors, exception text and nested values cannot
   escape into errors or repr; resource caps reject oversized manifests and
   histories before unbounded materialization.
8. Surface guards prove there is no production caller, mutation, timer,
   notification, delivery, Agent/provider/runtime, CLI/API/UI, or V2 access.

Run focused affected tests, V3 regression, Ruff and diff/scope checks. Because
this adds only a read-only sidecar auditor and no Agent orchestration, the
fixture smoke is conditional on the implementation touching Agent orchestration
or behavior. The exact PR head must pass Linux `focused-tests`,
`v3-characterization`, and `full-suite` within the existing 35-minute full-suite
budget; do not extend the budget or weaken tests. Codex independently reviews
the exact head and alone records review PASS. Merge only that PR to `v3`, then
update #143/#181 with consumed and unconsumed semantics and fast-forward the
clean primary `v3`.

## Explicitly unconsumed

Full #260 expected-versus-actual reconciliation across occurrences, judge
transcripts, artifacts, final delivery manifests/digests, alert/notification
routing, and any repair/retry/dispatch response remain separate slices.
Child registration or binding is included only if the exact manifest-to-child
link can be re-proven safely inside the same read view; otherwise downstream
remains unproven. This audit is not a completion gate and does not authorize
work or delivery.

## Revision 2026-10-23 (Codex exact-diff review — pending re-review)

The exact-diff review of the first implementation required three
corrections; the frozen text above is left untouched and this section
records the implemented revision for Codex re-review:

1. **Bounded cursor iteration.** The seam's multi-row read iterates
   the cursor itself — never `fetchall()` — so at most the documented
   row budget plus its overflow probe rows are ever pulled from the
   iterator, hostile cursors included, and a hostile-cursor test pins
   both the exact pull count and the absence of any `fetchall` call.
2. **Typed request rejection.** A port without the one read method is
   the typed fixed-text `SidecarPrepareSpawnAuditReadRejection` —
   never a raw `TypeError` — raised before any port I/O.
3. **Exact phase evidence and the revised SPAWN-positive vocabulary.**
   Generic checkpoint-chain validity no longer suffices for the
   SPAWN-positive classification. The audit now proves, from the same
   read view and through the existing pure contracts (the c4a
   module-private single-sourced derivation builders imported under
   the established d3-family handoff, never a weaker duplicate): the
   sequence-2 row carries exactly the frozen c3c three-entry mint
   tuple with its manifest and work-plan pairs resolving the validated
   manifest; the sequence-3 row carries exactly the frozen c4a
   five-entry mint tuple whose descriptor pair equals the descriptor
   independently re-derived over the read view's own manifest, parent,
   sequence-2 record, and carried proof pair — the content-addressed
   comparison of SPAWN INTENT evidence against the manifest-derived
   expected task inventory; and the sequence-4 row carries exactly the
   frozen c4c2 three-entry mint tuple binding that same re-derived
   descriptor and the read view's own sequence-3 record.
   Re-fingerprinted forged sequence-3/sequence-4 evidence and a
   consistent sub-manifest (missing-task) descriptor are typed
   corruption regressions.

   **Bounded gap and the revised member.** The exact c4c2 completion
   semantics cannot be fully independently validated from this read
   view: the sequence-4 evidence's c4c1 terminal-inventory pair is
   content-derived from the c4b2/c4b3a provider-outcome tables, which
   are outside this slice's frozen read view, and re-proving them
   would be an unapproved broader dependency. Per the review
   directive, the SPAWN-positive member therefore no longer claims
   presence: `SPAWN_EVIDENCE_PRESENT_BUT_DOWNSTREAM_UNPROVEN` is
   replaced by the explicitly weaker
   `SPAWN_COMPLETION_BOUND_TO_MANIFEST_BUT_INVENTORY_AND_DOWNSTREAM_UNPROVEN`,
   stating exactly that the persisted completion record is provably
   bound to the validated manifest through the re-derived descriptor,
   while the terminal-inventory binding stays carried-opaque and
   downstream stays unproven. A pinned regression documents honestly
   that a re-fingerprinted forged inventory pair is indistinguishable
   within this gap. Reading the provider-outcome tables and re-proving
   the c4c1 inventory would close the gap and is left for Codex to
   approve as a separate extension of the frozen read view.

## Revision 2026-10-23 (Codex scope correction — implemented, pending re-review)

The valid V3-04V1 occurrence value permits an empty checkpoint tuple. The
requested `MISSING_PLAN` observation therefore also covers a strictly valid
registered occurrence whose PREPARE has not yet emitted sequence-1 INTENT and
whose manifest row is absent. This reports only that no plan was found for the
scoped occurrence; expected tasks remain unknown. Empty checkpoint history is
not corruption by itself. A non-empty chain still must be a strict prefix of
the fixed chain, and a chain at or past sequence 2 without its required plan
remains corruption. Extend the scene contract and acceptance tests to cover
this empty-prefix case.

The scope correction is implemented as specified: the persistence scene
contract permits exactly the one empty-prefix shape (empty checkpoint
tuple, absent manifest, empty spawn-attempt batch) and couples it
fail-closed — a manifest row requires its sequence-1 intent, a
spawn-attempt batch requires its sequence-3 chain, and a manifest
absent at or past sequence 2 remains corruption; the observation
permits checkpoint head 0 only for `MISSING_PLAN`; and isolated tests
cover the empty-prefix `MISSING_PLAN` result plus the adversarial
empty-prefix-with-present-manifest and
spawn-rows-without-sequence-3 shapes.
