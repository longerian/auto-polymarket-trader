# Governed Self-Evolution Operations Runbook

**Audience:** human operators, OpenClaw, coding agents, and future maintainers  
**Parent architecture:** [`2026-08-11-self-evolution-shadow-loop.md`](./2026-08-11-self-evolution-shadow-loop.md)  
**Parent issue:** #22

This document answers one operational question:

> Starting from a normal repository checkout, how do I safely run the complete strategy self-evolution loop from evidence review to a shadow experiment, evaluation, human review, and an explicit live promotion?

The architecture document explains **why** the system is designed this way. This runbook explains **how to operate it** without crossing its governance boundaries.

---

## 1. The one-line operating model

```text
normal production / paper observations
        ↓
OpenClaw evidence review
        ↓
structured falsifiable proposal
        ↓
Python submission firewall
        ↓
shadow strategy definition
        ↓
normal live + shadow generation / settlement
        ↓
canonical paired evaluation + Eval + ResearchBench
        ↓
read-only Promotion Gate
        ↓
HOLD | REJECT | READY_FOR_HUMAN_REVIEW
                         ↓
                   explicit human action
                 PROMOTE | KEEP_SHADOW | RETIRE
```

The authority boundary is strict:

- **OpenClaw / Agent:** may observe, reason, propose, coordinate, and report.
- **Deterministic Python:** validates proposals, materializes shadow state, evaluates evidence, and enforces lifecycle invariants.
- **Human:** is the only authority allowed to cross `shadow/paper -> live`.

Never replace one layer with another. An Agent saying “this looks good” is not a promotion authorization.

---

## 2. Read these files before operating

A new human or Agent should read, in this order:

1. repository root `AGENTS.md`;
2. this runbook;
3. [`2026-08-11-self-evolution-shadow-loop.md`](./2026-08-11-self-evolution-shadow-loop.md) — final architecture and invariants;
4. [`orchestration-guide.md`](./orchestration-guide.md) — OpenClaw orchestration components;
5. [`paired-eval-schema.md`](./paired-eval-schema.md) — paired report schema;
6. [`../promotion-guide.md`](../promotion-guide.md) — human promotion semantics;
7. `openclaw/prompts/evolution-review.md`;
8. `openclaw/prompts/proposal-generation.md`;
9. `openclaw/prompts/experiment-tracking.md`;
10. `openclaw/prompts/promotion-trigger.md`;
11. `openclaw/prompts/daily-review.md` when operating through the project daily cron.

The repository prompt files are project-scoped. Do not copy these rules into a global OpenClaw workspace or apply them to unrelated agents.

---

## 3. Source-of-truth map

| State / evidence | Authoritative source | Who may write it |
|---|---|---|
| Current live strategy configuration | `config.toml` + registered strategy definition | deterministic lifecycle/materializer code only |
| Strategy/result/lineage facts | SQLite, normally `data/trader.db` | normal project runtime / storage |
| Evolution activation | `data/evolution/.enabled` sentinel | human/operator deployment choice |
| Evolution review evidence | `data/evolution/evidence-latest.json` | `run_evolution_review.py` |
| Proposal | runtime JSON under `data/evolution/proposals/` | Agent/human may author; Python validates |
| Shadow materialization receipt | `data/evolution/receipts/` | deterministic materializer |
| Experiment state | `data/evolution/experiments/` tracker | deterministic tracker/sync path |
| Canonical paired report | `data/evolution/experiments/<id>/paired-eval-latest.json` | canonical report producer |
| ResearchBench evidence | `data/research-bench/` | ResearchBench/Judge pipeline |
| Human promotion decision | `data/evolution/audit/` | promotion executor only |
| Lifecycle serialization | `data/evolution/lifecycle.lock` | lifecycle machinery only |

Agent prose, chat messages, memory files, and `AUTO_TUNING_RULES.md` are **not** live strategy truth.

---

## 4. Default-off safety and activation

Evolution review/submission is intentionally default-off.

If this file is absent:

```text
data/evolution/.enabled
```

`run_evolution_review.py` reports `recommendation=disabled`, and `submit_proposal.py` blocks proposal submission.

### Enable evolution

From the repository root:

```bash
mkdir -p data/evolution
touch data/evolution/.enabled
```

### Disable new evolution actions

```bash
rm -f data/evolution/.enabled
```

Removing the sentinel prevents new Agent evolution review/submission activity. It does **not** silently revert a previous promotion or automatically remove an already-created shadow strategy.

The sentinel is not a substitute for human promotion authorization. Even when evolution is enabled, no autonomous path may promote a candidate to live.

---

## 5. Safe preflight before enabling production evolution

Work from the repository root and activate the project environment according to the local deployment. A typical checkout is:

```bash
cd <repo-root>
source .venv/bin/activate
```

Before using production data, run the isolated real-interface E2E check:

```bash
python scripts/dry_run_evolution_e2e.py
```

Despite the historical filename, this test exercises the real interfaces through a **temporary isolated config/SQLite fixture**. It does not promote the production strategy and does not require a production trade.

The test covers the major path:

```text
evidence
→ proposal submission
→ real shadow materialization in an isolated config
→ tracker registration
→ paired evaluation
→ promotion gate
→ report sync
→ notification decision
→ READY deduplication
```

If this isolated E2E fails, do not “fix” production state manually to make evolution proceed.

---

## 6. How the normal OpenClaw daily flow invokes evolution

The repository disaster-recovery copy of the daily prompt is:

```text
openclaw/prompts/daily-review.md
```

It documents an Evolution Review step after normal settlement/review/Eval work.

Important deployment note:

- the prompt header currently documents a daily schedule;
- the file explicitly says the **actual OpenClaw cron message is the scheduler source of truth**;
- therefore a future operator must inspect the actual deployment/cron rather than assuming the checked-in schedule is active.

The evolution step should not replace the normal trading/paper workflow. It consumes the data that normal research, strategy generation, settlement, Continuous Eval, and ResearchBench have already produced.

---

## 7. Step A — collect authoritative evolution evidence

Run:

```bash
python scripts/run_evolution_review.py \
  --db data/trader.db \
  --config config.toml \
  --output data/evolution/evidence-latest.json
```

Read the `evolution_review` object in the result.

### Possible recommendations

#### `disabled`

Evolution is off. Do nothing until a human/operator intentionally enables it.

#### `active_shadow_exists_no_new_proposal`

A shadow experiment is already active for the strategy key. Do **not** create another proposal to replace it. Move to experiment tracking/evaluation.

#### `insufficient_new_evidence_no_proposal`

There is not enough materially new evidence. Record/report the state and stop. Do not manufacture a proposal from a single match or stale evidence.

#### `evidence_sufficient`

The Agent may formulate a proposal following the proposal quality contract.

The review uses evidence watermarks to avoid repeatedly proposing from the same resolved sample set, Eval failure, repeating pattern, or ResearchBench state.

---

## 8. Step B — formulate a proposal, not a config edit

A proposal must be structured and falsifiable. The Agent does **not** edit `config.toml`.

A representative proposal looks like:

```json
{
  "proposal_schema_version": 1,
  "proposal_id": "evo-20260814-001",
  "strategy_key": "football_1x2_bounded_loss",
  "base_version": "1.1.1",
  "hypothesis": "A modestly lower minimum_top_probability may improve coverage without degrading paired hit rate or drawdown.",
  "falsification": "Reject if paired hit rate, cumulative decision return, drawdown, Eval, or ResearchBench safety evidence regresses beyond the configured gate policy.",
  "changes": {
    "minimum_top_probability": "0.40"
  },
  "evidence": {
    "resolved_sample_count": 35,
    "references": [
      "data/evolution/evidence-latest.json"
    ]
  },
  "created_at": "2026-08-14T08:00:00Z",
  "source": "openclaw-evolution-review"
}
```

The actual `trader.proposal.StrategyProposal` schema and deterministic validators are authoritative if this example ever becomes stale.

### Conservative mutation policy

Current orchestration policy includes:

- normally one conceptual change;
- at most two tightly coupled parameter changes;
- bounded parameter deltas;
- at least ~30 authoritative resolved observations before normal proposal generation;
- stronger evidence for league-specific rules;
- one active shadow per strategy key;
- no proposal based only on one match or a short streak.

Do not weaken these rules in order to get a proposal accepted.

---

## 9. Step C — submit through the deterministic firewall

**OpenClaw must use `scripts/submit_proposal.py`.**

Do not call `create_shadow_strategy.py` directly from Agent orchestration. The submission firewall enforces the ordering:

```text
#39 schema/base/live/allowlist validation
→ #41 mutation-budget validation using authoritative state
→ #353 lineage integrity gate (fail-closed, pre-shadow)
→ shadow materialization
→ experiment registration
→ evidence-watermark closure
```

### Lineage 完整性硬门槛（issue #353）

Budget 验证通过后、shadow 创建**之前**，防火墙会 fail-closed 检查
lineage 完整性：proposal 必须是 **schema v2** 且
`evidence.lesson_refs` 至少含一条 typed 引用（逐字复制自 evolution
evidence JSON 的 `validated_lessons[].validation_ref`），并且
`proposal_cited_lessons` lineage record 必须写入成功。不满足任一条件
→ 状态 `invalid`、exit 非零、**不创建 shadow**（不再是创建后告警）。
`memory/patterns/lessons-learned.md` 里的观察性教训不是 machine 证据；
若 hypothesis 依赖某条观察，需先走 #215 登记验证流程（参考
evo-20261001-001 的 observational 补录教训，
`scripts/backfill_lineage_citations.py`）。

**钉住与每日统计分离（issue #425）**：lineage 钉住的
lessons-learned.md #2/#8/#12 小节只保留已裁定、低频变更的经验结论；
每日统计（最近更新行/胜率追踪/分联赛要点/每日结算明细/三门目标差距）
与钉住小节的每日带日期证据一律写 `memory/patterns/lesson-stats.md`
（永不参与 pin）。变更钉住小节需一次性 re-pin：改 BACKFILLS 后
`--recompute`（先例 5724ca4 / PR #424）。

**合并后翻转（防回打，#425 follow-up P2-1）**：任何 re-pin PR 合并后、
下一次 21:05 auto-backup 之前，必须把仓库侧翻转回 workspace
（否则 backup_memory.sh 的 rsync 会用 stale 的 workspace 副本回打
刚合并的 lessons-learned.md）：

```bash
cp ~/Documents/auto-polymarket-trader/memory/patterns/lessons-learned.md \
   ~/.openclaw/workspace/memory/polymarket/patterns/lessons-learned.md
sha256sum ~/Documents/auto-polymarket-trader/memory/patterns/lessons-learned.md \
         ~/.openclaw/workspace/memory/polymarket/patterns/lessons-learned.md
# 两侧哈希必须一致
```

`lesson-stats.md` 是每日推进的活账本（workspace 为 SSOT），无需翻转。
机制兜底：backup_memory.sh 在 rsync 后、commit 前会跑
`scripts/backfill_lineage_citations.py --proposal-id evo-20261001-001
--verify-pins` 做一致性检查，不一致打 WARN（fail-soft，备份不阻断）
并提示「workspace 翻转未执行，见 runbook」。

### First run a dry-run

```bash
python scripts/submit_proposal.py \
  --proposal data/evolution/proposals/<proposal>.json \
  --config config.toml \
  --db data/trader.db \
  --dry-run
```

Expected successful result:

```json
{
  "status": "created",
  "shadow_version": "...",
  "experiment_id": null
}
```

A dry-run does not materialize the production shadow.

### Then perform the real submission

```bash
python scripts/submit_proposal.py \
  --proposal data/evolution/proposals/<proposal>.json \
  --config config.toml \
  --db data/trader.db \
  --evidence data/evolution/evidence-latest.json
```

A successful real submission deterministically:

1. validates the current live baseline and proposal schema;
2. validates the conservative mutation budget from authoritative DB/config evidence;
3. creates the next collision-safe semantic strategy version;
4. appends a `shadow` definition only;
5. performs full config validation and an atomic write;
6. writes a materialization receipt;
7. registers an experiment;
8. records anti-spam/evidence watermarks.

It never sets the candidate to `live`.

### Submission outcomes

- `created` — shadow experiment created or would be created in dry-run;
- `blocked` — e.g. evolution disabled or active experiment already exists;
- `invalid` — schema, stale baseline, parameter, budget, or invariant failure;
- `duplicate` — same proposal has already been handled.

Treat `blocked`/`invalid` as governance outcomes. Do not bypass them with direct file edits.

---

## 10. Step D — inspect the experiment tracker

List experiments:

```bash
python scripts/track_experiments.py list
```

Show one experiment:

```bash
python scripts/track_experiments.py show <experiment_id>
```

Useful fields include:

- `strategy_key`;
- `base_version`;
- `shadow_version`;
- hypothesis/falsification;
- status;
- paired sample count/tier;
- last evaluation;
- last evaluation hash;
- notification state.

Do not manually set gate-derived state such as `ready_for_human_review` or paired sample counts. Those fields belong to the machine-derived sync path.

---

## 11. Step E — let normal strategy generation collect live + shadow evidence

There is intentionally **no separate shadow trading scheduler**.

After a shadow definition exists, the existing normal strategy-generation flow evaluates the configured live and shadow definitions on the same research/market context where applicable.

Operationally:

1. continue the normal project daily/research/settlement workflow;
2. allow strategy/result/market-resolution lineage to accumulate in SQLite;
3. do not make the shadow executable merely to get more samples;
4. do not fabricate realized shadow PnL.

The paired evaluator uses the non-cash decision ledger for apples-to-apples strategy-quality comparison. Actual live fills/PnL remain a separate context field.

---

## 12. Step F — decide when to re-evaluate

The OpenClaw promotion trigger policy evaluates only after material evidence changes, especially:

- the candidate first reaches 30 paired samples;
- it reaches 100 paired samples;
- Eval or ResearchBench state changes;
- a material regression appears.

Do not run the gate continuously just to obtain a different answer.

Check current experiment state with:

```bash
python scripts/track_experiments.py show <experiment_id>
```

---

## 13. Step G — run the canonical evaluation pipeline

Use the canonical producer. Do not hand-author candidate Eval scores or pass an arbitrary candidate Eval JSON.

```bash
python scripts/run_conformance_pipeline.py \
  --db data/trader.db \
  --config config.toml \
  --strategy-key <strategy_key> \
  --baseline-version <base_version> \
  --candidate-version <shadow_version> \
  --experiment-id <experiment_id> \
  --output-dir data/evolution/experiments/<experiment_id>/
```

The canonical output is:

```text
data/evolution/experiments/<experiment_id>/paired-eval-latest.json
```

The same canonical report producer is used by human review and by execution-time promotion freshness verification.

### Important exit-code behavior

`run_conformance_pipeline.py` returns success only when the gate outcome is `READY_FOR_HUMAN_REVIEW`.

A non-zero exit therefore may mean a legitimate policy outcome such as `HOLD` or `REJECT`; it is not automatically an infrastructure crash. Always inspect:

```json
promotion_gate.outcome
promotion_gate.checks
promotion_gate.reasons
```

---

## 14. Step H — process the report through the notification-safe path

Operational OpenClaw flow should use:

```python
from trader.evolution_notifications import (
    process_experiment_report,
    record_notification_sent,
)
```

Example:

```python
import json
from pathlib import Path
from trader.evolution_notifications import (
    process_experiment_report,
    format_notification_message,
    record_notification_sent,
)

experiment_id = "<experiment_id>"
report_path = Path(
    f"data/evolution/experiments/{experiment_id}/paired-eval-latest.json"
)
report = json.loads(report_path.read_text(encoding="utf-8"))

decision, exp_id = process_experiment_report(report, experiment_id)

if decision.should_send:
    # Deliver decision.payload / format_notification_message(decision.payload)
    # through the actual configured notification channel first.
    print(format_notification_message(decision.payload or {}))

    # Only AFTER successful delivery:
    record_notification_sent(experiment_id)
```

### Do not pre-sync manually

Do **not** run `sync_experiment_report.py` immediately before `process_experiment_report()` in the normal notification flow.

`process_experiment_report()` intentionally preserves the previous tracker status, performs the sync itself, and then detects cases such as `READY -> HOLD/REJECT` regression. Pre-syncing would destroy that previous-status context.

### Notification behavior

- `READY_FOR_HUMAN_REVIEW` with new evidence -> dedicated human-review notification;
- unchanged READY -> suppressed;
- ordinary `HOLD`/`REJECT` -> normal daily report only;
- READY that regresses to HOLD/REJECT -> urgent regression alert.

---

## 15. What the human must review at READY

Before taking a lifecycle action, the human-review packet should identify:

- experiment/proposal ID;
- strategy key;
- baseline and candidate versions;
- exact parameter diff;
- hypothesis and falsification condition;
- paired sample count and confidence tier;
- hit-rate / cumulative decision-return / drawdown deltas;
- subgroup caveats;
- baseline/candidate Eval evidence;
- ResearchBench/VetoBench state;
- evidence gaps;
- gate checks/reasons;
- `mutation_performed=false`;
- explicit choices: `PROMOTE / KEEP_SHADOW / RETIRE`.

The human is approving one evidence snapshot, not granting indefinite permission to promote later.

---

## 16. Obtain the reviewed evidence hash and candidate-definition hash

`PROMOTE` requires two immutable identities:

1. the evidence hash that was reviewed;
2. the candidate-definition/parameters hash that was reviewed.

The experiment tracker stores the current normalized evidence hash as `last_evaluation_hash`.

Use the same implementation as the promotion executor to obtain both values rather than reimplementing the hash algorithm by hand:

```bash
python - <<'PY'
from trader.config import load_config
from trader.experiment_tracker import load_experiment
from trader.promotion_executor import _get_candidate_parameters_hash

experiment_id = "<experiment_id>"
record = load_experiment(experiment_id)
if record is None:
    raise SystemExit(f"experiment not found: {experiment_id}")

config = load_config("config.toml")
print("evidence_hash=", record.last_evaluation_hash)
print(
    "parameters_hash=",
    _get_candidate_parameters_hash(
        config,
        record.strategy_key,
        record.shadow_version,
    ),
)
PY
```

`_get_candidate_parameters_hash` is currently the executor's internal helper; using it for operator diagnostics ensures the displayed value uses the exact same strategy key/version/parameter/implementation-generation/code-revision identity as promotion validation.

Capture these values **at review time**. If either state changes before execution, promotion must fail closed and a new canonical report/review is required.

---

## 17. Step I — execute the explicit human action

The CLI accepts structured actions only. Never infer a command from generic prose such as “looks good”, “okay”, or “ship it”.

### PROMOTE

```bash
python scripts/apply_promotion.py promote \
  --db data/trader.db \
  --config config.toml \
  --experiment-id <experiment_id> \
  --evidence-hash <reviewed_evidence_hash> \
  --parameters-hash <reviewed_parameters_hash> \
  --paired-eval-path data/evolution/experiments/<experiment_id>/paired-eval-latest.json \
  --actor <human-identity> \
  --rationale "<optional human rationale>"
```

PROMOTE independently revalidates current state. It does not trust the earlier notification blindly.

A successful promotion:

```text
candidate shadow/paper -> live
old live               -> retired
exactly one live remains
config/DB truth converges
audit record is appended
experiment becomes terminal
NO immediate order is placed
```

The newly live strategy is only eligible for future normal project runs.

### KEEP_SHADOW

```bash
python scripts/apply_promotion.py keep_shadow \
  --db data/trader.db \
  --config config.toml \
  --experiment-id <experiment_id> \
  --evidence-hash <reviewed_evidence_hash> \
  --actor <human-identity> \
  --rationale "Collect more evidence"
```

This records the decision and performs zero lifecycle mutation.

### RETIRE

```bash
python scripts/apply_promotion.py retire \
  --db data/trader.db \
  --config config.toml \
  --experiment-id <experiment_id> \
  --evidence-hash <current_evidence_hash> \
  --actor <human-identity> \
  --rationale "Candidate rejected or no longer worth continuing"
```

RETIRE changes only the candidate lifecycle and leaves the live baseline untouched. The promotion executor permits this governed action for the eligible READY/REJECTED experiment states defined by the implementation.

---

## 18. What PROMOTE validates again at execution time

The promotion executor fails closed unless the reviewed state is still current.

It checks, among other things:

- experiment/gate eligibility;
- current live baseline identity;
- candidate still `shadow`/`paper`;
- candidate parameter/implementation/code identity;
- reviewed evidence hash;
- fresh canonical report identity;
- fresh gate still READY;
- DB evidence unchanged across pre-eval, post-eval, and transaction boundary;
- ResearchBench manifest unchanged across the same boundary;
- config and DB lifecycle consistency.

This is why an operator must never “work around” a stale-review error by substituting a new hash without presenting the new evidence to the human again.

---

## 19. Crash recovery and prepared journals

Promotion spans filesystem config + SQLite, so it uses a shared lifecycle lock and a prepared-journal recovery protocol.

Prepared journals live under the promotion audit tree and must not be manually deleted just to clear an error.

If recovery is needed, inspect and invoke the deterministic recovery function:

```bash
python - <<'PY'
import json
from trader.promotion_executor import recover_pending_promotions

result = recover_pending_promotions()
print(json.dumps(result, indent=2, default=str))
PY
```

The normal promotion executor also performs recovery under the lifecycle coordination path before accepting a new action.

Do not manually edit both `config.toml` and SQLite to “finish” a promotion. Let the recovery protocol converge config, DB, audit, and tracker state.

Crash recovery is not performance rollback. The system does not automatically resurrect an older live strategy because a newly promoted version loses several matches.

---

## 20. Common outcomes and what to do

### Evolution review says `disabled`

Cause: `.enabled` sentinel absent.

Action: remain disabled unless a human/operator intentionally enables evolution.

### `active_shadow_exists_no_new_proposal`

Cause: one-active-shadow policy.

Action: inspect the current experiment; do not replace it with another candidate.

### `insufficient_new_evidence_no_proposal`

Cause: not enough materially new evidence since watermark.

Action: keep collecting normal data. Do not lower the sample requirement.

### Submission returns `blocked`

Typical causes: evolution disabled or active shadow exists.

Action: respect the block. Do not call lower-level materializer code to bypass it.

### Submission returns `invalid`

Cause: proposal schema/budget/base/version/parameter/invariant failure.

Action: fix the proposal if the hypothesis is still valid; do not patch live config.

### Canonical pipeline exits non-zero

First inspect `paired-eval-latest.json`.

- gate `HOLD` -> continue evidence collection or fix missing authoritative evidence;
- gate `REJECT` -> report/consider RETIRE according to governance;
- missing/invalid report -> investigate an actual runtime/evaluation failure.

### Promotion says evidence/parameters are stale

Action: stop. Re-run canonical evaluation, process the new report, and obtain a new explicit human decision.

Do not replace command-line hashes with current values and reuse the old human approval.

### ResearchBench/CLV/coverage gaps appear

Do not fabricate missing evidence.

- CLV is intentionally deferred until an authoritative closing/reference-price snapshot exists.
- recommendation/no-trade coverage is only valid when backed by an authoritative persisted decision source.

An explicit evidence gap is safer than a fake metric.

### A `.prepared.json` promotion journal remains

Action: run deterministic recovery; do not delete it by hand.

---

## 21. Rules an Agent must never violate

An Agent operating this system must never:

1. directly edit live parameters in `config.toml`;
2. directly set `lifecycle=live`;
3. call lower-level materialization to bypass `submit_proposal.py`;
4. bypass the one-active-shadow rule;
5. manually set paired sample counts or gate-derived tracker states;
6. hand-author Eval scores or attach arbitrary candidate Eval evidence;
7. lower Eval/ResearchBench/promotion thresholds to make its own candidate pass;
8. interpret a generic human acknowledgment as PROMOTE;
9. place/retry an order as part of promotion testing;
10. change risk limits/trading mode to satisfy evolution acceptance;
11. fabricate CLV, recommendation coverage, or realized shadow PnL;
12. delete audit/prepared-journal evidence to get around a stale or recovery check.

When a deterministic guard blocks the action, the default response is **stop and report why**, not “find another path”.

---

## 22. Rules an Agent should follow automatically

An Agent should:

1. read project rules before operating;
2. verify evolution is enabled before proposing/submitting;
3. collect machine-readable evidence before reasoning from prose;
4. use a falsifiable proposal with explicit evidence references;
5. dry-run proposal submission before real materialization;
6. use the submission firewall, not direct config edits;
7. track the active experiment by stable ID;
8. wait for material evidence milestones before re-evaluation;
9. run the canonical evaluation pipeline;
10. use `process_experiment_report()` as the notification-safe operational path;
11. notify a human only when policy calls for it;
12. capture the exact reviewed evidence/definition identities;
13. execute lifecycle changes only after an explicit structured human choice;
14. preserve all audit and experiment lineage.

---

## 23. End-to-end operator checklist

Use this as the shortest complete checklist.

```text
[ ] Read AGENTS.md + architecture + this runbook
[ ] Activate project environment
[ ] Run scripts/dry_run_evolution_e2e.py successfully
[ ] Decide intentionally whether data/evolution/.enabled should exist
[ ] Run run_evolution_review.py
[ ] If evidence_sufficient: create structured falsifiable proposal
[ ] Run submit_proposal.py --dry-run
[ ] Run real submit_proposal.py with --evidence
[ ] Record experiment_id and shadow_version
[ ] Continue normal live+shadow generation/settlement workflow
[ ] At material milestone: run canonical conformance pipeline
[ ] Process report through process_experiment_report()
[ ] If READY: deliver full human-review packet
[ ] Capture reviewed evidence_hash + parameters_hash
[ ] Require explicit PROMOTE / KEEP_SHADOW / RETIRE
[ ] Run apply_promotion.py with exact reviewed identities
[ ] Verify returned decision_id/audit path and lifecycle result
[ ] Preserve receipts, tracker, paired report, and audit evidence
```

---

## 24. What is automatic vs. what is not

### May be automated when deployment enables it

- evidence collection;
- persistent-pattern detection;
- structured proposal generation;
- deterministic proposal validation;
- shadow materialization;
- experiment tracking;
- canonical read-only evaluation at material milestones;
- READY notification generation/deduplication.

### Must remain explicit human authority

- `PROMOTE`;
- `KEEP_SHADOW` as a human review disposition;
- `RETIRE` through the governed human-action boundary when applicable;
- any future policy change that would weaken promotion/Eval/RB governance.

### Never part of the evolution action itself

- immediate order placement;
- missed-trade retry;
- risk-limit increase;
- trading-mode change;
- preflight/risk/geo/account/idempotency bypass.

---

## 25. Deployment handoff for a new Agent

A new Agent can be considered operationally onboarded only if it can answer all of these from the repository without relying on chat history:

1. What file enables evolution?
2. What is the first evidence-collection command?
3. What recommendation values mean “do nothing” vs. “proposal allowed”?
4. Why must it call `submit_proposal.py` instead of editing config or calling the materializer directly?
5. Where is the `experiment_id` stored?
6. How does live+shadow evidence accumulate?
7. What command produces the canonical promotion report?
8. Why can that command return non-zero without being a system crash?
9. Why must report processing preserve `previous_status`?
10. What evidence must a human see before promotion?
11. Where do the exact evidence and candidate-definition hashes come from?
12. What exact CLI action performs PROMOTE?
13. What happens if evidence changes between review and execution?
14. How are incomplete lifecycle mutations recovered?
15. Which actions are categorically forbidden to an Agent?

If an Agent cannot answer these, it has not read enough context to operate the self-evolution system safely.
