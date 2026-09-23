# auto-polymarket-trader

Lightweight Polymarket football 90-minute win/draw/loss trading system. The
current production path is **Linux + OpenClaw** orchestrating a deterministic
Python engine that owns storage, preflight, sizing caps, reporting, and the
optional live SDK boundary. The earlier **Windows + Codex** deployment is kept
as a legacy/alternate path. The research producer is interchangeable
(OpenClaw today; Codex, Kimi CLI, or any web-capable assistant also work),
but the deterministic Python safety gates are authoritative no matter who
writes the research JSON.

## Supported platforms

| Path | Status | Scheduler | Research driver | Shell |
|---|---|---|---|---|
| Linux + OpenClaw | **current default** | OpenClaw cron (gateway runtime; see [docs/scheduling.md](docs/scheduling.md)) | OpenClaw web_search + Tavily | Bash |
| Windows + Codex | legacy / alternate | `scripts/daily-cycle.ps1` + Task Scheduler | Codex Automation / Kimi CLI | PowerShell |

Both paths share the same Python engine, SQLite database schema, strategy
definitions, and research JSON contract. Operator documentation in this repo
describes the OpenClaw path as primary; Windows/Codex material is retained
for history and alternate deployments.

## Setup

### Linux (Ubuntu + OpenClaw)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

The default config is `config.toml`; SQLite data is stored in `data/trader.db`;
reports are written to `reports/`.

### Windows (legacy alternate, Codex era)

```powershell
python -m pip install -e ".[dev]"
```

## Local read-only operations dashboard

Start the dashboard for operator diagnostics:

```bash
python trader.py dashboard --host 127.0.0.1 --port 8765
```

(Historical note: on the legacy Windows + Codex path, asking Codex
`打开运营面板` health-checked this server, started it as a hidden background
process when absent, opened `http://127.0.0.1:8765/` in the in-app browser,
and reported the dashboard data timestamp, so the operator never typed a
command.)

The server accepts only the loopback host, reads the existing SQLite database in
read-only mode, and exposes only GET routes. It has no approval, order, cancel,
or other remote-mutation control and does not load trading credentials.

The dashboard UI follows the design system in `DESIGN.md` (warm-cream palette,
single `#e60023` accent, 16px/32px/pill radii, no external assets). Any change
to the dashboard's styles, components, or pages must stay within that system —
see `AGENTS.md` for the frontend governance rule.

## Strategy versions and shadow evaluation

The live strategy is the market-consensus bounded-loss directional strategy
(authoritative definition: `config.toml` — at the time of writing
`football_1x2_bounded_loss/1.1.1`; check the config or
`python trader.py strategy-versions` for the current truth). The market
supplies the direction, the research agent looks for material contrary
evidence, and the engine buys only the market-leading YES token when the
research's first-ranked result agrees. Account-level caps limit the entire
fee-inclusive order cost. The remaining cash stays in the wallet and can
support other matches; it is not locked.

The configuration selects the bounded-loss key as the only active trading
strategy (snapshot of `config.toml` at the time of writing — the file itself
is authoritative):

```toml
[trading]
active_strategy_key = "football_1x2_bounded_loss"

[[strategies]]
key = "football_1x2_bounded_loss"
version = "1.1.1"
lifecycle = "live"
payload_schema_version = 2
parameters = { max_loss_fraction = "0.20", minimum_top_probability = "0.42", minimum_top_gap = "0.10", strong_top_probability = "0.55", strong_top_gap = "0.15", standard_risk_multiplier = "0.50", strong_risk_multiplier = "1.00", minimum_evidence_sources = "2" }
```

The retired 1.0.0 definition required high/medium confidence and an exact
three-way ranking match. Version 1.1.1 distinguishes hard `veto_reasons` from
soft `limitations`, requires at least two independent evidence URLs, and only
requires the researched first result to match the market leader. A standard
signal (normalized leader at least 42% and at least 10 percentage points ahead)
uses half of the per-match risk budget. A strong signal (at least 55% and 15
points ahead) uses the full risk budget. Anything weaker is `NO TRADE`.

The historical `football_1x2_coverage/1.0.0` definition remains registered
with its immutable original lifecycle metadata so existing strategies can be
decoded and settled. The active-key gate prevents it from being newly generated,
recommended, or executed.

To compare a changed parameter without risking funds, add a second definition
with a new version and `lifecycle = "shadow"`. Daily finalization generates the
live and shadow versions from the same market and research context. Shadow
candidates are saved and evaluated after settlement, but cannot be executed or
recommended. Exact preflight reports `strategy definition is not live`.

Changing selection, coverage, limit-price, evidence gates, or sizing parameters requires a new
minor strategy version. Do not edit parameters under an existing version.
Promoting a tested shadow version to live is **not** done by hand-editing
`config.toml`: since issue #42, promotion follows the human-governed
protocol — collect paired live-vs-shadow evidence, pass the read-only
Promotion Gate, and apply the explicit human decision
(`PROMOTE` / `KEEP_SHADOW` / `RETIRE`) with `scripts/apply_promotion.py`.
See [docs/evolution/README.md](docs/evolution/README.md),
[docs/evolution/self-evolution-runbook.md](docs/evolution/self-evolution-runbook.md),
and [docs/promotion-guide.md](docs/promotion-guide.md). Candidates created
while a definition was shadow remain non-executable after promotion;
generate a fresh live candidate instead.

On startup, SQLite applies additive migrations and backfills legacy strategies
as `football_1x2_coverage/1.0.0` with a `legacy-import` code revision. Existing
orders, fills, settlements, and performance rows are not deleted or rebuilt.
Keep a backup of `data/trader.db` before deploying a new application schema.

## Strategy self-evolution (default-off)

A governed self-evolution loop — evidence review → falsifiable proposal →
shadow materialization → paired live-vs-shadow evaluation → read-only
Promotion Gate → explicit human `PROMOTE` / `KEEP_SHADOW` / `RETIRE` — is
implemented and **default-off**; enabling it is an explicit operator step.
Start at [docs/evolution/README.md](docs/evolution/README.md); the operating
procedure is
[docs/evolution/self-evolution-runbook.md](docs/evolution/self-evolution-runbook.md)
and the human decision semantics are in
[docs/promotion-guide.md](docs/promotion-guide.md).

## Public dry run

```bash
python trader.py --help
python trader.py scan --hours 24
python trader.py diagnose-leagues --days 30
```

Scanning uses public Polymarket data only. It must not require wallet secrets or
initialize the live gateway.

The competition set is configured in `config.toml` (`[competitions] codes`;
currently the European major leagues plus trial leagues such as MLS (`mls`),
Liga MX (`mex`), Brazil Serie A (`bra`), and K League 1 (`kor`)). Trial
competitions pass through the same strict 90-minute three-way market and
verified-rules filters; no totals, handicaps, props, or season-winner markets
are admitted.

`diagnose-leagues` shows, for every configured competition, whether discovery is
using a Gamma sport tag or a series slug, how many public events were returned,
how many qualified as 90-minute three-way markets, and the most common rejection
reasons.

## Daily decision workflow

### Entry points and lightweight automation

Normal operation does not require memorizing commands: the deployed OpenClaw
cron jobs drive this cycle unattended (see
[docs/scheduling.md](docs/scheduling.md)). On the legacy Windows + Codex path,
a conversational request drove the same deterministic CLI, for example:

- `运行今天的足球交易流程，只做只读研究和预检`
- `扫描未来 48 小时的五大联赛和世界杯 90 分钟胜平负盘口`
- `继续当前流程，并告诉我下一步需要什么`
- `比较这场比赛的保守、平衡和激进策略，不要交易`
- `同步余额、持仓、订单和结算，然后显示诊断`

The OpenClaw cron prompts (repository reference copies under
`openclaw/prompts/`; the gateway runtime is authoritative) and the legacy
Codex skill `$run-polymarket-daily` both drive the deterministic JSON CLI
behind this workflow. Research and scheduled runs may read remote data and
write SQLite, reports, diagnostics, and run artifacts locally. The base
scan task and all research/preflight phases stay read-only. A future
auto-enabled
T-2 task may submit one new order only through the dedicated
`daily-auto-execute` guard; automation can never cancel, replace,
close, reprice, chase, top up, or retry an order.

The base scan task currently runs at 08:00 and 20:00 Asia/Shanghai (every
12 hours; restored 2026-08-20 and kept aligned with the gateway job — the
engine's internal 6-hour slot model is a known tracked drift, see
[docs/scheduling.md](docs/scheduling.md)). An accepted T-24 candidate
produces exactly one event-specific
recheck for kickoff minus two hours. Every future T-2 directive is persisted
as durable scheduled work in project SQLite the moment the scan prepares its
manifest, and one fixed recurring dispatcher job (every 15 minutes, see
`docs/automation.md`) claims and runs due T-2 work via `python trader.py
t2-dispatch --now --json`; no session ever creates per-match one-shot cron
tasks. Existing tasks preserve the mode embedded in their prompt; enabling
auto mode affects only future T-2 directives. Missed or expired T-2 work
surfaces as `t2_recheck_missing` diagnostics; unchanged healthy cycles do not
need a noisy alert. The computer must stay powered on, the OpenClaw gateway
must be running, and the project directory must remain available.

The production recurring task is bound to the primary checkout so interactive
and scheduled runs share `data/trader.db` and `runs/`. Pause or resume it from
the OpenClaw gateway configuration. Pausing automation does not alter
existing orders or authorize any remote action.

In manual mode, if a strategy reaches the live gate, the driving agent
displays its exact snapshot and waits in an interactive task. Only the exact
phrase `批准当前策略` or `approve the current strategy` authorizes that single
unchanged snapshot. `继续`, `可以`, `确认`, and ordinary conversation never
authorize a trade. Any price, size, fee, account, research, market, or
preflight change invalidates the approval and requires a new displayed
snapshot.

In the bounded automatic pilot, fee-inclusive maximum loss must be at or below
the lower of 1% of current equity or 8 USDC. Between that limit and the lower of
2% or 16 USDC requires manual approval; larger candidates are rejected.
Automatic daily additions and unresolved-risk additions are each capped at the
lower of 3% or 24 USDC, with a per-UTC-day automatic order cap
(`[auto_trading] max_orders_per_day`: 3 in live mode; the current paper-mode
config relaxes it — see `config.toml`).
Any submission exception or post-submit sync failure opens a global automatic
halt; no automatic retry is attempted.

Prepare the next 48 hours of eligible matches using public data only:

```bash
python trader.py daily-prepare --hours 48
```

The command creates `runs/<RUN_ID>/` containing:

- `candidates.json`: complete machine-readable matches and quotes;
- `candidates.md`: Beijing-time operator table;
- `research-brief.md`: the exact research-agent instructions;
- `research/`: one `<candidate-key>.json` file per researched match.

Have the research agent (OpenClaw by default; the alternates below also work)
read those artifacts, research a useful subset with web access, and save the
research JSON files. No Tavily, Brave Search, or model API key is required for
this operator-triggered workflow. Research must include source evidence and a
non-empty `contrary_case`; the program never asks the agent to invent a
replacement probability.

Then generate the account-aware read-only comparison:

```bash
python trader.py daily-finalize --run RUN_ID
```

The result is written to `strategy-plan.json` and `strategy-plan.md`. The live
bounded-loss strategy is shown as the sole recommendation candidate. If it is
blocked, the match is `NO TRADE`; the workflow never falls back to a legacy
coverage mode. Finalize may read the account and market but never submits or
cancels an order. A real order remains a separate explicit command:

```bash
python trader.py execute --strategy STRATEGY_ID --approve
```

## Research producers (agent-agnostic contract)

The pipeline is agent-agnostic: the only contract between research and trading
is a schema-valid `research/<candidate-key>.json`. OpenClaw is the current
default producer; any assistant that can browse the web and write that file
works just as well (Kimi CLI, a manual AI session, or the legacy Codex
Automation). The deterministic gates (finalize, preflight, approval,
execution) do not change, no matter who wrote the research.

### Automated: OpenClaw as the research worker

On Linux + OpenClaw deployments, the research step can be fully automated
using OpenClaw's built-in search tools (Brave Search via `web_search`, Tavily
via the tavily skill, and `web_fetch` for article extraction):

```bash
# Between daily-prepare and daily-finalize:
python scripts/openclaw_research.py --run RUN_ID
python scripts/openclaw_research.py --run RUN_ID --t2   # T-2 recheck pass
```

The adapter renders the research prompt with OpenClaw-specific instructions.
OpenClaw then uses `web_search`, `web_fetch`, and the Tavily skill to conduct
research per the candidate brief, and writes each result as
`runs/<RUN_ID>/research/<candidate-key>.json`. Validate after completion:

```bash
python scripts/openclaw_research.py --run RUN_ID --validate-only
```

For fully unattended operation, an OpenClaw cron job can orchestrate the
entire cycle: daily-run → research → finalize → sync/settle. See
[docs/scheduling.md](docs/scheduling.md) for the OpenClaw cron configuration.

### Automated: Kimi CLI as the research worker

With [Kimi CLI](https://github.com/MoonshotAI/kimi-cli) installed and logged
in, run the wrapper between `daily-prepare` and `daily-finalize`:

```bash
python scripts/kimi_research.py --run RUN_ID
python scripts/kimi_research.py --run RUN_ID --t2   # T-2 recheck pass
```

The wrapper renders `scripts/research-agent-prompt.md`, invokes
`kimi -p "<prompt>"` headless in the project root, and then validates every
research file that appeared against the strict schema. It does no research
itself — match analysis, web searching, and source judgement all come from
the agent's own web search and reasoning. Missing or invalid files fail
closed: the candidate stays `awaiting_research` and therefore NO TRADE.

Be clear about the ceiling: Kimi CLI is a general agent with web search,
**not** the Kimi app's Deep Research (Kimi-Researcher) pipeline, which is
app/web-only and has no API. For the narrow per-match fact-finding this
workflow needs (form, injuries, lineups, late news), CLI search is usually
sufficient. For high-stakes matches where you want the full Deep Research
report grade, use the manual path below with the app.

For unattended operation the agent needs its auto-approval mode for file
writes (Kimi CLI YOLO mode); pass it through explicitly:

```bash
python scripts/kimi_research.py --run RUN_ID --agent-arg=--yolo
```

Use `--dry-run` to inspect the exact prompt before invoking the agent. Any
agent CLI with a `-p "<prompt>"` headless mode can be substituted via
`--agent`.

### Engine choice: `--engine agent` vs `--engine gpt-researcher`

The default `agent` engine asks the CLI to do the web research itself — free
beyond the agent subscription and good for narrow fact checks. The optional
`gpt-researcher` engine puts a real deep-research pipeline in front
([GPT Researcher](https://github.com/assafelovic/gpt-researcher), pip
installable):

```bash
pip install gpt-researcher
python scripts/kimi_research.py --run RUN_ID --engine gpt-researcher
```

Stage one runs GPT Researcher per candidate and writes
`runs/<RUN_ID>/reports/<candidate-key>.md`; stage two asks the agent CLI to
convert each report into the strict research JSON using
`scripts/research-convert-prompt.md` — it may only use claims and URLs from
the report. Engine failures skip that candidate fail-closed, and if no report
exists the agent is never invoked.

LLM and search access are configured through environment variables (see
`.env.example`). To bill LLM usage against a Kimi membership instead of
per-token platform billing, point `OPENAI_BASE_URL` at the OpenAI-compatible
Kimi Code endpoint (`https://api.kimi.com/coding/v1`, key from the Kimi Code
Console, e.g. `SMART_LLM=openai:k3`). Two caveats: that endpoint is intended
for third-party development tools, and it has **no embeddings API** — GPT
Researcher needs embeddings for context compression, so configure `EMBEDDING`
against a separate provider (for example a local Ollama embedding model).

### Manual: any AI chat (including the app's Deep Research)

1. Run `python trader.py daily-prepare --hours 48`.
2. Give `runs/<RUN_ID>/candidates.json` and `research-brief.md` to any AI
   with web access — for the highest report grade, start a Deep Research
   session in the Kimi app — and ask it to research the candidates
   following the brief.
3. Save each result as `runs/<RUN_ID>/research/<candidate-key>.json`;
   `docs/research-template.json` is a blank copy of the contract.
4. Continue with `daily-finalize` as usual.

## T-2 recheck and guarded execution

The T-24 plan is research input, not the final batch-execution artifact. When a
saved match enters the final two-hour window, refresh public books and create a
late-news research pass:

```bash
python trader.py daily-recheck-prepare --run RUN_ID --hours-before 2
```

This public-only command writes `t2-candidates.json`,
`t2-research-brief.md`, and templates under `research-t2/`. Have the research
agent check late injuries, lineups, weather, travel, and material news, then
save each final result as `research-t2/<candidate-key>.json`.

Build the fresh account-aware T-2 plan:

```bash
python trader.py daily-recheck-finalize --run RUN_ID
```

It writes `t2-strategy-plan.json` and `t2-strategy-plan.md`, rebuilds the live
bounded-loss candidate from fresh books, and recommends it only when READY. An
older open project order blocks the new recommendation; the program never
cancels it automatically.

Only the finalized T-2 plan can be batch executed:

```bash
python trader.py daily-execute --run RUN_ID --approve
```

`daily-execute` can spend real funds when live credentials are configured. It
re-runs the full live preflight immediately before every strategy, rejects the
plan from 60 seconds before kickoff, submits sequentially, and stops on the
first failure. Progress is saved to `t2-execution-result.json`. In manual mode,
`--approve` is mandatory. Auto mode still requires this command to be invoked
explicitly; it does not install a scheduler or background trader.

## Research JSON example

```json
{
  "market_id": "m1",
  "researched_at": "2026-07-13T12:00:00Z",
  "ranking": ["home", "draw", "away"],
  "confidence": "high",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "Home side has the stronger recent scoring profile.",
      "source_url": "https://example.com/match-preview",
      "source_name": "Example Match Preview",
      "published_at": "2026-07-13T08:30:00Z",
      "supports": "home",
      "reliability_note": "Independent pre-match preview."
    },
    {
      "claim": "The away side has a shorter recovery window.",
      "source_url": "https://example.org/official-schedule",
      "source_name": "Example Competition",
      "published_at": "2026-07-13T09:00:00Z",
      "supports": "home",
      "reliability_note": "Official schedule used for rest comparison."
    }
  ],
  "veto_reasons": [],
  "limitations": [],
  "contrary_case": "The away side's transition threat could punish the favorite.",
  "summary": "Assessment supports the current market leader."
}
```

Then preview strategies:

```bash
python trader.py calculate --research path/to/research.json
```

The system stores one bounded-loss directional candidate when the research is
tradeable. It does not use Kelly sizing. The fee-inclusive order cost is the
actual maximum loss; per-match, daily, and unresolved-account caps control the
portfolio exposure.

## Manual execution gate

Manual approval is the engine default. Executing a strategy requires
explicit approval:

```bash
python trader.py execute --strategy STRATEGY_ID --approve
```

Without `--approve`, the command exits with code `2`. A deployment may set
`[trading] mode = "auto"` in `config.toml` (see "Auto-mode pilot" below) —
check `config.toml` for the runtime truth; auto mode only removes the manual
`--approve` step, never any other gate.

## Wallet environment variables

Live commands require a small-value wallet and these variables. A wallet shared
with manual trades is supported; token cash reconciliation reports same
condition/outcome overlap as ambiguous instead of guessing attribution:

```bash
export POLYMARKET_PRIVATE_KEY="..."
export POLYMARKET_FUNDER_ADDRESS="..."
export POLYMARKET_SIGNATURE_TYPE="3"
```

(On the legacy Windows path these were set as
`$env:POLYMARKET_PRIVATE_KEY = "..."` etc.) If the agent cannot see user
environment variables, create a local `.env.local` file in the project
directory instead:

```text
POLYMARKET_PRIVATE_KEY=...
POLYMARKET_FUNDER_ADDRESS=...
POLYMARKET_SIGNATURE_TYPE=3
```

The project loads `.env.local` for live commands and does not override variables
that already exist in the process environment. `.env.local` is ignored by git.

The live gateway derives the wallet's existing CLOB API credentials once per
command and keeps them in memory only. It does not create, rotate, print, or
persist credentials. Legacy `POLYMARKET_API_*` values are ignored and may be
removed from the Windows environment.

Never put real secrets in git, logs, screenshots, issues, or prompts.

## Read-only live preflight

Before any live order, run:

```bash
python trader.py preflight-live
```

This command reads the geoblock result, authenticated open orders, positions,
cash, collateral allowance, equity, and local daily/open risk capacity. It also
stores a fresh account snapshot for the execution gate. It never creates or
cancels an order.

The funded balance must belong to the exact configured funder address and
signature type used to build orders. If the system can find the balance only
through a different Polymarket wallet/signature combination, it reports
`account_config=mismatch` and blocks execution.

`READY` means the account-level checks passed. It does not approve a particular
strategy: market-open state, fresh price, maximum price, tick size, and minimum
order size are checked later for the selected strategy by `execute`.

For a saved strategy, run the full read-only preview before execution:

```bash
python trader.py preflight-strategy --strategy STRATEGY_ID
```

This prints the selected result, current ask, approved limit, tick size,
exchange minimum size, current risk budget, target shares, maximum loss, profit
if hit, reference capital, reusable cash reserve, minimum required cost, share
shortfall, budget shortfall, and every `NO TRADE` reason. Polymarket's
`min_order_size` is a number of contract shares, so the funding requirement is:

```text
minimum_required_cost = min_order_size * limit_price
```

The exact live minimum for the selected strategy token is authoritative. The
target share count is always rounded down. If it falls below the minimum, or if
the minimum is missing or non-positive, the program refuses the trade. It never
increases the risk budget, switches strategy mode, or selects another token to
make the order eligible.

Before the first live order, also confirm:

- geoblock status allows trading;
- cash, open orders, and positions match Polymarket;
- collateral allowance and the displayed next-trade budget are positive;
- the strategy preview still has fresh market data;
- the live order remains within the dynamic 1% per-match cap and `$8` hard cap.

Do not execute until the operator approves the exact strategy ID and preview.

## Sync and reports

```bash
python trader.py sync
python trader.py settle
python trader.py reconcile
python trader.py preflight-live
python trader.py preflight-strategy --strategy STRATEGY_ID
python trader.py report --days 30
```

Reports are written to:

- `reports/performance.csv`
- `reports/strategy_versions.csv`
- `reports/token_reconciliation.csv`
- `reports/equity.png`
- `reports/drawdown.png`

`strategy_versions.csv` groups decision hit rate and one-share theoretical
return separately from actual executed count and realized P&L. Groups include
strategy key/version, lifecycle at creation, current lifecycle, risk mode,
T-24/T-2 phase, and league. Filter the grouped export when comparing releases:

```bash
python trader.py report --days 30 \
  --strategy-key football_1x2_bounded_loss \
  --strategy-version 1.0.0
```

`sync` reads each project-owned remote order by exact order ID and attributes
confirmed maker/taker fills without importing unrelated wallet trades. A
filled or partially filled position continues to consume risk until settlement.

`settle` is public-only. It records a winner only when all three 90-minute legs
are resolved and exactly one YES outcome equals 1. Strategy results are kept in
two visibly separate ledgers:

- actual P&L comes only from confirmed project fills and exact fees;
- every saved strategy receives a hit/miss and one-share theoretical return,
  labeled `not cash P&L`.

If a taker fill does not contain an authoritative fee amount, the result is
`fee_incomplete` and exact realized P&L remains blank. Hypothetical evaluation
is never added to account P&L or the equity curve.

SELL fills are accounted for: realized P&L blends sale proceeds with the
settlement payout of any shares still held at resolution
(`sell_proceeds + settlement_payout - buy_cost - fees`). Selling more than was
bought stays fail-closed as `fee_incomplete`.

`reconcile` compares project-attributed fills and expected settlement payouts
with current token positions and the Data API's `REDEEM` activity. Direct
platform trades are isolated by condition and outcome. A manual trade in the
same condition/outcome makes attribution `ambiguous`; the system never guesses
a proportional split. A missing payout after the grace period opens a blocking
diagnostic and flows through `notify`.

## Operations: health, backup, strategy versions, notifications

```bash
python trader.py health
python trader.py db-backup --dir backups --keep 14
python trader.py strategy-versions
python trader.py strategy-promote --key <strategy-key> --version <version>
python trader.py notify
```

`health` reports a worst-case `ok`/`warn`/`degraded` status from migrations,
open diagnostics, stuck orders (`pending_submit`, stale/fresh
`unknown_remote`), failed workflows, and recent failure audit events. Use it
as the gate before any unattended run.

`db-backup` copies the database via the SQLite backup API to a timestamped
file and prunes old copies to `--keep`.

Strategy lifecycle is owned by `config.toml` (the database re-syncs from it
on every startup). The low-level `strategy-promote` / `strategy-retire`
commands still exist for direct config maintenance — they edit the config
file in place (promote also retires the previously live version of the same
key), validate the result, and re-register immediately — but they are **not**
the promotion procedure for shadow experiments: governed promotion goes
through the human-decision protocol in
[docs/promotion-guide.md](docs/promotion-guide.md) and
`scripts/apply_promotion.py` (see "Strategy self-evolution" above).
`strategy-versions` lists each definition with generated and executed
counts.

`notify` sends a digest of new fills, settlements, and open diagnostics since
the last notification. Configure a sink via environment variables
(`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`, or `NOTIFICATION_WEBHOOK_URL`
optionally with `NOTIFICATION_WEBHOOK_TOKEN`); without credentials it is a
no-op and the digest is printed locally.

## Unattended scheduling

Production scheduling is OpenClaw cron: a base scan every 12 hours at
Beijing 08:00/20:00 (restored 2026-08-20; the engine still models 6-hour
slots — a known tracked drift), a fixed T-2 dispatcher every 15 minutes, a fixed
recovery dispatcher, and a 21:00 daily review. The repository-side reference
copies live in `openclaw/cron/cron-manifest.yaml` and `openclaw/prompts/`;
the deployed gateway runtime is the source of truth (registering or updating
a job is an operator-side deployment step). See
[docs/scheduling.md](docs/scheduling.md) for the full contract, the
prerequisites (health + notifications + a manual sync/settle first), the
legacy Windows Task Scheduler / system-crontab alternates, and how research
is supplied unattended (the OpenClaw research adapter, the Kimi CLI wrapper,
or a manual AI session).

`scripts/daily-cycle.sh` (and the legacy `scripts/daily-cycle.ps1`) run the
same safe read-only cycle
(`health -> db-backup -> daily-run --read-only -> sync -> settle -> reconcile -> notify`)
in one shot, aborting on degraded health and never submitting orders.

## Auto-mode pilot

Auto mode is not a shortcut around safety. It only removes the manual
`--approve` requirement. Geoblock, stale market data, allowance, balance, risk
caps, idempotency, live strategy/schema, minimum size, and tick-size checks still
apply. The only scheduled submission entry is:

```bash
python trader.py daily-auto-execute --workflow WORKFLOW_ID --market MARKET_ID --json
```

Do not run this command as a general operator shortcut. It is scoped to the
exact approval-ready workflow and market emitted by a future auto-enabled T-2
directive. A manual-review result still requires the normal exact approval
flow; rejected, disabled, halted, or errored results must not be retried by
automation.

## Durable T-2 dispatch (Issue #55)

T-2 scheduling is internal to the repository: scans persist every future T-2
directive as durable `scheduled` work in SQLite, and the fixed recurring
dispatcher job (registered once by the operator, see `docs/automation.md`)
claims due work with idempotent leases:

```bash
python trader.py t2-dispatch --now --json
python trader.py t2-dispatch --inspect --json
```

Overlapping ticks can never double-claim a candidate; crashed dispatcher
work is recovered by a later tick until the bounded claim budget is
exhausted, after which the candidate fails closed as missed with a
`t2_recheck_missing` blocker. No OpenClaw cron-write permission is needed
anywhere.

## Emergency

```bash
python trader.py cancel-all
python trader.py sync
```

`cancel-all` requests remote order cancellation; `sync` records the latest open
orders, trades, and positions.

## CI (GitHub Actions)

Every in-repository PR and push to `master` runs three CI checks
(`.github/workflows/ci.yml`; this private
repo cannot enforce branch-protection required checks, so treat a green CI as the de-facto
merge gate). Jobs run on the dedicated self-hosted WSL runner
(`auto-polymarket-v3-ci-wsl01`); topology and operations are documented in
`docs/ci-self-hosted-runner.md`. Fork PRs are skipped — untrusted code never runs on
the self-hosted runner — and a skipped check is not green: it must never be treated
as merge evidence.

- `v3-characterization` — behavior-preserving V3 characterization baseline.
  Fully hermetic (fixtures/`tmp_path`).
- `focused-tests` — fast deterministic contract suite: delegation/K3 routing,
  automation/T-2 scheduler, risk/execution safety, strategy/proposal
  validators, packaging contracts. Fully hermetic (fixtures/`tmp_path`).
- `full-suite` — the complete pytest suite, also hermetic: no network,
  no provider keys, no production DB, no trading side effects.

### Reproduce locally

```bash
pip install -e ".[dev]"
# v3 characterization (same marker as CI)
pytest -m v3_characterization -q
# focused (same file set as CI)
pytest tests/test_delegation.py tests/test_hindsight_gap_contracts.py \
  tests/test_automation.py tests/test_auto_execution.py tests/test_risk.py \
  tests/test_execution.py tests/test_proposal.py tests/test_proposal_budget.py \
  tests/test_strategy.py tests/test_strategy_management.py \
  tests/test_strategy_versions.py tests/test_packaging.py -q
# full
pytest -q
```

Network/integration boundary: the suite is hermetic by contract — any test
that would need the real network, OpenClaw runtime, Kimi/GLM providers, or
`data/trader.db` must be redesigned against fixtures before joining CI; there
is no `continue-on-error` or ignore-list for flaky tests.
