# V3-06K: Prefect SPAWN completion characterization

Date: 2026-11-29
Parent: V3-06J / issue #143, following the #181 handoff.
Base: `7a5fb4eb8fe80544705249318509c0b25c245a6c`.

## Decision

Extend only the isolated V3 Prefect characterization fixture and its
independent-reader regression — no production module, C4C2 contract, V2
surface, or CI/runner setting changes. Two new port modes reuse the real
C4A/C4B1/C4B2/C4B3B/C4C1 chain inside the existing dedicated 06G flow and
its sole task, then invoke the real C4C2 `complete_spawn` once through one
narrow counting port whose eight successful-path reads (two occurrence
reads plus attempt/outcome/history reads for each of two units) and one
append all delegate to the existing repository writer:

- `spawn_completion` derives the second legal C4B1 request from the same
  in-memory committed C4A result, executes exactly one further bounded C4B2
  authorization over one hermetic fixed-response stub carrying a second
  distinct fixed synthetic accepted handle, mints the second genuine V3-06I
  terminal proof, and verifies the complete two-unit all-accepted C4C1
  inventory. The one genuine C4C2 invocation appends exactly one sequence-4
  SPAWN COMPLETED record (counting port proves two occurrence reads, the
  per-unit attempt/outcome/history triples, and one append); a fresh strict
  readback observes the four-row prefix whose complete record equals the
  committed result's record under the deterministic prefix-4 projection; the
  exact same-request prefix-4 replay the frozen contract specifies returns
  the same committed record with zero appends and zero provider calls.
- `spawn_completion_rejected` reuses the exact V3-06J mixed accepted/rejected
  inventory. The unchanged closed policy alone returns
  `rejected_units_blocked` with zero port IO: no completion record is read or
  written, the durable prefix stays exactly three rows, and the parent
  job/attempt/lease facts and the accepted unit's durable outcome and handle
  stay exactly as committed. The rejected path is never portrayed as
  successful or as making the whole descriptor effect-free; Prefect
  COMPLETED is operational evidence only.

## Process and persistence boundary

All typed values, proofs, capabilities, the inventory, the completion
request, and the full C4C2 result stay in the fixture task process. The
Prefect result is only a fixed four-string summary: the C4C2 disposition
value, the committed sequence-4 checkpoint id and semantic fingerprint (the
two fixed absent literals on the rejected row), and the gated inventory id.
The executor observes that tuple through one bounded client read plus one
bounded read-only unit/authorization discovery join (the 06H discipline).
The independent child reader reopens the isolated V3 store, strictly
verifies the sequence-4 record (predecessor, keys, evidence triple, attempt,
time), both unit/outcome bindings with the two distinct fixed handles, or —
on the rejected row — the complete mixed inventory and the strict absence of
any sequence-4 row, then repeats the read to prove stability.

The flow stops at the committed sequence-4 boundary: no child `DomainJob`,
no collect/finalize phase, no external provider IO, and no semantic outcome
is created, validated, or inferred.

## Validation target

Focused V3-06K characterization plus regressions for V3-06A/B/C and
V3-06G/H/I/J; Linux CI characterization and focused tests, followed by the
full Linux suite on the reviewed final SHA.

## Harness transport note

The shared test-owned child-spawn helper now passes each embedded child
program on stdin (``python -``) instead of one ``-c`` argv element: Linux
caps a single execve argument at MAX_ARG_STRLEN (131072 bytes), and the
V3-06A executor program outgrew that ceiling with this slice, so ``-c``
made the exec itself fail with E2BIG before any child code ran. The stdin
transport keeps every child-visible semantic identical and a targeted guard
test pins it. No production surface is involved.
