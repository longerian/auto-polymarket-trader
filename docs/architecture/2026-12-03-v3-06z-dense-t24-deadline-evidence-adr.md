# V3-06Z: dense synthetic T-24 fixture deadline-evidence characterization

Status: **Characterization ADR — adds one deterministic fixture test and this ADR only; no production, schema, CI, runtime, or configuration change; validation, review, and merge outcomes are owned by Codex and tracked in the PR and issue handoffs — none is claimed here**
Date: 2026-12-03
Parent / semantic ledger: #143 / #181
Sample source: #158 — the separate, factual V2 T-24 production dense-cohort incident (serial service plus a whole-run budget meant the affected research of a dense cohort completed only 12.7–18.6 hours before kickoff — T-12.7h–T-18.6h — rather than around the T-24 mark 24 hours before kickoff). #158 is already closed after its V2 fix and production observation; nothing here reopens, re-fixes, or re-litigates it. This slice is deliberately distinct from #131/V3-06Y, the V3 T-2 characterization (a dense cohort whose last opportunity was never started before its tighter T-2 deadline): different incident, different window, different fixture. No #158 V2 remedy — in particular the fixed V2 `lane=2` (concurrency=2) service mechanics — is transferred, ported, or implied, and no production capacity is claimed.
Implementation base: the `codex/v3-06z-t24-dense-deadline-evidence` working checkout of `v3` at `d006389` (V3-06Y, PR #626); sole merge target: `v3`
Implementation author: Claude Code, using the operator-configured model (no model override)
Changed paths: `tests/test_v3_job_due_selection.py` (one added test) and this ADR

## Decision

Record, as a controlled deterministic fixture, the end-to-end deadline
evidence of the frozen V3-02C3c selection authority over a dense
six-job cohort shaped like the #158 V2 T-24 incident's density only:
every row is due at the first observation, exactly two finite early
selection opportunities are exercised, an explicit backlog remains,
and two sibling stores built from the exact same synthetic cohort
parameters then diverge over the same backlog target. The positive
path serves that target — the never-served cutoff candidate — with an
actual persisted claim strictly before its own deadline. The
missed-cutoff path supplies no further pre-cutoff opportunity: at the
target's own deadline the frozen global order first forces the real
expiries of the two earlier-claimed rows, and only then does the
still-`SCHEDULED`, never-served target itself receive a real
`DEADLINE_EXPIRED` expiry — the remaining-work failure shape of #158 —
while a later-deadline scheduled sibling stays serviceable and takes
an actual claim under another fresh key.

The evidence is produced only by actual repository/store operations —
`create`, `due_jobs`, `select_due`, `events`, `get` — over two
independent `tmp_path` `CandidateStore` databases. No event is
fabricated, no row is written directly, and no runtime, scheduler,
worker, provider, budget, or V2/live surface is involved. The live V2
`data/trader.db` is never opened, moved, or written.

The cohort's job type is the clearly synthetic opaque
`fixture.t24.research`. No production T-24 job type exists in this
seam and none is added: no type vocabulary, mapping, or adapter is
introduced.

No policy is decided or implemented here. The timeline instants, the
deadline tiers, the two early opportunities, the single catch-up
opportunity, and the post-cutoff opportunity are fixture choices.
They are not an SLA, a capacity or budget envelope, a service
cadence, an automatic catch-up, an alerting rule, or a concurrency
commitment, and the test encodes none.

## Why the predecessor expiries are necessary

Under the frozen contract, `select_due` always chooses the minimum
`(deadline_at, scheduled_at, job_id)` key among the eligible rows,
and a claimed row whose `deadline_at <= occurred_at` is
deadline-expired and therefore selectable. Because the two early
opportunities necessarily claim the two smallest keys — the earliest
deadline tier — any later backlog row's deadline is at or after that
tier. So at the cutoff candidate's own deadline the two
earlier-claimed rows are already deadline-expired and still sort
ahead of the candidate: no single selection can reach the unserved
candidate first. The fixture does not skip or simulate this. Two
distinct fresh selection keys commit the two real predecessor
expiries, and only the third fresh key reaches the still-`SCHEDULED`
candidate. This ordering consequence is itself part of the recorded
evidence.

## Synthetic timeline and order

All identifiers, instants, tokens, and input references are fictional;
`NOW` is the suite's existing synthetic `2026-09-10T00:00:00Z`
anchor. The deadline tiers run out to a T-24-shaped `NOW+24h` outer
edge.

| Constant | Value | Meaning |
| --- | --- | --- |
| `earliest_scheduled` | NOW+2h | `scheduled_at` of `fixture-t24-04` |
| `cohort_scheduled` | NOW+3h | `scheduled_at` of `fixture-t24-01`/`-02` (the tie pair) |
| `target_scheduled` | NOW+4h | `scheduled_at` of `fixture-t24-03` |
| `latest_scheduled` | NOW+5h | `scheduled_at` of `fixture-t24-05`/`-06` |
| `first_observation` | NOW+6h | first explicit `select_due` instant; all six rows due |
| `opportunity_2` | NOW+6h30m | second explicit `select_due` instant |
| `claim_lease_until` | NOW+9h | lease expiry of both early claims |
| `catch_up_opportunity` | NOW+10h | the positive path's extra pre-cutoff selection |
| `catch_up_lease_until` | NOW+15h | that claim's lease expiry |
| `pre_cutoff_snapshot` | NOW+20h | read-only backlog snapshot, before every deadline |
| `cohort_deadline` | NOW+21h | `deadline_at` of `fixture-t24-01`/`-02` |
| `cutoff_deadline` | NOW+22h | `deadline_at` of `fixture-t24-03` (the cutoff candidate) |
| `post_cutoff_opportunity` | NOW+22h30m | the missed path's later fresh-key selection |
| `post_cutoff_lease_until` | NOW+22h45m | that claim's lease expiry |
| `sibling_deadline` | NOW+23h | `deadline_at` of `fixture-t24-04`/`-05` |
| `outer_deadline` | NOW+24h | `deadline_at` of `fixture-t24-06` |

Six real `fixture.t24.research` `DomainJob` snapshots are created in
each store, in exact reverse selection order (`-06`, `-05`, `-04`,
`-03`, `-02`, `-01`). At the first observation the frozen
`(deadline_at, scheduled_at, job_id)` total order is exactly:

1. `fixture-t24-01` then 2. `fixture-t24-02` — identical
   `deadline_at` (`cohort_deadline`) and identical `scheduled_at`
   (`cohort_scheduled`): the stable `job_id` tie break, and the two
   rows the early opportunities claim;
3. `fixture-t24-03` — the next deadline tier (`cutoff_deadline`):
   the cutoff candidate;
4. `fixture-t24-04` then 5. `fixture-t24-05` — the
   `sibling_deadline` tier, `-04`'s earliest `scheduled_at` ahead of
   `-05`'s latest;
6. `fixture-t24-06` — the `outer_deadline` tier.

Each ordering level is exercised on its own: the `job_id` tie decides
-01/-02, `scheduled_at` decides -04/-05 within one deadline tier, and
`deadline_at` dominates everywhere — `-04`'s earliest `scheduled_at`
still sorts after `-03`'s later deadline, and `-06` sorts last despite
sharing `-05`'s `scheduled_at`. The test asserts the full strictly
increasing invariant chain of the sixteen instants above itself, so
the fixture cannot silently drift.

## Exact evidence observed

Every item below is an assertion in the added test,
`test_dense_t24_cohort_backlog_claimed_before_deadline_or_expired_at_missed_cutoff`,
against real operations of the unchanged seams. Both stores replay one
identical prologue over the exact same cohort parameters; the sibling
paths then diverge.

Shared prologue (both stores):

1. `due_jobs(first_observation)` returns all six rows in the total
   order above — all six are due at the first observation.
2. One `select_due` (`sel-06z-o1`) commits an actual `CLAIM` for
   `fixture-t24-01` and a second, distinct-key selection
   (`sel-06z-o2`, a distinct instant and a distinct claim token)
   commits an actual `CLAIM` for `fixture-t24-02`: exactly one row is
   claimed per opportunity, both from prior status `SCHEDULED`, both
   with `started_at` `None` — claimed, not started.
3. `due_jobs(pre_cutoff_snapshot)` — read-only, before every deadline —
   returns exactly the backlog `-03`, `-04`, `-05`, `-06`.
   Distinguished by persisted status: the tie pair is `CLAIMED`, each
   with exactly one `CLAIM` event and leases stale since
   `claim_lease_until`; every backlog row is still `SCHEDULED` with
   no transition events at all. No row anywhere carries `START` or
   `COMPLETE` evidence.

Positive sibling path (same original cohort, first store):

4. One further finite pre-cutoff `select_due` (`sel-06z-a3`, at
   `catch_up_opportunity`, strictly before `cutoff_deadline`) commits
   an actual `CLAIM` for `fixture-t24-03` — the very cutoff candidate
   the missed path expires — from prior status `SCHEDULED`. The
   persisted snapshot equals the claim result with the request's
   lease, exactly one `CLAIM` event, and `started_at` `None`. The
   remaining backlog stays `SCHEDULED` and due, nothing is terminal,
   and the store's selection ledger holds exactly three `claimed`
   rows under globally distinct keys, each linked to its own single
   transition event.

Missed-cutoff sibling path (same original cohort, second store):

5. At `cutoff_deadline` the frozen global order makes the two
   predecessor expiries necessary (see the section above): two
   distinct fresh keys (`sel-06z-e1`, `sel-06z-e2`) commit real
   `EXPIRE` results for `fixture-t24-01` and `fixture-t24-02` —
   prior status `CLAIMED` (claimed at the early opportunities, never
   started, leases stale for over half the synthetic window),
   tokenless, each leaving a real chain of exactly one `CLAIM` then
   one `EXPIRE` under its own selection key.
6. Only then does a third fresh key (`sel-06z-e3`) commit the real
   `EXPIRE` for `fixture-t24-03` — prior status `SCHEDULED`: never
   claimed, never served in this store, the unserved-backlog
   remaining-work shape of #158 — with the existing
   `DEADLINE_EXPIRED` classification (occurrence scope as caller
   evidence), no owner, token, lease, or `started_at`, and a whole
   chain of exactly one `EXPIRE` event.
7. After the cutoff, at `post_cutoff_opportunity`
   (`cutoff_deadline <= now < sibling_deadline`), another fresh key
   (`sel-06z-c1`) commits an actual `CLAIM` for the later-deadline
   scheduled sibling `fixture-t24-04`.
8. Terminal versus serviceable, by persisted status: exactly
   `fixture-t24-01`/`-02` (claimed then expired) and
   `fixture-t24-03` (never served) are terminal `EXPIRED`;
   `fixture-t24-04` is `CLAIMED` with its own fresh claim;
   `fixture-t24-05`/`-06` remain `SCHEDULED` and still due. No row
   anywhere is started or completed. The store's selection ledger
   holds exactly six rows — `claimed`, `claimed`, `expired`,
   `expired`, `expired`, `claimed` — under globally distinct keys
   with distinct transition events.

Nothing outside these observed outcomes is asserted: this fixture
deliberately does not replicate 06Y's exhaustive raw-row ledger dumps
or reopen/replay block.

## What the states mean here

`CLAIMED` means exactly one persisted claim: a lease owner, token, and
expiry recorded by one real `CLAIM` transition — and nothing more. In
this fixture the two early claims are never started and end
claimed-then-expired; a claim is never read as a start, a completion,
or service. `EXPIRED` means one real tokenless hard-deadline expiry
under a fresh selection key, and covers two distinct shapes here: the
claimed-but-never-started predecessor rows, and the cutoff candidate
that was never claimed at all — never served. No `START` or
`COMPLETE` transition event exists in either store, `started_at` is
`None` on every row at every observed instant, and the frozen
contract's rule holds throughout: no `START` or `COMPLETE` labels
exist without actual events.

## Explicit limits — not proven here

This characterization does not prove, and no claim is made for:

- any capacity, throughput, latency, or budget envelope — the #158
  incident's whole-run budget behavior has no analogue here, and the
  two early opportunities plus one catch-up opportunity are fixture
  choices, not bounds;
- any admission, overload, or backpressure decision or diagnostic;
- any concurrency, reservation, queueing, or worker behavior — no
  scheduler, worker, lane, or fairness authority exists in this seam,
  and #158's fixed V2 `lane=2` concurrency is neither transferred nor
  implied;
- any cadence, automatic catch-up, retry, recovery, or alerting
  semantics — the positive path's extra opportunity is a supplied
  fixture event, not an automatic mechanism, and the expired rows
  stay terminal;
- any production, V2, or live observation — everything above is
  isolated synthetic `tmp_path` SQLite state.

## #158-shaped acceptance not established by this V3 fixture

#158 is closed: its historical V2 fixes and a real production
observation exist and stand on their own as V2 evidence. Nothing here
reopens, re-litigates, or diminishes that closed V2 issue, and this
fixture must not be cited as its resolution. The items below are the
#158-shaped properties that this V3 fixture does not establish and
that the V3 port has not yet evidenced in any form — the historical
V2 fix and production observation are not V3 evidence. Each needs its
own V3 design and evidence before any claim:

- a V3 capacity/latency/budget envelope for dense cohorts (how many
  opportunities fit in a window, at what latency cost, under what
  budget governance);
- V3 admission and overload diagnosis (detecting and reporting that a
  dense cohort will not be served in time);
- V3 concurrency/reservation/worker behavior (how many rows may be
  concurrently claimed and actually started, and what a reservation
  guarantees);
- V3 production observation or canary evidence under a real dense
  T-24 cohort.

## Semantic disposition: #181 L-002

`L-002` (dense-cohort deadline/capacity semantics) disposition for
this slice: **FIXTURE**. The added test supplies isolated
deterministic fixture evidence of the frozen selection authority's
deadline ordering, backlog claiming, necessary predecessor expiry
ordering, and hard-deadline expiry of an unserved backlog row over a
synthetic dense cohort — nothing more. It does not establish capacity
semantics, does not resolve `L-002`, and is not production or runtime
evidence.

## Frozen scope

Changed paths are exactly `tests/test_v3_job_due_selection.py` (one
added characterization test; no existing test, helper, module
constant, or module docstring modified) and this ADR. The fixture's
scope is frozen to exactly the two sibling paths above and their
shared prologue — the two finite early opportunities with their
explicit backlog and read-only pre-cutoff snapshot, the positive
pre-cutoff claim of the cutoff candidate, and the missed-cutoff path
of the two necessary predecessor expiries, the candidate's own
`DEADLINE_EXPIRED` expiry, and the later sibling's fresh-key claim —
and nothing else. No production module, schema, migration,
dependency, configuration, CI, runtime, V2/master surface, or live
data was touched; no production T-24 job type or mapping was added;
no tests or git operations were run by the implementer — validation
and review belong to Codex.
