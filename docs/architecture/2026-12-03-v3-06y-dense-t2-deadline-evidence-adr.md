# V3-06Y: dense t2.research deadline-evidence characterization

Status: **Characterization ADR — adds one deterministic fixture test and this ADR only; no production, schema, CI, runtime, or configuration change; validation, review, and merge outcomes are owned by Codex and tracked in the PR and issue handoffs — none is claimed here**
Date: 2026-12-03
Parent / semantic ledger: #143 / #181
Incident shape source: the public #131 description only — a dense cohort where the last opportunity was never started before its deadline. This is V3 T-2 characterization and is deliberately distinct from #158's V2 T-24 incident: no fixed `lane=2` implementation is transferred, ported, or implied, and no production capacity is claimed. #181's `L-002` is sourced from #158's V2 T-24 incident and is not conflated with this #131 V3 T-2 fixture.
Implementation base: the `codex/v3-06y-dense-t2-deadline-evidence` working checkout of `v3` at `dfbdd0c` (V3-06X, PR #625); sole merge target: `v3`
Implementation author: Claude Code, using the operator-configured model (no model override)
Changed paths: `tests/test_v3_job_due_selection.py` (one added test) and this ADR

## Decision

Record, as a controlled deterministic fixture, the end-to-end deadline
evidence of the frozen V3-02C3c selection authority over a dense
`t2.research` cohort shaped like the public #131 description: several
opportunities share a schedule window, exactly two selection
opportunities are exercised before any deadline, and the last
opportunity is never started and never claimed before its own tighter
deadline, where it is terminalized by one real atomic expiry. The
evidence is produced only by actual repository/store operations —
`create`, `due_jobs`, `select_due`, `events`, `get`, and one reopen of
the same isolated store — under the existing `tmp_path`
`CandidateStore`. No event is fabricated, no row is written directly,
and no runtime, scheduler, worker, provider, or V2/live surface is
involved. The live V2 `data/trader.db` is never opened, moved, or
written.

No policy is decided or implemented here. The fixture supplies exactly
two pre-deadline selection opportunities as a scenario choice; that
count is not a runtime limit, a capacity bound, or a fairness rule, and
the test encodes none.

## Synthetic timeline and opportunities

All identifiers, instants, tokens, and input references are fictional.
`NOW` is the suite's existing synthetic `2026-09-10T00:00:00Z` anchor.

| Constant | Value | Meaning |
| --- | --- | --- |
| `cohort_scheduled` | NOW+10m | `scheduled_at` of `synthetic-t2-01`/`-02` |
| `opportunity_1` | NOW+12m | first explicit `select_due` instant |
| `opportunity_2` | NOW+15m | second explicit `select_due` instant |
| `claim_lease_until` | NOW+20m | lease expiry of both claims |
| `last_scheduled` | NOW+30m | `scheduled_at` of `synthetic-t2-03` (later than 01/02) |
| `last_deadline` | NOW+40m | `deadline_at` of `synthetic-t2-03` (tighter than 01/02) |
| `sibling_deadline` | NOW+90m | `deadline_at` of `synthetic-t2-01`/`-02` |

Three real `t2.research` `DomainJob` snapshots are created in reverse
selection order (`-03`, then `-02`, then `-01`). `-01` and `-02` share
the exact `scheduled_at` and `deadline_at`, so the frozen
`(deadline_at, scheduled_at, job_id)` total order resolves their tie by
`job_id` alone. `-03` is not yet scheduled at either opportunity (its
`scheduled_at` is later than both), then becomes due while both sibling
leases are already stale (`claim_lease_until < last_scheduled`) and
before its own tighter deadline, which precedes the siblings' later
ones. The test asserts these timeline invariants itself so the fixture
cannot silently drift.

## Exact evidence observed

Every item below is an assertion in the added test,
`test_dense_t2_cohort_last_opportunity_never_started_expires_at_deadline`,
against real operations of the unchanged seams:

1. At `opportunity_1`, `due_jobs` returns exactly `synthetic-t2-01`
   then `synthetic-t2-02` (`-03` not yet scheduled), and one
   `select_due` (`sel-06y-o1`) commits an actual `CLAIM` result for
   `synthetic-t2-01` with the request's exact lease triple and no
   `started_at`.
2. At `opportunity_2` — the second and last fixture-supplied
   opportunity — `due_jobs` returns exactly `synthetic-t2-02`, and one
   `select_due` (`sel-06y-o2`, distinct instant and distinct claim
   token) commits an actual `CLAIM` for `synthetic-t2-02`; the first
   claim's complete snapshot is unchanged.
3. At `last_scheduled`, `due_jobs` returns exactly `synthetic-t2-03`:
   the pre-deadline `CLAIMED` siblings are excluded despite their
   expired leases (exact-job reclaim stays the sole recovery
   authority), and their later deadlines do not yet make them
   expiration-eligible.
4. At `last_deadline` — `-03`'s exact UTC deadline — one distinct real
   `select_due` (`sel-06y-exp`) commits an `EXPIRE` result for
   `synthetic-t2-03` with the existing `DEADLINE_EXPIRED`
   classification (`ErrorClass.DEADLINE_EXPIRED`, occurrence scope as
   caller evidence), no owner, token, lease, or `started_at`, exactly
   one linked transition event of kind `EXPIRE` under the selection
   key, and exactly one unique ledger row.
5. The selection ledger holds exactly the three fixture selections —
   `claimed`, `claimed`, `expired` — with globally unique keys, each
   non-empty outcome linked to exactly its own job's single event, and
   each row carrying the canonical request fingerprint of its own
   request.
6. The two claimed siblings' complete snapshots and complete event
   chains are equal and unchanged before and after the expiry (compared
   as complete typed values, not raw row bytes); each chain is exactly
   one `CLAIM` event and no job in the fixture has any `START` event or
   a `started_at` value.
7. After closing and reopening the same `tmp_path`-backed store,
   replaying the identical expiry request returns the originally
   recorded expiry result, and the raw job rows, event rows, and
   selection ledger are unchanged and remain unique: the replay writes
   nothing. `synthetic-t2-03` remains `EXPIRED` (never served, never
   claimed), and the siblings remain exactly their claimed selves with
   their single `CLAIM` chains.

Nothing outside these observed outcomes is asserted: any property that
would require a seam this frozen surface does not expose was omitted
rather than approximated.

## What this proves — and for what

For this controlled synthetic fixture only, the test proves
deterministic dense-cohort ordering under the frozen total order
(including the shared-timestamp `job_id` tie break), durable
claim/expiry persistence through the real selection transaction, the
exclusion of pre-deadline claimed siblings with stale leases from the
due scan, committed deadline expiry of a never-started opportunity with
the existing classification, sibling isolation across the expiry, and
exact zero-write replay of the persisted expiry after a reopen.

## Explicit limits — not proven here

This characterization does not prove, and no claim is made for:

- runtime worker capacity or any lane/limit/concurrency policy — none
  exists in this seam and none was invented (the two opportunities are
  a fixture choice, not a bound);
- throughput or scheduling cadence under any load;
- fairness or ordering guarantees under concurrent competing workers
  beyond the already-characterized `BEGIN IMMEDIATE` serialization of
  distinct selection keys;
- automatic catch-up, recovery, or retry of the never-started
  opportunity — the expired row stays terminal, and stale-lease
  reclaim remains a separate exact-job authority outside this fixture;
- any bounded live capacity guarantee, overload diagnostic, or
  admission decision;
- production or V2 pressure behavior, T-24 windowing, or any transfer
  of #158's fixed V2 lane mechanics — #158 remains a separate V2
  incident with its own owner.

Each of those remains unimplemented and needs its own design and
evidence before any claim. No policy, scheduler, runtime, or capacity
mechanism was added by this change.

## Frozen scope

Changed paths are exactly `tests/test_v3_job_due_selection.py` (one
added characterization test; no existing test, helper, module constant,
or module docstring modified) and this ADR. No production module,
schema, migration, dependency, configuration, CI, runtime, V2/master
surface, or live data was touched; no tests or git operations were run
by the implementer — validation and review belong to Codex.
