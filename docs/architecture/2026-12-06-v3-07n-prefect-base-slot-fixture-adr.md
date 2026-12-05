# V3-07N Prefect Base-slot fixture

**Disposition:** `FIXTURE` under the V3-07 sequence in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md), section 4.6.

This test-only slice carries the existing `base_scheduled_for`,
`next_base_occurrence`, `build_base_directive`, and `automation_run_id` pure
helpers through one actual scheduled flow run in the bounded 05F Prefect
harness. A fixed six-instant UTC batch independently covers Beijing midnight
and UTC date rollover, both sides of the 08:00 boundary, and both sides of the
20:00 boundary. Direct helper observations and the scheduled observation are
compared with separately declared expected slot and next-slot timestamps.
Same-slot instants must produce the same synthetic run ID; distinct slots must
produce different IDs. The fixture emits only input time, slot, next slot, and
the synthetic ID. The observed values for the fixed synthetic workflow are:

| Input instant(s), UTC | Slot, UTC | Next slot, UTC | Synthetic run ID |
| --- | --- | --- | --- |
| 2026-12-05 15:59:59, 16:00:01; 2026-12-05 23:59:59 | 2026-12-05 12:00 | 2026-12-06 00:00 | `base-d0602ffdc4cc3546f62df311` |
| 2026-12-06 00:00:01; 11:59:59 | 2026-12-06 00:00 | 2026-12-06 12:00 | `base-23d8ad1b15c32748862556fe` |
| 2026-12-06 12:00:01 | 2026-12-06 12:00 | 2026-12-07 00:00 | `base-5dea7d54af62f631d15b52af` |

The Prefect deployment uses the harness's existing accelerated test cron and
bounded one-run Runner. Fixed timestamps are fixture inputs; they do not alter
or represent a production 08:00/20:00 schedule. The flow has no dynamic
parameters and sends no Base scan command, prompt, or research request. Its
entrypoint refuses a checkout `.env.local` node by strict root resolution and
`lstat` before importing `trader`; the pytest module uses the 07M collection
skip boundary, and a temporary inert canary verifies the refusal occurs before
any canary read or trader import.

This provides only isolated evidence that the existing pure helpers agree
inside one actual scheduled Prefect run and that the run reaches its observed
terminal state. It changes no production schedule or code, invokes no scanner,
business dispatcher, V2 database/data, or research path, and grants no
execution authority. The harness uses only its isolated ephemeral Prefect
operational store.

## Focused local validation

On Ubuntu 24.04 under WSL with Python 3.12 and Prefect 3.8.8, the 07N module
passed 3 tests with zero skips; the existing 07M module passed 5 with zero
skips; and directly related Base slot/retry-selector unit coverage passed 16
with zero skips. Ruff, Python compilation, and the staged diff check passed.
Only these focused test modules and Base-specific unit cases were run locally;
the full suite remains for the existing Linux CI workflow. No
semantic-port ledger entry is added.
