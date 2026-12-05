# V3-07M scheduled readback of recovery eligibility

**Disposition:** `FIXTURE` under the V3-07 sequence in the
[implementation plan](2026-09-02-v3-implementation-plan.md).

This fixture carries the existing `due_network_retries` selector into one
real scheduled Prefect occurrence, using the bounded runner and fresh
read-only store inspection established by
[V3-07L](2026-12-05-v3-07l-prefect-settlement-evidence-fixture-adr.md) and
[V3-07I](2026-12-05-v3-07i-prefect-validation-runtime.md). It adds one
test-only `recovery-read` route to the frozen 05F harness. The new flow reads
a closed synthetic SQLite fixture through a `mode=ro` URI and writes only a
fixed status plus synthetic retry identifiers to a separate file beneath the
isolated Prefect test root.

The fixture has five rows at a fixed UTC instant: two due, unleased
`base_scan` rows; one future `base_scan` row; one due `base_scan` row with an
unexpired lease; and one due `t2_candidate` passive row. Both direct and
scheduled reads call `due_network_retries` with the same fixed time and the
explicit `base_scan` kind restriction. The tests assert the two eligible IDs
individually, each excluded ID individually, equality of the direct and
scheduled observations, the real scheduled flow/task terminal states, and
byte-identical fixture inventory before/after execution and after fresh
readback.

The entrypoint resolves its checkout root strictly and refuses any
`.env.local` node by `lstat` before importing `trader`; the node is never
opened. The fixture has a scratch canary test for the fixed refusal token and
the absence of a credential-file read or trader import.

This is evidence only that the existing read-only selector can be observed
inside one isolated scheduled Prefect run. It does not call the recovery
dispatcher or any claim/lease/retry/dispatch path, and it does not establish
production recovery behavior, restart/failover safety, claimed/RUNNING
recovery, cross-replica behavior, or authority to mutate durable work. Those
actions remain outside this fixture's authorization boundary.
