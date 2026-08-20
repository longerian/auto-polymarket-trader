> ⚠️ **Historical Codex-era artifact (2026-07), kept for audit — not a
> current runbook.** See `docs/superpowers/README.md` and the repo
> README for the current OpenClaw + deterministic-engine path.

# Daily Decision Workflow Design

## Goal

Add a Codex-operated daily workflow that turns public Polymarket football
markets into an auditable, read-only trade recommendation. Python owns market
data, schemas, deterministic strategy construction, account-aware preflight,
and artifacts. Codex owns web research and the final human-readable analysis.

The workflow stops before execution. A real order still requires the existing
explicit command:

```powershell
python trader.py execute --strategy STRATEGY_ID --approve
```

## Chosen Approach

The project will not call an LLM or search API from Python. Codex will run two
deterministic commands with its own web research between them:

```text
daily-prepare -> Codex web research -> daily-finalize -> operator approval
```

This avoids Tavily, Brave Search, or model API credentials while preserving
reproducible inputs and outputs. It is an operator-triggered Codex workflow,
not an unattended background service.

## Command 1: `daily-prepare`

```powershell
python trader.py daily-prepare --hours 48
```

The command:

1. scans configured competitions for verified 90-minute three-way football
   markets within the requested horizon;
2. saves fresh market snapshots to SQLite;
3. creates a UTC run ID such as `20260715T083000Z`;
4. writes a self-contained run directory under `runs/<run-id>/`;
5. never initializes the authenticated live gateway.

Markets are sorted by kickoff time, competition, home team, and away team. The
first version exports every eligible market and does not impose an arbitrary
candidate limit.

### Prepare artifacts

`runs/<run-id>/candidates.json` is the machine-readable source of truth. Each
candidate has a short stable key (`m001`, `m002`, and so on), full market/event
IDs, teams, competition, UTC and Asia/Shanghai kickoff times, verified rules,
and all three quotes. Each quote includes `YES` and `NO` token IDs, best bid and
ask, spread when both sides exist, tick size, and minimum order shares.

`runs/<run-id>/candidates.md` is the operator table. It shows the candidate key,
match, competition, Beijing kickoff time, three outcome best asks, spreads,
and minimum order shares. Missing values are displayed explicitly.

`runs/<run-id>/research-brief.md` tells Codex how to research each chosen
candidate and gives the exact research JSON contract and output filename:
`runs/<run-id>/research/<candidate-key>.json`.

## Codex Research Step

Codex reads the prepare artifacts and may research all candidates or a useful
subset. It uses its own internet access to examine official team/competition
sources and reliable reporting for injuries, suspensions, expected lineups,
rest, travel, scheduling, recent relevant performance, weather when material,
and contrary evidence.

No probability adjustment is required. The market remains the probability
reference. Research produces a complete ranking of `home`, `draw`, and `away`
and determines whether that ranking is aligned with the market ordering.
During finalize, Python derives the reference ordering from normalized market
midpoints and rejects an `aligned` declaration when the submitted ranking does
not match that ordering. A midpoint tie makes the ordering ambiguous and the
candidate `NO TRADE`; Python does not invent a tie-break rule.

The `ResearchAssessment` contract gains a required non-empty
`contrary_case` field. This prevents a nominal evidence list from satisfying
the workflow without an explicit argument against the preferred result.

Research is not tradeable when any existing veto applies, confidence is low,
the ranking conflicts with the market, evidence is absent, or the contrary
case is absent. Codex never fabricates a source or silently fills missing
research.

## Command 2: `daily-finalize`

```powershell
python trader.py daily-finalize --run RUN_ID
```

The command:

1. loads the immutable candidate manifest for the run;
2. validates each present `research/<candidate-key>.json` and its market ID;
3. records valid research in SQLite;
4. creates conservative, balanced, and aggressive strategy candidates;
5. saves all three strategies for comparison;
6. runs the existing read-only strategy preflight for all three strategies;
7. writes JSON and Markdown decision artifacts;
8. never submits or cancels an order.

A missing research file does not abort other candidates. That candidate is
reported as `awaiting_research`. Invalid or untradeable research becomes
`NO TRADE` with exact validation or veto reasons. A missing live credential,
account failure, geoblock, stale/closed market, price movement, tick error,
minimum-size failure, or exhausted risk capacity prevents a recommendation.

## Strategy Comparison and Final Decision

The comparison contains, for every mode:

- covered and excluded outcomes;
- selected `YES` or `NO` token;
- saved limit and current ask;
- live minimum shares and minimum required cost;
- available risk budget and target shares;
- maximum loss and profit if the covered result hits;
- every preflight blocker;
- `READY` or `NO TRADE` status.

The preferred mode is `conservative`. The project default in `config.toml` and
the `TradingConfig` default will both be changed from `balanced` to
`conservative`.

All three modes remain visible for analysis, but only the preferred mode can be
recommended. If conservative mode is not ready, the match decision is
`NO TRADE`, even if balanced or aggressive mode is technically executable.
The system never falls back to a riskier mode.

## Final Artifacts

`runs/<run-id>/strategy-plan.json` is the complete machine-readable record.
It contains run metadata, candidate research status, all strategy comparison
rows, the preferred mode, the final decision, and the recommended strategy ID
only when conservative mode is ready.

`runs/<run-id>/strategy-plan.md` is the operator report. For a recommendation,
it includes the exact read-only preflight values and the manual execution
command. For `NO TRADE`, it lists the blocking reasons. It never represents a
recommendation as an approval or executes the command itself.

Codex reads both artifacts and provides the final narrative recommendation in
the conversation, including the strongest supporting evidence, contrary case,
risk structure, and reasons to abstain.

## File and Module Boundaries

- `trader/daily.py`: run IDs, artifact models, JSON/Markdown serialization,
  research-file discovery, strategy comparison, and preferred-mode decision.
- `trader/cli.py`: thin command parsing and calls into `trader.daily`.
- `trader/models.py`: required `contrary_case` research field.
- `trader/config.py` and `config.toml`: conservative preferred-mode default.
- `runs/`: generated local artifacts; ignored by git.

SQLite remains the source of truth for market snapshots, accepted research,
strategies, orders, fills, positions, settlements, and account snapshots. Run
artifacts are an auditable daily workspace and are not a replacement database.

## Error Handling and Safety

- `daily-prepare` is public and read-only with respect to Polymarket.
- `daily-finalize` may perform authenticated reads but has no code path to
  `post_gtd` or `cancel_all`.
- Empty scans still create artifacts showing zero candidates.
- Existing run directories are never overwritten.
- Candidate keys must resolve through the manifest; filenames cannot choose an
  arbitrary market.
- JSON writes use a temporary sibling file followed by an atomic replace.
- Invalid research for one candidate cannot create strategies for that
  candidate or abort valid candidates.
- Authenticated read or credential failures are captured as global preflight
  blockers and still produce a complete `NO TRADE` strategy-plan artifact.
- Any preferred-strategy blocker results in `NO TRADE`.
- Secrets and full authenticated responses are never written to run artifacts.
- Geographic restrictions remain fail-closed and are never bypassed.

## Testing

Tests will prove:

- public prepare does not construct the live gateway;
- deterministic ordering and Beijing-time rendering;
- complete quote fields and explicit missing values;
- empty-scan artifact generation;
- required contrary-case validation;
- partial research directories and per-candidate isolation;
- all three strategies are saved and compared;
- conservative is the only recommendable mode;
- conservative failure never falls back to another mode;
- live-preflight blockers are preserved exactly;
- finalize has zero order and cancellation side effects;
- JSON and Markdown artifacts agree on decision and strategy ID;
- existing scan, calculate, preflight, execute, sync, and report commands keep
  their behavior.

## Non-Goals

The first version does not add unattended scheduling, external LLM/search API
clients, automatic research generation inside Python, live order submission,
automatic mode fallback, settlement ingestion, liquidity-depth optimization,
Kelly sizing, or sports markets beyond verified 90-minute football 1X2.
