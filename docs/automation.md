# Unattended Automation & the Fixed T-2 Dispatcher (Issue #55)

This document defines the durable scheduling model that replaced per-match
OpenClaw one-shot creation, and — since issue #54 — the bounded-batch +
durable-checkpoint contract that governs how much T-24 research one base
scan occurrence may carry. The history behind it: T-2 one-shot creation had
degraded into a human relay — isolated sessions have no cron-write permission,
`sessionTarget=current` fixes were reset by the runtime, and cron-wake from
isolated sessions is restricted. Every failure streak (8/10, 8/11, 8/14, 8/15)
ended with matches missed or a human manually rebuilding tasks.

## Base scan bounded batches + durable checkpoint/resume (Issue #54)

The 8/14 incident: the 20:00 scan timed out 4× (600s each), burned the
retry budget on the same heavy load, then silently gave up — an 11.5-hour
coverage gap until the 08:00 slot. The lone 8/15 success ran 898s/900s.
Root cause: **one occurrence carrying the whole manifest's research**
(23 candidates × multi-round web research cannot fit in one 600–900s
gateway occurrence), not a too-small timeout.

Symptoms already eliminated by #55 (not re-fixed here): a scan timeout can
no longer lose T-2 scheduling — every future directive is persisted to
SQLite *before* research runs — and a dispatcher outage no longer fails
still-tradable candidates (rows stay claimable until kickoff − 60s).

What this contract fixes: one occurrence now hands out and processes a
**bounded unfinished batch**, every completed candidate is durably
checkpointed, later occurrences resume from the remaining set, and
progress/failure is machine-readable at all times.

```text
base scan occurrence
  → daily-run --source automation --read-only --json   (manifest + durable T-2 rows, #55)
  → read scan_batch: completed / remaining / batch_keys (bounded, deterministic)
  → research exactly batch_keys, one research/<key>.json per candidate
    (each written file = durable checkpoint; never redo completed_keys)
  → rerun daily-run: finalize_t24 covers the finished candidates (idempotent)
  → report scan_batch progress (completed / remaining / blocker)

next base occurrence
  → scan_batch recomputed from durable checkpoint state
  → hands out the next bounded unfinished batch — never research from scratch
```

Policy:

| Dimension | Contract |
|---|---|
| Batch bound | `SCAN_RESEARCH_BATCH_LIMIT = 8` unfinished candidates per occurrence (`trader/daily.py`). At the observed ~39s/candidate pace the research phase stays ≈350–450s, leaving headroom in the shortest (600s) occurrence; 23 candidates converge in three base occurrences (t₀ → t₀+12h → t₀+24h on the cadence below), inside the 48h horizon (issue #75: re-derived for the 12h cadence). |
| Cadence | **One authoritative production cadence** (issue #75, superseding the #54 R2 6h model per the 2026-08-20 operator decision): a fixed base occurrence every **12 hours** at Beijing 08:00/20:00 — `BASE_SCAN_SLOT_INTERVAL = timedelta(hours=12)` (`trader/daily.py`), `BASE_AUTOMATION_RRULE` (`trader/automation.py`), and the production cron job (`openclaw/cron/cron-manifest.yaml`, `0 8,20 * * *` Asia/Shanghai) are the same contract; the gateway job update is an operator-side deployment step, like the #55 dispatcher registration. The retired 6h `0 */6` grid is preserved only as history: under 12h the deadline tier widens (candidates enter the last-serviceable tier up to 12h early) and the hard throughput limit becomes 8 candidates per 12h slot. At the observed scan density (≈6 candidates / 12h) the average has headroom, but if any single final-serviceable 12h slot ever has more than 8 candidates whose cutoffs fall inside it, that is a **known hard throughput limit** — some candidates may not be processed in time. It is a documented limit, not a hidden one, and it is not promised never to happen. |
| Selection order | `rank_research_candidates`: **deadline tier first** — a candidate whose usable cutoff (kickoff − 60s, the #53/#55 boundary) falls before the NEXT scheduled base occurrence (i.e. the current occurrence is its last serviceable slot) outranks every stronger-leadership later-kickoff sibling, so an initially serviceable candidate cannot expire solely because it sat behind the bounded backlog. The NEXT occurrence is the true fixed 08:00/20:00 grid point (`next_base_occurrence`, `trader/automation.py`) — not a rolling 12h window from `now`. Within each tier: clearer current market leadership (top-quote gap, then top quote), then earlier kickoff, then candidate key — a total order, so batch selection is deterministic and idempotent across retries. Residual capacity boundary: more than 8 candidates whose cutoffs all fall inside one final 12h slot is a **known hard throughput limit** (8 per slot), not a ranking starvation — the observed average (23 candidates / 48h horizon ≈ 6 per 12h) has headroom, but a denser final slot would leave some candidates unprocessed in time; no promise is made that it never happens. |
| Checkpoint granularity | The per-candidate research file on disk (`research/<candidate>.json`) — exactly the #53 candidate-scoped lineage digest source. `finalize_t24` stays idempotent (`_finalize_covers_all`); window-closed candidates terminalize via #53 `expired_no_trade`; malformed files fail their own candidate closed (investigate), never silently re-researched. |
| Resume | Every occurrence recomputes the remaining set from durable state (manifest + files + usable windows). No in-memory or session-local selection exists, so timeouts, retries, and later occurrences all hand out the identical next batch until files land. |

Observability (machine-readable, no new alerting system):

- `daily-run --source automation --json` (base) carries a `scan_batch` block:
  `batch_limit`, `total_candidates`, `completed`/`completed_keys`,
  `remaining`/`remaining_keys`, `batch_keys`, `window_closed_keys`,
  `malformed_keys`, `research_complete`.
- `python trader.py scan-progress [--workflow <id>] --json`: read-only
  projection of the same state (plus workflow status / pending action /
  last error) for post-mortems — never advances the workflow.
- Every base occurrence records a durable `base_scan_batch_progress` audit
event (progress snapshot + blockers), success or failure alike.

## Failure alerts (gateway cron `failureAlert` — existing capability)

OpenClaw gateway cron jobs natively support a `failureAlert` block
(`after`, `channel`, `to`, `cooldownMs`, optional `mode`/`accountId`/
`includeSkipped`). This repository's manifest
(`openclaw/cron/cron-manifest.yaml`) references it for the base scan and
the T-2 dispatcher (alert after 2 consecutive failed runs, 1h cooldown,
#polymarket), and — since Issue #142 P0-B — for the daily-review core with
`after: 1` (the daily report occurs once per day; waiting for two
consecutive failures would delay operator visibility by a day) and for
the daily-review sidecar (`after: 2`, alerts to #polymarket). The
gateway-side job update is a post-merge operator step —
no new alerting system is built here, and no runtime code reads or writes
platform cron state.

## Daily-review core / sidecar split (Issue #142 P0-A)

Since Issue #142 Phase 1 the 21:00 daily review is physically split into
two fixed cron jobs with separate failure domains:

- **daily-review core** (21:00, `prompts/daily-review.md`): settlement,
  attribution, Hindsight, canonical stats, report finalize (single write),
  first memory backup, `#polymarket` announce. It executes **no** eval /
trace / dual-judge work and its delivery is structurally independent of
any eval sidecar state.
- **daily-review sidecar** (21:30, `prompts/daily-review-sidecar.md`):
  Continuous Eval, trace normalization, Dual-Judge, human-review
  notifications (former steps 5/5a/5b/5c). It never rewrites the finalized
  daily report, reads prerequisites only from durable DB/files (missing
  prerequisites are explicit NOOP/DEGRADED, never a reason to mutate the
core report), and has zero authority over the core delivery state.

Production A/B evidence motivating the split (2026-09-01, same prompt
21:00 `error`+not-delivered vs 21:10 rerun `ok`+delivered) is recorded in
issue #142. Contract mirrors: `openclaw/prompts/daily-review.md`,
`openclaw/prompts/daily-review-sidecar.md`,
`openclaw/cron/cron-manifest.yaml`, and the gateway cron payloads
(operator sync step, like every other mirror change).

## Silent not-delivered delivery verifier (Issue #142 P1-C)

The gateway-native `failureAlert` (P0-B) only fires on `error` runs. The
remaining gap is the **2026-09-01 run-3 class**: a run that finishes with
`status=ok` but `delivery=not-delivered` — the daily report silently never
reaches `#polymarket` and no native alert fires. `scripts/verify_daily_delivery.py`
is the deterministic, **alert-only** verifier for exactly that class:

- After the expected core completion window (21:00 + `--window-minutes`,
  default 45) it fetches the live job state via the single read-only
  command `openclaw cron get <job-id>` (default job
  `dec9d961-20b6-496c-881d-d39ebe05606e`) and classifies the **last
  occurrence for today** (Asia/Shanghai, zoneinfo-deterministic boundaries):
  - `DELIVERED` — ok + delivered → silent NOOP, exit 0.
  - `EXECUTION_ERROR` — run errored → annotate only, exit 0; the native
    `failureAlert.after=1` owns alerting (never rerun).
  - `DELIVERY_ANOMALY` — ok + not-delivered (or no occurrence for today
    after the window closed) → print the alert text plus one compact
    machine-readable JSON line and exit `3` so a wrapper can alert.
  - `NO_OCCURRENCE_YET` — before the window closes → NOOP, exit 0.
- **It NEVER reruns settlement / Hindsight / review to "repair" delivery**
  (alert-only first; a manual replay is always an explicit operator
  decision) and it issues no gateway command other than the read-only
  `cron get`.
- Expected wiring (operator choice, deliberately NOT registered in code):
  a one-shot manual check after an incident, or a small wrapper cron at
  ~22:15 Asia/Shanghai that runs
  `python scripts/verify_daily_delivery.py` and forwards the alert on
  nonzero exit. No new gateway cron is added by this repository.

## Daily-review artifact watchdog (Issue #297)

The #142 P1-C verifier still only sees run status / delivery flags. The
2026-09-16..09-20 incident class is one level deeper: five consecutive
nights the 21:00 core cron (dec9d961) finished `status=ok` but the LLM in
the isolated session silently under-executed the prompt checklist — step 7
(the daily report write) was skipped, near-zero text output, and the
artifact never landed on disk. `scripts/verify_daily_review_artifact.py`
is the deterministic, **artifact-level** fail-closed verifier for that
class:

- Checks that `~/.openclaw/workspace/memory/polymarket/reviews/
  YYYY-MM-DD_daily.md` (the workspace authoritative copy, per the #52
  memory write contract — never the repo rsync backup) exists and is
  non-trivial (default minimum 200 bytes, guarding against empty/
  placeholder stubs). Default date: today, Asia/Shanghai. `--date` and
  `--reviews-dir` overrides exist for replay/testing.
- Exit codes: `0` OK / `1` MISSING / `2` INVALID / `3` INPUT_ERROR —
  fail-closed, structured JSON + human-readable line on stdout.
  Zero LLM, zero network, read-only.
- **Alert-only**: it never writes, never reruns any business workflow,
  never repairs the artifact. Fixing is always an operator decision.
- Wiring (two layers, mirroring the #260 cron-fallback pattern):
  1. In-cron closing hardening: `openclaw/prompts/daily-review.md` step 9b
     now runs the verifier after 9a and records OK/failure in the final
     delivery message's 「✅ 执行状态汇总」 (per the #52 "closing failures
     do not escalate" contract — no abort, no skipped delivery).
  2. Independent watchdog cron (prompt: `openclaw/prompts/
     daily-review-watchdog.md`, deliberately **not registered by this
     repository**): recommended config `5 23 * * *` Asia/Shanghai,
     sessionTarget isolated, delivery #polymarket — on nonzero exit it
     posts an explicit 🔴 missing-artifact alert; on success it stays
     silent (literal `NO_REPLY`, zero-noise).

### Post-registration checklist: verifying the watchdog actually works

Because the watchdog cron is deliberately registered **outside** this repo,
registration can silently drift (wrong schedule, wrong sessionTarget, prompt
path typo). After registering (or changing) the watchdog, verify it works:

1. **Dry-run the script** from the exact working dir the prompt uses:
   `cd ~/Documents/auto-polymarket-trader && python3 scripts/verify_daily_review_artifact.py`
   — expect exit 0 (artifact valid) during normal days; the same command with
   `--date 2000-01-01` must exit 1 (MISSING) as a negative control.
2. **Inspect the cron entry**: `openclaw cron list` (or the gateway config)
   shows the 23:05 Asia/Shanghai entry with the `daily-review-watchdog`
   prompt and #polymarket delivery target — confirm no typo in paths.
3. **Check the session log** after the first scheduled fire: a session ran,
   executed the verifier, and exited without traceback.
4. **Negative test once**: temporarily point a test cron at
   `--reviews-dir /tmp/definitely-missing` and confirm the 🔴 alert actually
   lands in #polymarket; then remove the test cron.

## Hindsight Gap feedback loop (PR #74)

The 21:00 review cron's step 3a mines, for every wrong prediction,
what information was publicly available pre-match but missed by the
research evidence. Contract mirrors: `openclaw/prompts/daily-review.md`
(3a step), `openclaw/prompts/scan-12h.md` (step 4 must-check injection),
`openclaw/prompts/t2-dispatch.md` (T-2 ladder must-check refresh),
`openclaw/cron/cron-manifest.yaml`, and the gateway cron payloads
themselves (operator sync step, like every other mirror change).

Key semantics:

1. **Wrong-sample definition** — unique market (strategy variants
   collapse), decision-time research artifact (T-2 overrides T-24),
   `ranking[0] != market_resolutions.winning_outcome`.
2. **Bounded batch** — at most 3 wrong matches per run; durable
   checkpoint in `data/hindsight-gaps/state.json`; leftovers resume
   next run (the outer cron has a hard timeout).
3. **Anti-hindsight-leakage, fail closed — time boundary is the
   decision cutoff, not kickoff** — a signal enters the must-check
   register only with a `pre_match_source_url` whose `published_at`
   satisfies `published_at <= decision_cutoff_at`, where
   `decision_cutoff_at` is the generated/frozen timestamp of the
   research artifact the decision actually used (T-2 overrides T-24).
   News published after the decision but before kickoff could not
   have been known by that research, so it stays a post-match
   observation only. Unverifiable publication time, or a missing
   `decision_cutoff_at`, also fail closed to observation.
4. **Register consumers (eligibility-filtered, R3)** — the must-check
   gate (T-24 scan step 4 + T-2 dispatcher ladder) consumes ONLY
   `分类 == 未查` rows whose `pre_match_source_url` / `published_at` /
   `decision_cutoff_at` are all valid and satisfy
   `published_at <= decision_cutoff_at`; any missing or unverified
   field fails closed (no confidence impact). `观察` rows are
   post-mortem records only (never injected, never gating); `源质量`
   rows act only as source exclusion/down-rank rules; `被淹没` rows
   only require explicit contrary_case/evidence-weight handling.
   Eligible must-checks are injected into the T-24 source ladder and
   re-refreshed by the T-2 dispatcher (rotation/lineup news often
   breaks near kickoff); uncovered eligible must-checks forbid
   `high confidence`. Every wrong market is classified
   `research_gap` / `execution_of_known_risk` / `match_variance` /
   `post_decision_information` — only decision-cutoff-verified
   `research_gap` may enter the register (variance never becomes a
   rule).
5. **Register format** — workspace-authority file
   `~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md`
   with `pre_match_source_url` / `published_at` / `decision_cutoff_at` /
   `occurrence_count` / `first_seen_at` / `last_seen_at`; recurrence
   increments the count,
   and `occurrence_count >= 2` suggests promotion into
   AUTO_TUNING_RULES observational items (still via shadow/eval/
   human approval — never directly to live). The authoritative
   column contract is the versioned schema
   `docs/missing-signals-schema.md` (repo-side, CI-verifiable);
   the live workspace register follows it and was migrated in the
   same PR. Post-match evidence gathering follows the R3 post-match
   source ladder (first-party official → local-language professional
   media → beat reporters/tactical analysts → structured match data),
   is structured per `post_match_*` fields, and each candidate gap
   walks the claim → pre-match backsearch → `evidence[]` diff chain
   (all pinned in `docs/missing-signals-schema.md`).
6. **Checkpoint isolation & resume** —
   `data/hindsight-gaps/` is gitignored runtime state (never
   committed); each run drains the previous `pending` backlog
   before appending newly resolved wrong markets, and a date
   change never resets the unprocessed backlog.

## Daily review finalize hardening (Issue #52)

The 2026-08-14 incident: the 21:00 review cron completed every
substantive step (settlement, reviews, DB stats, Continuous Eval +
Trajectory), then died on the final tuning update — consecutive
incremental `edit` calls against
`memory/patterns/AUTO_TUNING_RULES.md` whose `oldText` anchors went
stale after the first edit succeeded. The single tool error escalated
to a failed run, cancelled delivery (`lastDeliveryStatus:
not-delivered`), and a skipped memory backup. The 2026-08-18 run hit
the same first-edit mismatch and only survived by retrying with
different anchors — and by re-doing every memory edit on a second,
diverged copy. Session evidence: runs `baaeeddb` (8/14 21:51) and
`275c31d6` (8/18 21:00).

The repo contract mirrors (`openclaw/prompts/daily-review.md`,
`openclaw/cron/cron-manifest.yaml`, and the gateway cron payload
itself — operator sync step, like every other mirror change) now
mandate:

1. **Single mutable copy** — memory files are edited only under
   `~/.openclaw/workspace/memory/polymarket/`; the repository's
   `memory/` directory is purely the rsync destination of
   `backup_memory.sh` (`--delete` would silently revert repo-side
   edits, which is exactly the divergence the 8/18 run fought).
2. **One whole-file write per file** — read the full current file,
   compute every section change, then rewrite the file once. No
   incremental `edit`, no multiple writes to the same file in one run.
   Whole-file rewrites have no `oldText` matching, so the #52 failure
   class cannot recur.
3. **Format preservation** — a rewrite must keep the section layout
   and table columns intact, above all the league fuse table
   (`| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |`): `trader/fuse.py`
   parses it positionally, and a mangled table silently fails open to
   "no league fused".
4. **Ordering** — the aggregate report and the memory backup run
   BEFORE the tuning-rules rewrite, so core outputs are durably
   persisted before the (now last) mutation step; a failure there must
   not abort the run or cancel delivery — it is recorded in the
   status summary of the final delivered message instead (item 6).

5. **Post-tuning re-propagation** — immediately after a successful
   tuning rewrite, the run re-executes `backup_memory.sh` as a
   best-effort second propagation (PR #69 review 4970493821 P0-1).
   The fuse authority `trader/fuse.py` reads is the repository copy
   (re-read on every dispatcher invocation), so a review-evening fuse
   must be visible to the NEXT dispatcher invocation — a fuse
   activation lag of up to one scan slot (≤12h) is explicitly
   NOT accepted. A failure of this second propagation is non-fatal (the
   core report and the first backup are already durable) but MUST be
   recorded in the final delivered message's status summary, warning that
   the fuse change exists only in the workspace authority copy until the
   next backup lands (next-day review run must re-check).
6. **Finalized daily report** — the persisted
   `reviews/YYYY-MM-DD_daily.md` is the stable artifact of steps 7–8
   (written once, already backed up). After step 7 the run must never
   reopen or rewrite that file (PR #69 review 4970736571 P1-1): a
   second write would violate the one-write rule above and diverge the
   backed-up snapshot. The final success/failure of steps 9/9a lives
   ONLY in the execution-status summary of the final delivered
   response, so tail failures still surface to the operator without
   any post-backup mutation of the report file.

## Model idle watchdog (Issue #63 P2-2 — native capability, config-only)

The installed OpenClaw runtime (2026.6.6, `docs/concepts/agent-loop.md`
"Timeouts") natively ships a model idle watchdog: a model request is
aborted when no response chunks arrive before the idle window
(`models.providers.<id>.timeoutSeconds`, capped at 120s by default).
Caveat: cron-triggered runs with NO explicit model or agent timeout
DISABLE the idle watchdog and rely only on the cron outer timeout —
that is exactly the 2026-08-16 incident configuration (a model call
hung 29 minutes inside a 900s-tick cron whose watchdog was disabled).

No custom watchdog architecture exists here. The native capability is
enabled at the gateway config level (operator step, post-merge):
set `models.providers.<zai>.timeoutSeconds` to comfortably exceed the
longest expected silent inference (single research JSON inference is
~6 minutes; 480s is the suggested value) while staying well under the
900s tick budget. This is a provider-level config change owned by the
OpenClaw operator, not trader code.

## Design: SQLite authority + one fixed Agent dispatcher

```text
repo / SQLite  = durable scheduler state + due/claim/idempotency authority
fixed recurring OpenClaw dispatcher job = Agent worker that consumes due T-2 work
```

- When a scan prepares candidates, every future T-2 directive (kickoff minus
  two hours) is persisted **durably as a `scheduled` row in `automation_runs`**
  before any research runs. A research Agent timeout can no longer lose the
  mandatory T-2 occurrence.
- One **fixed recurring dispatcher job** claims due work and runs the existing
  candidate-scoped `daily-run` research loop. It is configured **once** at the
  OpenClaw gateway level by the operator. No session — isolated or otherwise —
  ever creates, modifies, or deletes platform cron/one-shot tasks at runtime.
- T-2 execution safety is unchanged: research and preflight stay read-only;
  only `daily-auto-execute` may submit after all automatic gates pass.

## The dispatcher command

```bash
# One dispatcher tick: reconcile missed/expired work, then claim due work.
python trader.py t2-dispatch --now --json

# Read-only scheduler state (observability; no mutation).
python trader.py t2-dispatch --inspect --json
```

`--now` output is always canonical JSON:

```json
{
  "command": "t2-dispatch",
  "mode": "tick",
  "claimed": [
    {
      "run_id": "t2-…",
      "workflow_id": "wf-…",
      "market_id": "…",
      "scheduled_for": "…Z",
      "kickoff": "…Z",
      "lease_expires_at": "…Z",
      "claim_count": 1,
      "prompt": "Invoke $run-polymarket-daily for workflow … ",
      "command": "python trader.py daily-run --workflow wf-… --market … --source automation --read-only --hours 48 --json"
    }
  ],
  "missed": [],
  "reconciled": [],
  "remote_writes_allowed": false,
  "session_action": "continue",
  "continue_dispatch": true
}
```

The tick's `session_action` / `continue_dispatch` fields are the R4 loop
signal: `"continue"` iff this tick handed out claimable work. The
candidate-scoped `daily-run` (and `daily-auto-execute`) outputs carry the
same fields derived from the durable `automation_runs` row state — see
[the dispatcher consumption contract](#the-dispatcher-consumption-contract).

## State machine (durable `automation_runs` rows, kind = `t2`)

| Transition | Rule |
|---|---|
| persist → `scheduled` | scan prepares candidates; idempotent `INSERT OR IGNORE` keyed by (kind, workflow, market, scheduled_for); persisted when the usable window is open — future T-2 moments **and** already-due candidates first discovered after their T-2 moment (immediately claimable); only past kickoff − 60s is omitted (#53 `expired_no_trade` owns those). Issue #63 P1-1: candidates whose league is fused are **never persisted** — no row, no claim budget, no research burn; persisted rows carry their `competition` in the durable finding. The fuse set is derived live from the SINGLE authority — the review-cron-maintained AUTO_TUNING_RULES.md fuse table (`trader/fuse.py`, with 熔断到期 expiry semantics: fused through the end of the expiry day Beijing; auto-unfused after; future fuse edits observed on the next invocation) — never a static config mirror |
| fused after persist (#63 P1-1) | a league that fused AFTER the row was persisted is short-circuited terminally by reconcile **before any claim** — but ONLY for unowned `scheduled` rows: a `running` row under a live unexpired lease belongs to its worker and is never stolen (#55 ownership unchanged); an expired-lease running row re-arms via the existing #55 logic and the NEXT tick fuse-skips it. Legacy pre-#63 rows (no `competition` field) are classified via the workflow's scanned candidates manifest and backfilled in the same transaction; unclassifiable rows stay claimable (no silent veto). Terminal skip: `completed` + reason `league_no_trade_skip`, no claim consumed, no research run, no zombie row (idempotent). The claim query additionally filters fused rows in SQL so they never occupy a batch slot |
| `scheduled` → `running` | dispatcher tick claims a due row (now ≥ scheduled_for, now < kickoff − 60s) via atomic `UPDATE … WHERE status='scheduled'`; sets `claimed_at`, `lease_expires_at = now + 60 min`, `claim_count += 1`; **production claims one candidate per tick per lane** (`T2_DISPATCH_DEFAULT_BATCH = 1`). Issue #102 P0-A: claim order is `scheduled_for ASC, claim_count ASC, id ASC` — within one deadline slot, never-attempted siblings are served before a requeued retrying candidate (no head-of-line starvation). Issue #102 P0-C: the claim scans a bounded lookahead (`T2_CLAIM_LOOKAHEAD = 10`) and CASes rows one at a time, so a concurrent lane winning the head row only pushes this lane to the next untouched sibling, never a wasted empty tick. Explicit larger `--batch-size` is a diagnostics/manual opt-in only |
| lease expiry, failures left | reconcile re-arms the row to `scheduled` **and increments `failure_count`** (issue #102 P0-B: an expired lease / dead worker is a TRUE failure; bounded recovery by a later tick) |
| lease expiry, failures exhausted (3) | row fails closed as `missed` + `t2_recheck_missing` blocker diagnostic, reason `t2_failures_exhausted` |
| budget defer (cooperative) | issue #102 P0-B: `budget_deferred` requeue releases the lease and preserves `claim_count` **without touching `failure_count`** — legitimate budget defers can never exhaust a candidate (the #102 root cause). The same holds for checkpoint-capacity yields and cooperative session stops |
| never claimed in time | `scheduled` stays claimable for its **whole usable T-2 window** (until kickoff − 60s, aligned with #53 `expired_no_trade` terminality) → only past that real cutoff `missed` + blocker. The old flat 30-minute grace is retired: dispatcher lateness alone never terminally consumes still-usable work |
| retry-later workflow failure | a claimed occurrence whose workflow hits a #49 transient/retry-later failure (real `_is_retry_later_failure` classification) is re-queued to `scheduled` with the lease released, `claim_count` preserved (audit) and `failure_count += 1` (issue #102 P0-B: a real retry obligation) — a later tick reclaims it, bounded by the failure budget. Deterministic/integrity failures stay terminal `failed` |
| kickoff passed unexecuted | `missed` (window passed) → diagnostic resolves as `expired_without_execution` after `scheduled_for + 2 h` (existing semantics) |
| occurrence result | the running T-2 occurrence updates the same durable row (`completed`/`failed`/`missed`) exactly as before |
| session loop decision | R4: the processing outputs expose `session_action`/`continue_dispatch` derived from the durable row status (`completed`/`running` → continue; retry-later `scheduled`, `failed`, `missed` → stop the dispatcher session) — see the consumption contract below |

Constants: `T2_USABLE_WINDOW_SECONDS = 60` (kickoff − 60s usable cutoff,
issue #53 alignment), `T2_RUNNING_TIMEOUT_MINUTES = 60` (the claim lease
equals the running timeout), `T2_DISPATCH_MAX_CLAIMS = 3` (audit-only since issue #102 P0-B),
`T2_DISPATCH_MAX_FAILURES = 3` (the TRUE-failure exhaustion budget:
expired-lease/worker-crash recoveries and retry-later requeues increment
`failure_count`; cooperative budget defers never do), `T2_CLAIM_LOOKAHEAD = 10`,
`T2_WORKER_CONCURRENCY = 2` (production lanes, see below),
`T2_DISPATCH_DEFAULT_BATCH = 1` (production: the dispatcher claims **one
candidate at a time** — the Agent worker consumes claimed jobs sequentially
with no per-job start/ack mechanism, so a lease must protect only work
actually started; pre-claiming siblings would strand them leased-but-
never-worked until the kickoff−60s cutoff if the worker dies mid-job. An
explicit larger `--batch-size` stays available as a diagnostics/manual
opt-in and is never the production default). Recovery is bounded by the
failure budget — there is no infinite reclaim loop.
`T2_SCHEDULE_GRACE_MINUTES = 30` remains exported only as the retired
historical constant. `T2_SESSION_CONTINUE_STATUSES = {completed, running}`
lists the durable outcomes that keep a dispatcher session looping (R4 —
see the consumption contract below).

## Operator setup (post-merge, once)

The gateway dispatcher job is **not** created by this repository or by any
isolated session. After merging, the operator registers **TWO fixed recurring
OpenClaw cron jobs** (issue #102 P0-D: two dispatcher lanes,
`T2_WORKER_CONCURRENCY = 2`) with this exact spec (also mirrored in
`openclaw/cron/cron-manifest.yaml` and `openclaw/prompts/t2-dispatch.md`):

```yaml
name: "Polymarket T-2 dispatcher (lane A)"   # ... and lane B
schedule:
  kind: cron
  expr: "*/15 * * * *"     # every 15 minutes
  tz: Asia/Shanghai
sessionTarget: isolated     # correct and intentional: the tick is stateless
timeoutSeconds: 900
prompt_file: prompts/t2-dispatch.md
```

Lane safety (no new scheduler service, no dynamic one-shots): shared SQLite
is the single scheduling authority; each lane claims exactly ONE candidate
per tick via the BEGIN IMMEDIATE claim transaction with a bounded CAS
lookahead (`T2_CLAIM_LOOKAHEAD`), so two lanes can never double-claim one
candidate and a lost head-row race only moves the lane to the next
untouched sibling. Each lane's claim token (`run_id:claimed_at`) is
independent; a dead lane only affects the candidate it already claimed
(expired-lease recovery increments that row's `failure_count`, bounded by
`T2_DISPATCH_MAX_FAILURES`). No repository code registers the lanes —
registering/updating both gateway jobs is an operator-side deployment step,
exactly like the #55 dispatcher registration.

Issue #102 P1-B — cohort capacity diagnostics: every dispatcher tick
computes machine-readable per-cohort capacity views (returned as
`capacity` in the `t2-dispatch --now --json` output — one entry per
canonical cohort, i.e. per distinct `scheduled_for` deadline; different
same-day deadlines are never merged). Each view has fields
`due_cohort_size` (scheduled + live running rows — a candidate claimed
by another lane keeps its remaining heavy demand in the view),
`scheduled_cohort_size`, `running_cohort_size`, `cohort_scheduled_for`,
`remaining_window_seconds`, `remaining_dispatch_slots_per_worker`,
`worker_concurrency`, `estimated_remaining_heavy_steps` (conservative:
`research_t24` → 2 heavy steps, `research_t2` → 1, light/finalize → 0),
`capacity_slots`, `utilization`, `severity`. `remaining_dispatch_slots_per_worker`
follows the #63 heavy-start contract: a heavy start needs 720s research
floor + 120s finalize reserve (840s) of remaining window, and each further
900s tick budget buys one more slot — `0 if remaining < 840 else
1 + floor((remaining - 840) / 900)`, including the current tick's startable
slot. When `required/capacity ≥ 0.8` a `t2_capacity_pressure` **warning**
diagnostic opens; when `required > capacity` a `t2_capacity_overload`
**critical** diagnostic opens — both produced at tick start, while the
window is still remediable (never only after the fact as `window_passed`
outcomes), each scoped to its own cohort's `cohort_scheduled_for`. The
diagnostics resolve automatically once the pressure clears.

Prompt (consume due work only; never create scheduling state):

```text
Run one Polymarket T-2 dispatcher tick: cd to the primary
auto-polymarket-trader checkout, activate .venv, then run
`python trader.py t2-dispatch --now --json` (default batch size 1 — one
candidate per claim).
If exactly one job is claimed, process it fully first: follow the job's
prompt and run its exact `command` (the read-only candidate-scoped
daily-run loop), complete the T-2 research source ladder, rerun until
approve_trade / terminal no_trade / blocker, and — only for auto-enabled
directives that reached an exact approve_trade snapshot — run only
`python trader.py daily-auto-execute --workflow <id> --market <id> --json`.
Only after that job's final output says `session_action: "continue"`
(a clearly successful terminal durable outcome — completed, terminal
no-trade, or a clean submitted-and-synchronized approval-auto decision),
run `python trader.py t2-dispatch --now --json` again to claim the next
due candidate, and repeat while it still claims a job
(`continue_dispatch: true`) and the session's time budget allows.
If the output says `session_action: "stop"` — a retry-later requeue back
to scheduled, an investigate/blocker, a deterministic failed, a missed,
or any outcome that does not clearly reach a successful terminal durable
state — STOP this dispatcher session immediately and do NOT call
t2-dispatch again: leave SQLite authoritative so the next fixed
15-minute tick decides whether to reclaim (retry-later rows are requeued
with the lease released, so an immediate re-dispatch would otherwise
re-claim the same still-earliest row and burn the bounded claim budget
inside one session instead of spreading retries across ticks).
Never claim multiple sequential jobs up front: the lease protects started
work only, so if this session dies, untouched due siblings must stay
scheduled for the next 15-minute tick.
Never submit, cancel, replace, close, or reprice an order by any other path.
Never create, modify, or delete cron or one-shot tasks, and never pass
--batch-size > 1 in production (that flag is a diagnostics/manual opt-in).
Never decide the loop from error strings — only from the state-driven
session_action field.
If the very first `t2-dispatch` claims nothing (no `claimed`, no `missed`,
and no candidate processed earlier in this session), the session's final
response must be exactly `NO_REPLY` — the literal string itself, no
Markdown, backticks, punctuation, heading, explanation, or sentence like
"silent tick" — so the gateway structurally suppresses delivery
(`delivered=false`). This is the Agent final-response protocol, not CLI
stdout. The predicate must explicitly exclude `missed`:
`dispatch_due_t2_work()` derives `session_action` from `claimed` only, so a
missed-only tick also returns `continue_dispatch == false` — check all three
conditions, never `continue_dispatch` alone. If the session already
processed a candidate and a later `t2-dispatch` finds the queue empty,
that is not an empty tick: report the performed work normally. If jobs
were missed, report the missed run ids and their diagnostics, then stop
the session (missed is a stop signal and always gets a normal actionable
report, never `NO_REPLY`).
```

With ticks every 15 minutes, a due candidate is normally claimed within 15
minutes of its scheduled time. Dispatcher downtime of any length past the
30-minute mark no longer fails the candidate: the row stays claimable while
its usable T-2 window is open (until kickoff − 60s), so a restored
dispatcher still claims and runs the late-but-tradable recheck — the whole
point of a catch-up-capable durable scheduler. Only once the real usable
cutoff has passed does the row fail closed as `missed` with a
`t2_recheck_missing` blocker; the diagnostic tells the operator to run the
T-2 recheck manually before kickoff.

## T-24 catch-up goes through the sanctioned K3 producer (issue #121)

When a claimed candidate's T-2 tick returns `required_action=research_t24`,
the dispatcher session must NOT research the candidate itself and must NOT
write `research/<candidate>.json` directly — direct authoritative writes
are quarantined into `.routing-violations/` by the #112/#114 routing
validator, with no dispatcher session-id whitelist and no relaxed
schema/route/model-fallback provenance checks. The single sanctioned
catch-up channel is the deterministic single-candidate producer:

```text
python trader.py k3-dispatch --workflow <workflow-id> --candidate-key <key> --run-started-at-epoch $(date +%s) --json
```

(``$(date +%s)`` is the dispatcher command-entry wall clock — the #292
catch-up anchor. In single-candidate mode the budget window is anchored
at THIS dispatch invocation, not the workflow-creation epoch, so a
catch-up delegation hours after run start still gets its own full 1800s
window. Batch mode (#116) semantics are unchanged.)
```

It binds workflow/manifest-run + candidate_key and routes through the SAME
`delegate_t24_candidate()` envelope → specialist staging → validation →
atomic promote lifecycle as the batch dispatch — no second write channel.
After a successful promote the session reruns the original candidate-scoped
`daily-run` command from the claimed directive (NOT k3-dispatch) so
`finalize_t24` covers the digest and the ladder
continues. On producer failure, timeout, or insufficient budget the
candidate stays pending for the next occurrence (durable checkpoint); the
session reports the blocker and never fabricates research success. This is
a code-path guarantee, not a prompt-level promise: the producer is the only
path that can promote a T-24 artifact.

## The dispatcher consumption contract (issue #55 R4)

The R3 one-at-a-time contract keeps a claimed job's lease protecting only
started work, and the dispatcher session loops
`claim 1 → process → re-invoke` until the tick claims nothing. The R4 rule
governs **when that loop may re-invoke `t2-dispatch` at all**:

- Issue #63 P1-2 tightens the candidate-scoped signal the Agent consumes
  from the processed `daily-run` payload: **every terminal outcome of the
  CURRENT candidate — including a successful terminal `completed`
  (no_trade / approve_trade report) — stops the session** with an explicit
  machine-readable `session_reason`. Only a candidate whose own durable row
  is still `running` (mid research-ladder) continues the daily-run lineage;
  the Agent never reruns a finished candidate through the batch-level
  `wait_t2` view while siblings are still pending. Any due sibling is owned
  by the next fixed 15-minute tick (batch-size=1 / lease / retry semantics
  unchanged).
- Before #63, a successful terminal allowed the same session to chain the
  sibling immediately; that chaining is retired: it coupled session length
  to sibling count and burned tick budget rerunning terminal candidates
  (the 2026-08-16 17:00 K-league tick lost its whole slot to exactly this).
- Any other outcome — a #49 retry-later failure that requeues the row to
  `scheduled` (lease released, `claim_count` preserved), an
  `investigate`/blocker, a deterministic `failed`, a fail-closed
  `missed`, a manual-review/declined auto decision, or anything that does
  not clearly reach a successful terminal durable state — **stops this
  dispatcher session**: the Agent must not call `t2-dispatch` again and
  leaves SQLite authoritative, so the next fixed 15-minute tick decides
  whether to reclaim. Deterministic `failed`/`missed` stop conservatively
  too: a later tick simply moves on to the next sibling because those
  rows are no longer claimable.
- The decision is **machine-readable and state-driven**, never parsed from
  error strings. Every consuming JSON payload carries the pair
  `session_action: "continue" | "stop"` / `continue_dispatch: boolean`:

| Output | Derivation | `continue` iff |
|---|---|---|
| `t2-dispatch --now` | this tick's claim result | the tick claimed at least one job |
| candidate-scoped `daily-run` (`--source automation --market …`) | durable `automation_runs` row status after the occurrence was recorded | row is `completed`, or `running` (research ladder still in progress — keep processing this candidate) |
| `daily-auto-execute` | approval-auto decision + post-submit sync | order submitted and post-submit sync verified |

Why the stop rule exists: R2's retry-later requeue puts the same durable
row back to `scheduled` immediately, so inside one session an
unconditional "re-invoke after terminal" loop would re-claim the
still-earliest row over and over (`claim_count` 1 → 2 → 3) and exhaust the
bounded recovery budget in minutes, instead of spreading attempts across
15-minute scheduler occurrences as #49/#55 require. With the R4 signal the
retryable row waits for the next tick; R2's requeue/reclaim semantics and
R3's one-at-a-time lease semantics are unchanged.

## What was retired

- `BASE_AUTOMATION_PROMPT` no longer instructs base agents to "materialize
  exactly one idempotent local one-shot Scheduled task"; it states that all
  future T-2 directives are durable SQLite work consumed by the fixed
  dispatcher, and forbids touching platform scheduling state.
- The Codex-era "inspect existing Scheduled tasks / rrule verbatim /
  FREQ=DAILY;COUNT=1" contract in the skill automation reference was replaced
  by the durable dispatcher contract (see
  `.agents/skills/run-polymarket-daily/references/automation.md`).
- `openclaw/prompts/scan-12h.md` no longer asks scan sessions to `cron add`
  one-shots; the scan only verifies durable rows via `t2-dispatch --inspect`.
  Since issue #54 it additionally consumes the bounded-batch contract: one
  occurrence researches only `scan_batch.batch_keys` (≤8), checkpoints per
  research file, and reports machine-readable progress instead of attempting
  the whole manifest in one session.

See `docs/scheduling.md` for the twelve-hour base cycle and general unattended
operation.
