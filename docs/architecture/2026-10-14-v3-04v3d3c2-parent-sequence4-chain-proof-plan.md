# V3-04V3d3c2 durable parent and sequence-4 read-only chain proof

Status: **FROZEN CODEX PLAN — implementation pending**
Date: 2026-10-14
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `9454c192e75368f4d67efe271a89d26d167d98b5` (PR #399)
Plan, acceptance, independent review: Codex
Concrete code and tests: local Claude Code, operator-configured model

## Decision and trust boundary

Add one narrow read-only proof of the persisted parent occurrence and its
sequence-4 SPAWN COMPLETED source. The request must carry the **genuine** c4c2
COMMITTED result, validated through the existing c4d1/c4c2 handoff before
store access. From that result alone derive the occurrence, immutable parent
identity, and exact c4c2 checkpoint. No caller-supplied occurrence, checkpoint,
parent, sequence, source bytes, count, or copied spec may replace it.

The proof reads only the isolated, validated V3 store. One SQLite `BEGIN` read
transaction covers the registered occurrence, current parent `jobs` projection,
complete parent `job_transition_events` ledger, and complete sidecar checkpoint
ledger. Strictly decode and validate the parent job snapshot, its full anchored
transition chain and head, the occurrence registration and immutable parent
fingerprint, and the full fixed-order checkpoint prefix and head. Independently
compare the persisted sequence-4 row, including recorded metadata, to the
genuine c4c2 checkpoint and its carried predecessor/parent lineage. A
checkpoint digest or row-shape match alone does not prove the source. Do not
load or validate any child job lifecycle or child binding row in this slice.

Use bounded queries in that read view: at most nine checkpoint rows for the
fixed eight-cell chain and a documented finite parent-event proof budget with
one extra row to detect overflow. The bound is a read resource ceiling, not a
job retry, admission, or scheduling rule. An oversized history is a typed
no-proof corruption/unsupported-history outcome, never a truncated proof.
Start the SQLite snapshot with the first scoped read; a concurrent writer may
advance before or after it. The result describes exactly that completed read
view and carries no continuing fence. No second independent repository read
may be composed into an alleged single snapshot; no read after commit may
repair or silently refresh it.

The returned plain immutable proof distinguishes **head exactly sequence 4**
from **historical sequence 4 under a complete valid head 5–8**. It may expose
the strictly decoded current parent status/attempt/lease as observations, but
must never label either mode as new-write permission, exact replay, registered
children, schedulable, child success, parent finish, or GREEN. A historical
sequence-4 slot cannot be fed back to mint a fresh c4c2 result or new-write
authority. A terminal/reclaimed/renewed parent or drifted lease does not
retroactively erase a genuine immutable source; it must be represented as the
proven current parent state, not misclassified as current ownership. No policy
decision or parent transition is made here. Existing c4c2 head-4 completion
rules remain unchanged.

## Module and failure boundary

Prefer one new private read-only repository seam constructed through
`CandidateStore` and one small application composition. Reuse the existing
V3-02 job/event and sidecar checkpoint decoders and pure chain validators;
do not duplicate a weaker decoder or invoke existing public read methods
whose separate transactions would split the view. The repository may consume
only a derived occurrence id and return plain typed proof data. The application
validates the genuine source first, performs one repository read, and compares
the exact durable source. The result carries no capability or writer method.
Any necessary package exports and scope-guard registrations are additive.
Do not change predecessor persistence or c4c2 semantics.

Separate fixed value-free typed errors for malformed/non-genuine request,
absent registered occurrence, present parent/job-event/checkpoint/source
corruption or mismatch, and unavailable/uncertain read or commit. Missing,
duplicate, skipped, reordered, foreign or forged events/checkpoints; a
registration/immutable-parent mismatch; a changed current projection; or
an otherwise valid but different sequence-4 source must fail closed. A valid
prefix shorter than four is no proof. A read `BEGIN`, SQL, `COMMIT`, or rollback
failure never becomes absence or a successful proof. Suppress value-bearing
exception cause and context: no job id, handle, token, path, payload, hash,
SQL text, or hostile exception text in error or repr. No retry, repair, write,
provider call, clock, network, or file access follows a failure.

No schema migration, binding/job writer, batch transaction, replay resolver,
child DomainJob lifecycle, policy selection, production caller, V2/`data/`,
Agent/Prefect/scheduler/Product Control/CLI/UI, or trading/research/risk/
approval/execution behavior is in scope. The actual #229 is dual-judge
`--max-batch` retryable-head starvation. The actual #260 is a dual-judge
expected-versus-actual transcript audit. Neither is V3 scheduler or GREEN
authorization.

## Acceptance and rollback

Hermetic `tmp_path` V3-store tests with fake genuine c4c2 sources must prove:
head exactly four and valid historical five-plus; source equality down to
recorded metadata; short, missing, duplicate, skipped, reordered, cross-
occurrence and forged checkpoint rows; missing/duplicate/gapped/conflicting
parent events and projection drift; reclaim, terminal and lease-only changes
represented without write authority; foreign parent or immutable-registration
drift; read/commit/rollback uncertainty; fixed secret-safe errors; and one
consistent bounded read view with competing connections. The tests must not
touch child job lifecycle or real `data/`. Existing c4c2, d2, d3a/b/c1 and
V3-02 tests and guards remain green.

Run focused, all V3, Windows-compatible characterization, changed-file Ruff,
compile, diff and scope checks. Codex reviews the exact Claude implementation
diff independently, returns concrete findings to the **same Claude Code
session** until PASS, and alone records PASS. Final PR head must pass Linux
`focused-tests`, `v3-characterization`, and `full-suite` before merging only to
`v3`. If a safe bounded single-view historical proof cannot be delivered in
this slice, stop at this ADR plus hermetic characterization; do not broaden the
PR into a registration or replay writer.

Rollback removes only the new read seam, composition, tests, exports and ADR;
there is no migration or runtime dependency. After merge, update #143/#181
with narrowly consumed and unconsumed semantics, fast-forward the clean
primary `v3`, delete the merged local/remote feature branch, and remove only
this task's worktree if no `data/` or protected content would be touched.

Still unconsumed: atomic all-unit registration writer; strict binding/child
job persisted resolver and exact replay; authorized input/envelope policy;
child lifecycle and sequence 5+ execution meaning; AgentResult/output,
COLLECT/FINALIZE, parent finish, #260 global audit/GREEN, adapters and runtime,
V2/production/cutover, and every strategy/research/risk/approval/trading
semantic. Neither parent issue closes here.

## Codex independent implementation review R1 — CHANGES REQUIRED

Reviewed exact Claude implementation `269450589b11ed068d028eb165432cf76b171f85`.
The implementer did not self-approve. Three independent hermetic probes over
the new public seams reproduced failures inside this frozen read-only scope:

1. After a genuine c4c2 completion, changing only the persisted sequence-3
   SPAWN INTENT `recorded_at` to another canonical UTC value leaves the
   checkpoint chain internally valid and the sequence-4 row byte-identical.
   The application still returns `CURRENT_HEAD_SEQUENCE_4`. The genuine c4c2
   inventory carries the **complete sequence-2 and sequence-3 records**, with
   their recorded metadata, and c4c2 itself requires those exact predecessor
   records. Compare the durable prefix to the genuine completion's carried
   lineage: sequence 1 by its anchored proof fields (its recorded time is not
   carried), sequences 2 and 3 in full record equality, and sequence 4 in full
   equality. A changed predecessor recorded time is source mismatch, never a
   proof. Cover both head-4 and historical-head scenes.
2. A duck port returning a `SidecarParentSequence4DurableScene` copied from a
   valid scene but with `transition_events=()` passes the scene's shape fence
   and the application returns a proof for a RUNNING parent. The read
   repository is strict, but the application advertises a proof while accepting
   structurally valid, semantically false port data. Rerun the pure parent
   transition and checkpoint chain validators over returned scene values (and
   relevant parent fingerprint/contract checks) before a proof leaves the
   application. A fake port remains test-only input, not an authority source;
   internally inconsistent returned scenes must be typed fixed-text rejection
   or corruption with no hostile exception leakage. Keep the one repository
   read and no writer/authority boundary.
3. A shape-valid registered occurrence whose parent is an initially scheduled
   non-sidecar `DomainJob`, with a matching immutable fingerprint and empty
   valid event/checkpoint ledgers, reaches the scene constructor's parent
   contract failure. The outer generic handler maps that **present corruption**
   to `SidecarParentSequence4ReadUnavailable`. Normalize the final scene
   construction/parent-contract check as typed fixed-text corruption, while
   preserving genuinely unavailable SQL/BEGIN/COMMIT/rollback failures.

Claude Code must fix these inside the frozen module/test boundary in the
**same session**, commit, and report only summary/evidence. Codex will review
the new exact head; no PASS is recorded.

## Codex R1 residual probes — CHANGES REQUIRED

Claude's uncommitted R1 edits close the three original probes: exact carried
prefix drift, an empty event ledger under a RUNNING parent, and a non-sidecar
parent's present-corruption classification. Independent focused suite: 81
passed. Three further hermetic probes against that edited tree reveal gaps in
the **same returned-scene integrity and fixed-error boundary**:

1. A duck port returns a copied valid scene with only the first
   `JobTransitionEventRecord.fingerprint` replaced by another lowercase
   64-hex value. `validate_transition_chain` checks anchor/continuity/head but
   not each record's canonical fingerprint and kernel-accepted semantics. The
   composition returns `CURRENT_HEAD_SEQUENCE_4`. Strictly validate every
   returned event record's own complete pure semantics before returning a
   proof, reusing the existing codec or an equivalent bounded pure check; a
   mere head/adjacency pass is insufficient.
2. A duck port returns a copied valid scene whose parent `JobIdentity.subject_id`
   is an equal-content `str` subclass. `DomainJob.__post_init__`, equality,
   fingerprint serialization and the current application checks accept it.
   Require the exact nested parent identity/scalar contract, as the c4c2
   durable-scene validator already does; reject reflectively altered nested
   values with fixed text. The SQLite repository itself produces exact scalars,
   but the application explicitly accepts injected port values.
3. A duck port's callable read method raises
   `RuntimeError("HOSTILE-PORT-SECRET")`. The raw exception and value escape
   from `prove_sidecar_parent_sequence4_source`, contrary to the fixed
   value-free port boundary. Preserve the repository's exact typed rejection,
   corruption and unavailable errors, but normalize unexpected port failures
   to a fixed typed unavailable/read failure with cause and context suppressed.

These are corrections to the already frozen read-only proof and its hostile
port tests. No child lifecycle, writer, policy, schema or runtime expansion is
authorized. The operator-configured Claude Code session hit its five-hour
service limit before committing the R1 edits; resume **that same session**
after the reported reset, address these residuals, and leave the review
decision to Codex. No PASS is recorded.

## Codex independent re-review R3 — one remaining secret-safe port failure

Reviewed exact Claude revision `70d14c5f5d60b689df12f50d19bd0087e48e1581`.
All six prior external probes now reject as intended; the revised focused
suite reports 87 passed. One independent injected-port probe still violates
the frozen fixed value-free error contract. The application wraps ordinary
`RuntimeError` from `reader(...)`, but its `except PersistenceError: raise`
branch propagates any caller-supplied persistence exception object and text.
A duck port raising `PersistenceError("HOSTILE-PERSISTENCE-SECRET")` leaks the
sentinel as a raw generic error; a duck port raising
`SidecarParentSequence4ReadCorruption("HOSTILE-TYPED-SECRET")` leaks that text
too. The repository's own errors use fixed text, but an arbitrary injected
port can construct these classes. Preserve the exact three error **categories**
for repository reads, yet normalize their returned objects to fresh fixed
value-free errors outside the handler; unexpected persistence subclasses are
typed unavailable. Suppress both cause and context, and add hostile generic
and typed persistence error tests. No additional read, retry, or write.

Claude Code must correct this in the same session and commit code/tests;
Codex alone will re-review the next exact head. No PASS is recorded.

## Codex independent re-review R4 — comparison-side hostile exception text

Reviewed exact Claude revision `367a6e331d157835a3276f9125a1f0be80c9ee39`.
The R3 injected *read-method* errors are fixed by fresh fixed-text category
errors. One analogous comparison-side gap remains: a duck port returns a
hostile scene whose `__getattribute__` raises
`SidecarParentSequence4ReadCorruption("HOSTILE-SCENE-SECRET")`. The scene
constructor touches an attribute inside `_fenced`, whose
`except SidecarParentSequence4ReadCorruption: raise` branch propagates the
port-supplied exception object and text. This violates the same frozen
value-free error rule for malformed present port data. Normalize **every**
corruption emerging from comparison of injected scene values to a fresh
fixed-text corruption raised outside the handler, preserving the category and
suppressed cause/context; if retaining distinct known fixed messages, accept
only an exact closed fixed-text whitelist, never arbitrary exception text.
Add the hostile scene regression. Do not add reads, writes, policy, child
lifecycle, or wider exception machinery. Claude Code must correct and commit
in the same session; Codex alone will review the next exact head. No PASS is
recorded.

## Codex independent re-review R5 — PASS

Reviewed exact Claude implementation `704bf2e98e70b1d1b437f158308d760274057f02`
against this frozen boundary and the R1 through R4 findings. The R4 hostile
scene now yields a fresh fixed-text corruption with no hostile cause/context;
all earlier independent hermetic probes also reject as specified. The read
remains a single bounded transaction over one V3 occurrence and parent scene,
with no child lifecycle, writer, policy, production caller, V2, or `data/` edge.
The implementer did not approve its own revision. **Codex review PASS** applies
to this exact code implementation and the review-only ADR addition below.

Independent Windows validation on this revision: 94 focused tests passed;
5,310 `test_v3_*.py` tests passed with 10 skipped; all 20 Windows-compatible
`v3_characterization` tests passed; changed-file Ruff check and format,
`py_compile`, `git diff --check`, and worktree/scope inspection passed. A full
Windows collection includes four pre-existing POSIX `fcntl` import failures,
so the final Linux PR head must still pass `focused-tests`,
`v3-characterization`, and `full-suite` before merge. This PASS confers no
runtime authority and does not consume any of the remaining #143/#181 work.
