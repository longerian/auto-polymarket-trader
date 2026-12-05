# V3-07O Prefect T-2 window fixture

**Disposition:** `FIXTURE` under the V3-07 sequence in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md), section 4.6.

This test-only slice characterizes exactly the two existing kickoff-relative
pure helpers, `trader.automation.t2_scheduled_for` (kickoff − 2h) and
`trader.automation.t2_usable_until` (kickoff − 60s), through one actual
scheduled flow run in the bounded 05F Prefect harness. One fixed synthetic
kickoff batch carries a plain same-UTC-day instant, a negative-offset aware
representation, and one instant carried twice in equivalent UTC and Beijing
(+08:00) aware representations; the UTC-representation row and its non-UTC
sibling observe identical window edges, and the midnight instant makes both
edges roll the UTC day backwards. Expected timestamps are declared
independently as literals, never derived by the arithmetic under observation.
Direct helper observations and the single scheduled observation are compared
row for row. The observed values for the fixed synthetic batch are:

| Kickoff, as carried | Kickoff, UTC | Scheduled-for (− 2h), UTC | Usable-until (− 60s), UTC |
| --- | --- | --- | --- |
| 2026-12-06 12:00:00Z | 2026-12-06 12:00:00 | 2026-12-06 10:00:00 | 2026-12-06 11:59:00 |
| 2026-12-06 16:30:45−05:00 | 2026-12-06 21:30:45 | 2026-12-06 19:30:45 | 2026-12-06 21:29:45 |
| 2026-12-07 00:00:00Z | 2026-12-07 00:00:00 | 2026-12-06 22:00:00 | 2026-12-06 23:59:00 |
| 2026-12-07 08:00:00+08:00 | 2026-12-07 00:00:00 | 2026-12-06 22:00:00 | 2026-12-06 23:59:00 |

No due, claim, expiry, terminal, or replay semantics are asserted or invented:
the slice observes only the two pure window-edge functions and their existing
naive-kickoff `ValueError` refusal. The Prefect deployment uses the harness's
existing accelerated test cron and bounded one-run Runner, keeps exactly one
T-2 observation task in the scheduled scenario, and reuses the harness's
isolated ephemeral Prefect state and its safe independent reader, which the
test asserts observed the single scheduled run and its terminal task state.
The flow has no dynamic parameters and sends no dispatch command, prompt, or
research request. Its entrypoint resolves the checkout root strictly and
`lstat`s `.env.local` before importing `trader`, refusing when the checkout
cannot be confirmed; the pytest module uses the 07M pre-collection skip
boundary, and a temporary inert canary (never a repository `.env.local` file)
verifies the refusal occurs before any canary read or trader import.

This provides only isolated evidence that the existing pure helpers agree
inside one actual scheduled Prefect run. It changes no production schedule or
code, invokes no dispatcher, durable T-2 storage, V2 database/data, or
research path, and grants no execution authority.

## Focused local validation

Final post-review-fix verification on code commit
0ac611f11438057b4661db3b549496124606f0fd: on Ubuntu 24.04 under WSL with
Python 3.12.3 and the pinned Prefect 3.8.8, the 07O module passed together
with its directly related scheduled-observation siblings —
tests/test_v3_07o_prefect_t2_window_fixture.py,
tests/test_v3_07n_prefect_base_slot_fixture.py,
tests/test_v3_07m_prefect_recovery_read_fixture.py, and
tests/test_v3_07l_prefect_settlement_evidence_fixture.py — with 14 passed and
zero skips in 4m14.15s (one upstream FastAPI telemetry deprecation warning).
The focused T-2 window unit coverage (tests/test_automation.py -k
t2_schedule) passed 2 with 88 deselected. Ruff on the three changed Python
files passed, Python compilation passed, and git diff --check plus a
whitespace scan passed. Validation used a fresh ephemeral venv and the
dedicated D-drive pip/test cache outside the clone, with no prior 06I–07N
validation environment or cache. The full suite remains for the existing
Linux CI workflow; no CI was run. No semantic-port ledger entry is added.
