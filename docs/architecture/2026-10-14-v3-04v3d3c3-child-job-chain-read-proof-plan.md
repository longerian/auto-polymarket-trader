# V3-04V3d3c3 persisted child-job chain read-only proof foundation

Status: **FROZEN CODEX PLAN — implementation pending**
Date: 2026-10-14
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `51aac7f2998c478b08fea6de39a41b70aeba6c55` (PR #405)
Plan, acceptance, independent review: Codex
Concrete code and tests: local Claude Code, operator-configured model

## Decision and trust boundary

Add one isolated, strictly bounded, read-only child-chain proof. A caller must
hold the genuine c4c2 COMMITTED completion, which is validated before store
access by the existing c4d1/d3b handoff. Its complete canonical projection
alone selects the occurrence and expected child identities. No copied spec,
caller-selected occurrence, binding subset, job id, initial snapshot, policy,
or checkpoint substitutes for that source.

One new CandidateStore-constructed private repository seam must read, in a
**single SQLite BEGIN/COMMIT read transaction**, the complete occurrence-scoped
child-binding batch, every referenced current child `jobs` projection, and
every referenced child's **complete bounded** `job_transition_events` ledger.
The first scoped read starts the snapshot. A writer may commit before or after
it; the result describes only that completed view and carries no ongoing fence.
Existing d3c1 binding and d3c2 parent seams each own separate transactions:
calling both and joining their outputs must never be represented as one atomic
parent/child snapshot. This slice does not read the parent chain and cannot
prove parent/child all-chain agreement in one transaction.

The application composition must first prove the genuine c4c2 source and the
complete d3b binding bytes, digests, redundant columns, c4d1 identities, and
batch membership. It then proves, per child, that the ledger is anchored at
the **exact initial SCHEDULED DomainJob snapshot encoded in its binding**, that
each event passes the existing strict V3-02 canonical decoder and accepted
transition fingerprint/kernel semantics, that sequences are exactly 1..n and
snapshots continue without a gap, and that the head equals the current strictly
decoded projection. An empty event ledger is valid only when the current
projection equals the bound initial SCHEDULED snapshot. A later valid status is
reported only as an observed state, never interpreted as child success,
schedulability, output validity, or policy authorization. No status is
transformed into a parent finish or run GREEN decision.

The repository must preflight the complete batch cardinality at the existing
64-unit cap and the four binding BLOB lengths before materializing payloads.
Fetch at most 65 binding rows to detect overflow. For each child, fetch at
most a documented finite event budget plus one row to detect overflow; an
oversized ledger is a typed no-proof corruption/unsupported-history outcome,
never a truncated proof. Keep all child reads within the same transaction and
avoid an unbounded cross-product query. The limit is a read-resource ceiling,
not a retry, admission, claim, or deadline policy. Strictly reject missing,
foreign, duplicate, skipped, reordered, cross-wired or malformed rows; never
silently deduplicate or return a partial batch. Reuse V3-02 snapshot/event
decoders and pure chain validators, and d3b evidence validation. Do not add a
weaker duplicate codec.

Return only plain immutable, fixed-repr **UNTRUSTED read-view structural
proof** with bounded per-child observations. It has no writer/capability and
is no durable registration verdict, exact replay resolver, current
parent-chain proof, claim/lease write fence, policy authorization,
schedulability verdict, child success, parent finish, or run GREEN claim.
Present absence of bindings may be distinguished from present corruption only
after a successful read of the registered occurrence; partial/malformed
present batches cannot become absence. No retry, repair, clock, provider, Agent,
network, file, or production access follows a failure.

## Modules and safety boundary

Prefer one new private persistence read module plus one small application
composition, constructed/exported additively through `CandidateStore` and
package exports. A narrow error taxonomy may be added. Keep predecessor
semantics and source files unchanged except indispensable additive factory,
export, and scope-guard registrations. No schema migration, binding/job write
API, batch registration writer, envelope/input/deadline/max-attempts policy,
Agent/Prefect/scheduler/Product Control/CLI/UI/runtime wiring, V2/live data,
production or strategy/research/risk/approval/trading/execution change.

Malformed or non-genuine source is a fixed typed rejection before port IO;
unregistered occurrence is rejection; present binding/job/event mismatch,
missing or oversized ledger is corruption; BEGIN/SQL/COMMIT/rollback failure
is read-unavailable/uncertain, never absence or a proof. Normalize hostile
duck-port and decoded-value failures to fresh fixed value-free typed errors
without cause/context: no id, handle, token, path, input bytes, SQL text, hash,
or hostile exception message in text, repr, or chained traceback. A failed
rollback supersedes a previously classified corruption with unavailable.

The real #229 tracks dual-judge `--max-batch` retryable-head starvation and
grants no V3 child scheduling authority. The real #260 audits global
dual-judge expected-versus-actual transcripts and grants no GREEN authority.

## Acceptance and fallback

Use hermetic `tmp_path` V3 stores and **raw SQL fixtures** for child rows and
events; do not create any child through the production writer. Cover genuine
single/multi-unit source, exact initial SCHEDULED zero-event state, valid later
transition states, a concurrent writer around the read snapshot, source and
initial-snapshot drift, and every missing/duplicate/gapped/out-of-order/foreign
or over-budget event shape. Cover individual event fingerprints, canonical
payload and kernel mismatch, chain continuity/head drift, identity cross-wire,
partial batch, oversized BLOB/event set, BEGIN/SQL/COMMIT/rollback failures,
and hostile port/errors with value-free rendering. A valid later status is
observation only. Verify that two independent d3c1/d3c2 read transactions are
never joined or claimed atomic by this API.

Run focused affected tests, all V3 tests, Windows-compatible characterization,
changed-file Ruff/format, compile, diff and scope checks. Codex independently
reviews the exact Claude implementation head and returns concrete findings to
the **same Claude Code session** until Codex records PASS; the implementer
cannot self-approve. The final PR head must pass Linux `focused-tests`,
`v3-characterization`, and `full-suite` before merge only to `v3`.

If the complete bounded single-transaction batch proof cannot be delivered
safely in this slice, stop at this ADR plus per-child pure proof and hermetic
characterization; do not enlarge into a writer or all-chain resolver. Rollback
removes only this read seam, composition, tests, exports, and ADR. After merge,
update #143/#181 with consumed/unconsumed semantics, fast-forward the clean
primary `v3`, delete the merged local/remote feature branch, and remove only
this task's worktree if no `data/` or protected content would be touched.

Still unconsumed: atomic all-unit writer, one-transaction parent/binding/child
resolver and exact replay, authorized child envelope/input policy, claim/lease
write fence, sequence 5+, AgentResult/output, COLLECT/FINALIZE, parent finish,
#260 global audit/GREEN, concrete adapters, runtime, V2/production/cutover,
and all strategy/research/risk/approval/execution semantics. Neither parent
issue closes here.

## Codex independent implementation review R1 — CHANGES REQUIRED

Reviewed exact Claude implementation `207bb8f70dc64f2c319595acf5068b51864e6a25`.
The implementer did not self-approve. An independent hermetic probe over the
new injected read port reproduced a false proof: after a valid raw-SQL child
claim event, replacing only the first event's `prior_job.identity.subject_id`
with an equal-content `str` subclass leaves content equality, the transition
kernel, and the generic chain check satisfied, so
`prove_sidecar_child_job_chains` returns a proof. The current application
checks exact nested identity/error types only on the current projection;
event `prior_job` and `result.job` snapshots are constructor-rechecked but
their nested scalar contract is not. The returned-scene proof must reject
equal-content scalar impostors in **every event's** prior and result snapshots,
not just the projection. Apply the same exact nested identity/error checks to
both event snapshots, add a hostile-port regression for the reproduced prior
case and its result counterpart, and preserve the one-read, fixed-value-free,
read-only boundary. Codex alone will review the revised exact head; no PASS is
recorded.

## Codex independent re-review R2 — CHANGES REQUIRED

Reviewed exact Claude revision `b4120fc`. The two R1 identity-impostor probes
now reject. Two new independent hostile-port probes still return a proof: (1)
replace only one zero-event current projection's `input_ref` with an
equal-content `str` subclass, leaving it content-equal to the binding's initial
snapshot; (2) after a valid claim event, replace only that event's prior
snapshot `input_ref` with an equal-content `str` subclass. The application
reruns `DomainJob.__post_init__`, which accepts these `str` subclasses, and
content equality hides them. The existing d3b `_snapshot_is_encodable` helper
already checks the complete exact scalar/nested snapshot contract; reuse it on
the current projection and both snapshots of every event before returning a
proof, or use an equivalent bounded pure strict check. Add regressions for
both reproduced cases and for the event result snapshot. Keep errors fixed and
value-free and the transaction/read-only boundary unchanged. Also correct
the new module's repeated `43-column` wording: the v14 binding relation and
the actual `_BINDING_READ_COLUMNS` tuple have **42** columns. Codex alone will
review the revised exact head; no PASS is recorded.

## Codex independent re-review R3 — CHANGES REQUIRED

Reviewed exact Claude revision `f8e40bb`. The R1/R2 snapshot probes now reject.
One remaining independent hostile-port probe still returns a false proof:
after a valid raw-SQL claim event, replace only the event command's
`idempotency_key` with an equal-content `str` subclass. The command's
constructor and the kernel accept it, its semantic fingerprint is unchanged
(that key is deliberately excluded from the semantic digest), and dataclass
equality hides the noncanonical scalar. The composition returns a proof even
though the strict persisted V3-02 decoder would never return that event. Fence
the **complete exact scalar/enum/class shape** of every returned event record,
its command, and its result, including their optional fields and UTC instants,
before canonical fingerprint/kernel/chain comparison; keep using d3b's full
strict snapshot helper for the embedded jobs. Add at least the reproduced
command-key regression and representative record/result scalar-impostor tests.
Do not change the V3-02 writer/decoder or broaden this PR. Preserve fresh fixed
value-free errors and the one read-only transaction. Codex alone reviews the
next exact head; no PASS is recorded.

## Codex independent re-review R4 — PASS

Reviewed exact Claude implementation `a6558bd` after the R1–R3 same-session
revisions. The implementer did not self-approve. The complete binding batch,
every child projection and each bounded full child-event ledger are read under
one isolated V3 SQLite read transaction. The application revalidates the
genuine c4c2 source, complete d3b bytes/digest/identity/batch evidence, bound
initial SCHEDULED snapshot, every event's strict scalar/enum/class and kernel
semantics, chain anchor/continuity, and current projection head. It returns
only untrusted observations of that completed read view. No parent-chain
snapshot is combined with it, and no writer, scheduler, policy, runtime,
V2/live DB, or trading authority is introduced. The R1/R2/R3 independent
hostile-port probes all reject with fresh fixed value-free corruption and no
exception cause/context; a genuine scene still proves. **Codex review PASS**
applies to this implementation plus this factual review record only.

Independent Windows validation on the exact implementation head: 79 focused
tests passed; all V3 `test_v3_*.py` tests passed (5,389 passed, 10 skipped);
changed-file Ruff check and format, compilation, and diff whitespace checks
passed. Claude Code also reported 21 Windows-compatible characterization
tests passed. This is not a Windows full-suite green claim: the known
POSIX-only `fcntl` collection modules remain outside this local selection.
The final PR head still requires Linux `focused-tests`,
`v3-characterization`, and `full-suite` green before merge to `v3`. This PASS
does not consume the deferred registration, replay, scheduling, child-success,
parent-finish, or run-GREEN work.
