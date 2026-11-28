# V3-06J: Prefect SPAWN terminal inventory characterization

Date: 2026-11-28
Parent: V3-06I / issue #143, following the #181 handoff.
Base: `659652a2ea06e30696e6aec7320696eb6878d092`.

## Decision

Extend only the isolated V3 Prefect characterization fixture and its independent-reader regression. Drive the existing C4A two-unit descriptor through two genuine C4B1 requests, two real C4B2 executor calls backed by fixed in-memory providers, and two genuine C4B3B terminal proofs. One unit has the fixed accepted response and synthetic handle; the other has the fixed rejected response and no handle. Verify the full inventory with the existing read-only C4C1 verifier.

The characterization first submits an incomplete one-proof C4C1 request and requires its typed rejection before any source read. The complete request must then produce `rejected_units`, preserve the original C4A result and canonical unit-to-proof order, and perform exactly one occurrence read followed by one attempt, outcome, and reconciliation-history read per unit. Before/after durable snapshots must match, and each provider stub must have exactly one invocation.

## Process and persistence boundary

All typed values, provider evidence, capabilities, complete proofs, and the C4C1 result remain in the fixture task process. The Prefect result is only a fixed six-string summary: classification, inventory ID, and the two unit/authorization ID pairs. The independent child reader reopens the isolated V3 store, strictly checks the two request rows and their exact authorization/outcome bindings, verifies accepted/rejected handle semantics and empty reconciliation histories, then repeats the read to prove stability. Its safe observation is compared against the Prefect summary.

The flow stops at this read-only inventory result. `rejected_units` does not grant SPAWN eligibility or authorize another effect. No production module, live database, runtime configuration, or CI configuration is changed.

## Validation target

Focused V3-06J characterization plus regressions for V3-06A/B/C and V3-06G/H/I; Linux CI characterization and focused tests, followed by the full Linux suite on the reviewed final SHA.
