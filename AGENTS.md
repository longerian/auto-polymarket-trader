# Operating Rules

This repository is an OpenClaw-orchestrated Polymarket football workflow
(previously Codex-operated; the Windows + Codex path is legacy — see README
"Supported platforms"). The default path is research, preview, manual
approval, and strict preflight. Live execution is never automatic unless the
config is explicitly changed to auto mode and the operator has already
validated the exact wallet, geography, and risk state.

## Implementation ownership and review gate

Every requirement and PR follows one project-wide workflow:

1. The Codex/primary coordinating agent owns the implementation plan, the
   module/safety boundaries, the acceptance criteria, and the review decision.
2. Claude Code, using the operator-configured model, performs the concrete
   file/code implementation strictly within the approved plan.
3. Codex reviews the resulting diff and validation evidence. If changes are
   required, Codex sends concrete findings back to Claude Code; Claude Code
   implements the revisions.
4. Repeat until Codex explicitly records review PASS. The implementer must
   not self-approve.
5. Merge only after Codex review PASS, required local validation, and the
   required CI checks are green.

Emergency safety fixes follow the same ownership/review chain, unless
immediate containment requires a non-code operational action already
authorized by existing rules.

## Local dashboard remains read-only

For `打开运营面板` and equivalent requests, health-check the loopback dashboard,
start `python trader.py dashboard --host 127.0.0.1 --port 8765` as a hidden
background process when absent, open it in the in-app browser, and report the
`/api/meta` data timestamp. Never ask the user to type the command. Never bind to
a non-loopback host, load trading credentials, add mutation routes, or treat the
dashboard as trade approval.

## Frontend follows DESIGN.md

All frontend work (dashboard pages, styles, components, and any future web UI)
must follow the design system documented in `DESIGN.md`: the warm-cream neutral
palette, the single `#e60023` accent reserved for primary actions, the active
navigation indicator, and the brand mark, the 16px/32px/pill radius vocabulary,
flat surfaces without decorative shadows, and the documented typography
hierarchy. Project-specific extensions (status semantics, data monospace) are
listed in the "项目应用约定（本地扩展）" section of `DESIGN.md`. Do not introduce
new accent colors, radius values, shadows, or external assets (web fonts, CDNs,
images) without updating `DESIGN.md` first.

## Supported competitions and 90-minute market only

Only football 90-minute win/draw/loss markets are in scope. Supported
competitions are the European major leagues, UEFA competitions, FIFA World Cup
style tags, and explicitly configured trial leagues such as K League 1 in
`config.toml`. Extra time, penalties, player props, totals, corners, cards,
scorers, and other derivative markets are out of scope.

## T-24 workflow: scan -> research -> calculate -> preview

Run `python trader.py scan --hours 24`, gather agent research for each eligible
market, save a research JSON file, then run `python trader.py calculate
--research path/to/research.json`. Treat the result as a preview, not permission
to trade.

Prefer the auditable daily workflow for normal operation:

```text
python trader.py daily-prepare --hours 48
the research agent (OpenClaw by default) writes runs/<RUN_ID>/research/*.json
  (EXCEPTION: when a task is delegated to the polymarket-specialist
  under the k3_specialists contract, the specialist writes ONLY the
  envelope's exact staging output_path — runs/<RUN_ID>/research/.staging/<candidate-key>.json
  — and the deterministic dispatcher validates and promotes it to the
  authoritative path. Generic authoritative-path write instructions
  never apply to a delegated specialist task.)
python trader.py daily-finalize --run RUN_ID
```

Prepare is public-only. Finalize is read-only and builds the live bounded-loss
directional candidate only. If it is blocked, do not fall back to the inactive
legacy coverage strategy or another risk mode. Execution remains a separate manual
command.

## Strategy definitions are immutable and shadow cannot execute

Treat risk mode and strategy version as separate dimensions. Every generated
candidate must reference a registered strategy key/version and persist its
payload schema, parameter snapshot, creation lifecycle, market snapshot, and
code revision. Changing a decision parameter or rule requires a new semantic
version; never rewrite definition metadata or historical candidate payloads.

Daily workflows may generate `live` and `shadow` versions together. Only a
candidate created from a currently live definition may be recommended or
executed. Draft, paper, shadow, retired, unsupported-schema, and legacy rows
without a complete version snapshot must fail closed with
`strategy definition is not live` or the corresponding schema blocker. Promoting a definition never
makes an older shadow-created candidate executable; generate a fresh candidate.

## Required evidence and contrary review

Research must include evidence links and a non-empty `contrary_case`. Under the
retired 1.0.0 gate, low confidence or any full-ranking disagreement stops
generation. Under live `football_1x2_bounded_loss/1.1.1` (version truth:
`config.toml` / `python trader.py strategy-versions`; 1.1.1 is the version
at the time of writing), low confidence and
non-material information gaps are soft `limitations`: they may proceed only
after the source ladder was genuinely completed, the configured independent
source minimum is met, the first-ranked result matches the market leader, and
the market-strength thresholds pass. Unclear rules, stale or missing prices,
material contradictory evidence, and every `veto_reasons` item remain hard
blockers. "No trade" is always acceptable.

Research must start in the competition's primary local language and follow the
candidate-specific source plan in the generated research brief. Check the
official competition and both clubs before reliable local reporting and
aggregators. A single prediction site is never enough for medium/high confidence.
If an automation run cannot complete the source ladder, leave that candidate
unfinished for the next run instead of writing a shallow artifact just to close
the batch. At T-24, unavailable confirmed lineups are not by themselves a veto;
use current availability and reliable expected lineups, and derive non-material
travel/weather checks from schedules, venues, and forecasts.

For Liga MX (`mex`), research in Spanish and explicitly check official Liga MX
disciplinary/fixture information plus both clubs' Spanish official squad,
medical/team-news, press-conference, and match pages before secondary sources.

## Research producer is interchangeable

Research JSON may be produced by OpenClaw (current default), by Kimi CLI through
`scripts/kimi_research.py` (headless; YOLO mode for unattended file writes), or
by any manual AI session. The producer is interchangeable; the schema, evidence,
veto, and contrary-case requirements are not. Approval phrases and execution
gates are unchanged regardless of who wrote the research.

## Research JSON contract: ranking, confidence, consistency, veto, evidence

Research JSON must contain a complete ranking of `home`, `draw`, and `away`, a
confidence level, market-consistency judgment, hard veto reasons, soft
limitations, evidence items, and a short summary. For 1.1.1,
`market_consistency` compares the first-ranked result with the market leader;
the relative order of the other two outcomes is not a blocker. The live
strategy buys only that market-leading first-ranked YES result; it does not
invent new probabilities. The fee-inclusive order cost is the actual maximum
loss and the rest of the wallet cash remains reusable.

## T-2 workflow: cancel/expire -> refresh -> revalidate -> preview

Before kickoff, cancel stale orders if needed, refresh market data, revalidate
90-minute rules and prices, and show a fresh preview. Do not chase prices.

## Manual confirmation and automatic-mode boundary

Manual mode requires `python trader.py execute --strategy STRATEGY_ID --approve`.
Auto mode is a separate operational choice and still must pass preflight,
geoblock, balance, allowance, stale-data, tick-size, idempotency, and risk gates.
The pilot automatic policy may submit only a single-outcome BUY produced by the
currently live bounded-loss strategy. Fee-inclusive maximum loss must be at or
below both 1% of current equity and 8 USDC. A trade above that automatic limit
but at or below both 2% and 16 USDC requires manual approval; anything larger is
rejected. Automatic daily and unresolved-risk additions are each capped at the
lower of 3% of equity or 24 USDC, with a per-UTC-day automatic order cap (3 in
live mode; the current paper-mode config relaxes it — see
`[auto_trading] max_orders_per_day` in `config.toml`). These automatic caps are
stricter than the account-wide 5% daily hard stop.
Run `python trader.py preflight-live` before the first live order in a session;
it is read-only and does not replace the strategy-specific `execute` gates.
Run `python trader.py preflight-strategy --strategy STRATEGY_ID` for the exact
read-only order preview. A target size below the exchange minimum is `NO TRADE`;
never round the risk budget upward to make an order eligible. Read the live
minimum for the exact selected strategy token, interpret it as contract shares,
and fail closed when it is missing or non-positive. Do not switch strategy mode
or token merely to satisfy the minimum.

## Scheduled research remains read-only; automatic submission is narrowly bounded

The OpenClaw cron prompts (repository reference copies under
`openclaw/prompts/`; the deployed gateway runtime is the authoritative
source — see docs/scheduling.md) are the normal automation entry; the legacy
Codex skill `$run-polymarket-daily` drove the same CLI conversationally. The
base scan occurrence currently runs at 08:00 and 20:00 Asia/Shanghai
(every 12 hours; restored 2026-08-20 and kept aligned with the gateway job
— the engine's internal 6-hour slot model is a known tracked drift, see
docs/scheduling.md); T-2 work is durable SQLite rows claimed by the fixed
recurring
dispatcher (every 15 minutes, issue #55) — **no per-match one-shot cron tasks
are created anymore**. The base occurrence and every T-24/T-2
research/preflight phase must invoke
`daily-run --source automation --read-only --hours 48 --json`, persist a
base/T-2 automation occurrence, and keep `remote_writes_allowed` false.

Only a future T-2 directive generated while both `[trading].mode = "auto"` and
`[auto_trading].enabled = true` may invoke the dedicated
`daily-auto-execute --workflow WORKFLOW --market MARKET --json` command after an
exact approval snapshot exists. That command is the sole scheduled mutation
exception: it re-prepares the immutable snapshot, applies the pilot automatic
caps, and reuses every normal execution/preflight gate. Never invoke generic
`execute`, `daily-approve`, cancel, replace, close, reprice, chase, top up, or
retry from automation. A submission error, unknown result, or post-submit sync
failure opens `auto_execution_halted` and blocks all later automatic attempts
until an operator diagnoses and explicitly resolves it. Existing manual T-2
tasks do not become automatic when config changes; only newly emitted directives
carry the automatic command.

The production recurring jobs are active only in the integrated primary
checkout. A worktree dry run is manual, fake/read-only, and its local scheduling
artifact must be archived afterward. Production requires the computer on and
the OpenClaw gateway running (legacy: Codex desktop). Findings are announced
to the configured delivery channel; pause/resume is managed at the OpenClaw
gateway (legacy: Codex Scheduled tasks) and never grants trade approval.

The per-match one-shot materialization flow (date-anchored `rrule` handling) is
retired with issue #55: the fixed dispatcher claims durable T-2 rows instead,
and a T-2 occurrence must still continue in the same turn after preparation:
when `required_action` is `research_t2`, complete the scoped local-language
research artifact and rerun the exact command until it reaches an approval
snapshot, terminal no-trade result, or blocker. It must not stop at the
template. For T-24 automation, complete the bounded `scan_batch` surfaced by
`daily-run --source automation --json` (at most `SCAN_RESEARCH_BATCH_LIMIT = 8`
unfinished candidates, deterministic deadline-aware order; see
`docs/automation.md`) before attempting lower-priority work.

Only `批准当前策略` or `approve the current strategy` may approve the one exact
snapshot shown in an interactive task. Ordinary acknowledgements do not count,
and any material snapshot change requires fresh approval.

## Never fabricate probabilities, use Kelly, log secrets, or bypass preflight

Do not fabricate probabilities, reintroduce Kelly sizing, log private keys,
tokens, API secrets, or passphrases, bypass geography checks, bypass manual
approval, skip stale-data checks, or submit an order after preflight rejection.

## No trade is a valid outcome

If evidence is weak, rules are unclear, markets are stale, prices move away, or
budget is insufficient, stop. A skipped trade is a good result when the setup is
not clean.

## Emergency: python trader.py cancel-all

Use `python trader.py cancel-all` to request cancellation of open remote orders,
then run `python trader.py sync` and inspect the report.

## Live runtime DB is untouchable during tests and development (issue #119)

Never move, rename, delete, or replace `data/` or `data/trader.db` to
"isolated" a test run. Tests must isolate via `tmp_path` or the
`AUTO_POLYMARKET_DB_PATH` environment override (the pytest conftest autouse
fixture already sets it per-test, and subprocesses inherit it). A fail-closed
guard in `Storage.open` refuses the live DB in test mode. When developing in a
live checkout, prefer a separate git worktree for the full test suite; never
relocate the live `data/` directory.
