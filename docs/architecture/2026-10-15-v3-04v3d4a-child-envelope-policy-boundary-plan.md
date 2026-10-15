# V3-04V3d4a child envelope and immutable-input policy boundary

- Status: **FROZEN CODEX ADR — characterization only; policy decision pending**
- Date: 2026-10-15
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `1af5c955dd427d8506a653cb31733564d78a3a59` (PR #413)
- Plan, acceptance, and independent review: Codex
- Concrete test implementation: local Claude Code, operator-configured model

## Decision

V3-04V3d4a stops at a strict ADR and hermetic characterization. No authorized
child-envelope policy can be implemented from the presently audited project
constraints without choosing behavior that changes future execution or repeat
effects. In particular, no source fixes a child deadline or positive attempt
limit, and no source defines a resolvable immutable namespace for a child input
reference. Inventing `max_attempts = 1`, borrowing the parent deadline, using
an arbitrary offset, or turning a digest into a path would silently set policy.
Those choices are **not** made by this PR. A later Codex-owned ADR must freeze
them before a pure policy implementation is handed to Claude Code.

The currently available c4c2 genuine `COMMITTED` result proves an accepted
SPAWN checkpoint for the complete c4c1 descriptor inventory. c4d1 projects a
prospective child `JobIdentity` and one exact unit/proof/opaque accepted handle
per descriptor unit. d3b can encode immutable per-unit input bytes embedding
that handle and calculate their SHA-256, then encode arbitrary structurally
valid initial `DomainJob` and envelope values. d3a, d3c1–d3c4a can store or
read *structural* evidence, but none authorizes the schedule, attempt count,
reference namespace, materialization, or claim. C2b's immutable publication
protocol proves one selected output against a committed Agent receipt; it
neither applies to these not-yet-materialized child inputs nor supplies a
child input `input_ref`. AgentTask `ArtifactRef` similarly declares an opaque
ref/digest and does not resolve bytes or grant IO.

The d2 contract requires separately authorized envelope policy. V3-02
`DomainJob` requires UTC `created_at <= scheduled_at <= deadline_at`, exact
positive `max_attempts`, and an input ref/hash, but those are validity
constraints, not a choice among valid values. For one genuine source, multiple
such valid envelopes can be constructed; structural validation must not be
mistaken for policy authorization. A copied spec, caller route/profile,
backend/provider result, or caller timestamp cannot choose the missing rules.
The pure value/codec gates even admit `max_attempts = 2**63`, one beyond a
signed SQLite 64-bit integer; this is structurally valid detached data, not
evidence that a future writer can persist it or that a retry policy permits it.

The actual #229 addresses retryable-head starvation in dual-judge
`--max-batch`; it does not decide child admission, retries, capacity, or
fairness. #260 proposes an out-of-band expected-versus-actual judge transcript
audit and does not grant child success, parent finish, or run GREEN. The prior
d2/d3a shorthand that referred to #229 as child scheduler policy remains
historical text; this ADR records the corrected scope prospectively.

## This PR's bounded deliverable

Claude Code may add one narrow, hermetic characterization test module and
indispensable test-local helpers. It must use genuine c4c2 original and
reconciled sources through c4d1, d3b canonical input bytes, and valid V3-02
initial snapshots to demonstrate the underdetermination without producing an
authorized policy result. There is no new policy module, public policy
function, recognized marker, `DomainJob` registration, binding writer,
repository method, schema/migration, file publication, input resolver,
clock/OS/network/provider/Agent/Prefect/runtime call, or production caller.
Existing source, codec, read and job semantics remain unchanged. An already
present d3b structural encoder may still encode arbitrary caller-supplied
`policy_contract` text as untrusted data; the test must not present it as
authorized.

The characterization should establish, with one exact genuine source, that
two different valid positive attempt counts and UTC deadline choices produce
different canonical envelope bytes/fingerprints while remaining structurally
admissible detached evidence. The accepted handle must be embedded in input
bytes; modifying it, the source, unit, or input bytes must change the digest
or fail source relation, never alias the original proof. A syntactically
content-addressed reference with a matching digest is still only a candidate
unless a separately specified immutable resolver and namespace prove the
bytes. Demonstrate that zero, negative and bool attempts, malformed UTC
datetimes and boundary order, empty refs, and hash drift fail the relevant
structural value/codec gates with fixed value-free errors where those gates
already exist. Oversized positive attempts and altered refs that remain
structurally valid must be recorded as *undecided*, not called approved.
Prove stable replay of the same exact bytes and source, and never infer that
changing a free-text policy version or rehashing a coherent envelope is an
upgrade or invalidation decision. Keep d3b/c4a structural evidence distinct
from future policy proof. Tests may construct detached `DomainJob` values but
must never insert children or bindings. Never access `data/` or V2/live DB.

## Required decision for the next policy PR

Before implementing an authorized pure application policy, Codex must freeze
one auditable, versioned choice for each item below, including exact canonical
byte format, domain separation, policy version/fingerprint, replay and
invalidation behavior. This is a decision list, not a set of defaults:

1. **Creation and schedule clock:** which genuine c4c2/checkpoint instant is
   the immutable `created_at` source, whether `scheduled_at` is that instant
   or a documented derivation, and what happens at UTC boundaries or after a
   late completion. No ambient clock or caller time may supply either.
2. **Deadline:** an auditable child-specific cutoff source/rule, its strict
   inclusive/exclusive boundary and overflow handling, and why it is
   appropriate for this sidecar work. The parent's deadline is not inherited.
3. **Attempts:** one justified, bounded positive limit and retry meaning,
   including whether an accepted provider spawn is already an attempt and
   what a repeat could actually do. Generic V3-02 validity does not choose it.
4. **Immutable input:** exact d3b input bytes, content digest, isolated V3
   content-addressed namespace and resolver contract, collision/no-replace
   semantics, byte verification, ownership, durability and recovery. A ref
   must be dereferenceable to exactly the committed bytes before any future
   registration may claim immutable input; a digest alone is insufficient.
5. **Policy proof:** a versioned domain-separated canonical payload binding
   genuine c4c2/c4d1 source, every unit/proof/handle, exact input bytes/hash,
   all chosen envelope fields, and policy version/fingerprint. No caller may
   override route/profile, source membership, times, attempts or ref. Define
   exact replay on the same policy version and how a version upgrade affects
   unregistered candidates versus already persisted snapshots; a promotion
   may not retroactively authorize an old candidate.

Any future implementation returns only pure data/candidate evidence. A
separate reviewed transaction owns atomic registration and exact durable
replay. A later claim/lease fence and lifecycle are separate again. The
policy proof never grants scheduling, child success, parent completion, run
GREEN, trade approval, or execution authority by itself.

## Review, validation and rollback

Focused characterization and affected d3b/c4d1/c4c2/V3-02 suites must pass,
then all V3 tests, Windows-compatible characterization, Ruff/compile/diff and
scope checks. Run the local full suite where supported. Codex reviews the
exact Claude diff independently, sends concrete findings to the same Claude
Code session, and alone records review PASS. The exact final PR head must pass
Linux `focused-tests`, `v3-characterization`, and `full-suite` before merge
only to `v3`. The implementer does not self-approve.

Rollback reverts this ADR and its characterization tests only. It needs no
schema or data change. After merge, update #143/#181 with the bounded finding
and remaining policy decisions, fast-forward the clean primary `v3`, delete
the merged local and remote feature branch, and remove only this worktree if
it has no `data/` or protected contents. Never force-delete protected work.

Still unconsumed: authorized child-envelope/input policy, durable exact replay
resolver, atomic all-unit registration writer, claim/lease fence, child
lifecycle, sequence 5+, AgentResult/output, COLLECT/FINALIZE, parent finish,
#260 audit/GREEN, adapters, Product Control/Prefect/scheduler/UI/runtime,
V2/live data/production and strategy/research/risk/approval/trading semantics.

## Codex independent implementation review — PASS

Codex reviewed Claude Code's initial test commit `65b618f` and returned R1
findings for missing negative/overflow attempt, malformed reference/hash,
source-drift ownership, and content-addressed-reference evidence. Claude Code
corrected the **same implementation session** in test-only commit `2ca8e22`;
the implementer did not self-approve. Codex independently reviewed the exact
revised test diff and original file. It proves two different complete detached
envelopes over one genuine original or reconciled c4c2 source, byte-stable
replay, fixed invalid-value rejection, altered-input/source relation failure,
and the distinction between a syntactically content-addressed candidate ref
and an immutable resolved input. The current structural acceptance of
`max_attempts = 2**63` is recorded as undecided, not authorized. The
characterization produces no policy, job, binding, writer or authority.

Independent local Windows evidence: new d4a plus d3b predecessor tests **145
passed**; all V3 files **5,522 passed / 10 skipped**; V3-file
`v3_characterization` selection **11 passed**; changed-file Ruff check/format,
Python compilation and diff scope/whitespace checks passed after removing
Markdown hard-break whitespace. This is not a Windows full-suite claim. Codex
records **review PASS** for the exact Claude test implementation `2ca8e22`
and this factual ADR. The final PR head still requires Linux
`focused-tests`, `v3-characterization`, and `full-suite` green before merge.
