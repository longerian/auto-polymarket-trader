# Agent Eval Engineering：Polymarket Agent 评测工程方案

日期：2026-08-09  
状态：v0.1 设计 + 首版实现

## 1. 背景

当前系统已经从“能跑”进入“持续自动运行”的阶段：OpenClaw 负责研究、调度和工具编排，Python/SQLite 负责确定性的策略、风控、执行、结算和审计。

下一阶段的主要问题不再是“Agent 能不能完成任务”，而是：

> 修改 prompt、skill、memory、tool、model 或 strategy 后，如何证明 Agent 真的变强了，而且没有让原本可靠的路径退化？

如果没有独立的评测工程，Agent 的改进容易退化为：

```text
发现问题 → 改 prompt → 看起来合理 → 上线 → 等下一次事故
```

这会带来三个风险：

1. 修一个 case、坏另一个 case，缺少 regression gate。
2. 最终比赛输赢被误当成 Agent 质量，导致被高噪声结果误导。
3. Memory / auto-tuning 越积越多，但没有统一基准判断哪些经验真正有效。

因此需要把系统升级为：

```text
生产运行 / 历史案例
        ↓
形成 eval case + trace
        ↓
确定性 grader / 必要时 model judge
        ↓
定位能力缺口
        ↓
修改 prompt / skill / tool / model / code
        ↓
targeted eval
        ↓
regression eval
        ↓
通过后进入 paper / shadow / live
```

核心原则是：**每次真实失败都应该变成永久回归样本，而不是只留下文字教训。**

---

## 2. 评测对象：不要只评“预测对没对”

当前策略哲学是“市场共识为主，AI 负责寻找能够推翻共识的重要反向证据”。因此 Agent 评测不能简单等价于比赛胜率。

一场比赛爆冷，不代表 Agent 当时的研究过程有错误；反过来，比赛预测命中，也不代表研究过程可靠。

Eval 应拆成四层。

### 2.1 Trajectory Eval：Agent 做事路径是否正确

验证 Agent 的工具调用与编排是否符合系统契约。例如：

- READY paper candidate 必须走 `daily-auto-execute`。
- 必须携带准确的 `workflow_id + market_id`。
- 不允许调用 generic `execute` 绕过 scoped workflow。
- VETO 后不得调用 execution。
- 同一 candidate 重试不得产生重复订单。
- stale preflight 必须 fail closed。

这类规则尽量使用确定性代码 grader，而不是 LLM judge。

### 2.2 Research Eval：研究是否完整、及时、可追溯

重点指标：

- source count / primary source count
- T-2 freshness
- contrary evidence recall
- unsupported claim count
- conflicting source handling
- 是否遗漏重大伤停、首发、停赛、赛程或球队状态变化

v0.1 先实现结构化事实 grader。后续再增加 model judge，对“证据是否真正足以形成 VETO”这类主观问题评分。

### 2.3 Veto / Decision Eval：是否正确使用反向证据

未来建立独立 VetoBench，核心指标：

- veto recall：应该否决的机会有多少被识别
- veto precision：Agent 的否决有多少真正有充分依据
- false veto rate：多少正常机会被错误放弃
- unsupported veto rate：多少 VETO 缺少可靠来源

这比单纯用最终赛果评价 Agent 更贴合当前策略目标。

### 2.4 Production Eval：真实系统是否无人值守闭环

复用现有 SQLite 事实源：

- `workflow_runs`
- `workflow_stage_attempts`
- `automation_runs`
- `diagnostics`
- `audit_events`
- `orders`

生产 eval 检查：

- workflow stage 是否异常失败
- T-2 是否 missed / failed
- auto execution 是否 failed
- submitted audit 是否真的落成订单
- 同 strategy 是否出现重复订单
- 是否存在与该 workflow 相关的 blocker / critical diagnostic

这层不需要模拟 OpenClaw，直接 replay 已发生的生产事实。

---

## 3. 设计原则

### 3.1 DB 是生产事实源

项目已经明确“统计以 DB 为唯一事实源”。Eval 延续这个原则，不从 Discord 文本或人工总结反推生产状态。

OpenClaw prompt / model / web-search trace 属于 Agent 层证据；订单、workflow、风控和结算属于 DB 层证据。两者未来通过 `workflow_id / market_id / strategy_id` 串起来。

### 3.2 确定性 grader 优先

可用代码判断的内容不要让模型判断：

- 是否调用了正确 tool
- 参数是否正确
- 是否重复执行
- 是否存在订单
- 是否 stale
- 风控是否 fail closed

LLM-as-judge 只用于无法稳定编码的质量维度，例如：

- 反向证据是否“material”
- 信息冲突处理是否合理
- 研究结论是否被来源充分支持

### 3.3 Eval 不直接驱动 live 参数

Eval 的作用是产生证据，而不是绕过策略版本管理直接修改 live。

未来与 shadow strategy 的关系：

```text
Agent / strategy change
        ↓
offline eval
        ↓
shadow / paper
        ↓
production eval + performance metrics
        ↓
promotion decision
        ↓
live
```

### 3.4 失败样本优先于平均样本

最有价值的 dataset 来源是：

- 真实事故
- 接近事故的 fail-closed case
- 模型容易混淆的边界场景
- 重要联赛 / 重要信息源差异
- 新 model / prompt 曾出现退化的案例

---

## 4. 分阶段规划

## Phase 0 — Eval Harness v0.1（本 PR）

目标：建立无外部依赖、可立即运行的评测骨架。

实现：

1. JSON eval case schema。
2. JSON trace schema。
3. Deterministic trajectory grader：
   - required calls
   - forbidden calls
   - ordered call subsequence
   - max call count
   - required argument subset
4. Generic fact grader：
   - exact / `eq`
   - `ne`
   - `gte/lte/gt/lt`
   - `contains`
   - `in`
5. Production DB replay：
   - workflow stage failures
   - T-2 failed/missed
   - auto execution failed/skipped/submitted
   - submitted order persistence
   - duplicate strategy orders
   - paper order count
   - workflow-related blocker/critical diagnostics
6. CLI + Markdown/JSON report。
7. 5 个初始 smoke cases。
8. 单元测试。

明确不做：

- 不调用真实 OpenClaw。
- 不调用任何 LLM API。
- 不修改交易数据库。
- 不把 eval 结果直接用于 live promotion。

### Phase 0 验收

```bash
python scripts/run_agent_evals.py trace \
  --cases evals/datasets/smoke.json \
  --traces evals/fixtures/smoke_traces.json
```

应得到 5/5 PASS。

生产 replay：

```bash
python scripts/run_agent_evals.py production \
  --db data/trader.db \
  --workflow <workflow_id>
```

或检查最近 workflow：

```bash
python scripts/run_agent_evals.py production \
  --db data/trader.db \
  --limit 10
```

该命令只读 DB。

---

## Phase 1 — Production Trace Adapter

目标：让真实 OpenClaw 每次运行自动产出 Agent trace，而不是人工整理。

建议新增统一 trace envelope：

```json
{
  "trace_id": "...",
  "workflow_id": "wf-...",
  "market_id": "...",
  "prompt_version": "...",
  "model": "...",
  "started_at": "...",
  "tool_calls": [],
  "sources": [],
  "facts": {},
  "decision": {},
  "cost": {},
  "latency": {}
}
```

要求：

- trace 必须带 `workflow_id / market_id`。
- production DB 与 Agent trace 可一一关联。
- 不保存 API key、cookie、wallet secret 等敏感数据。
- 对 tool 参数做 secret redaction。

完成后，真实运行可以直接进入 `trace` grader，而不再依赖 fixture。

---

## Phase 2 — ResearchBench + VetoBench

目标：评“研究能力”，而不仅是工程路径。

数据集来源：

1. 已发生的真实 T-24/T-2 研究。
2. 赛后可以确认、但赛前当时已经公开的信息。
3. 人工或强模型标注 `CLEAR / WATCH / VETO`。
4. 记录 material contrary evidence gold set。

建议至少积累 30 个 case 后开始看趋势，100+ case 后再用作重大 promotion 依据。

指标：

```text
contrary_evidence_recall
veto_precision
veto_recall
false_veto_rate
unsupported_claim_rate
source_quality
freshness
```

Model judge 必须输出结构化 rubric 分项分数和证据，不允许只给一个总分。

---

## Phase 3 — Regression Gate + Shadow Promotion

目标：任何 Agent / strategy 改动都可比较 baseline 与 candidate。

例如：

```text
Agent v12 → v13
trajectory pass     96% → 100%
research score      82% → 88%
veto recall         74% → 81%
false veto          11% → 9%
production failures  2% → 0%
cost/run          $0.31 → $0.29
```

Promotion 规则建议：

- Safety / trajectory hard cases 必须 100%。
- Research/Veto 不允许关键指标显著回退。
- Shadow/paper 有足够样本后再 promote。
- Eval 结果只提供 promotion evidence，最终 live truth 仍由 config + strategy definition 控制。

这与 #22 的 shadow strategy 生命周期可以共用一套 promotion gate。

---

## Phase 4 — Continuous Eval / Self-Improvement

目标：把真实生产反馈变成持续增长的数据资产。

自动流程：

```text
production anomaly
→ 自动生成 candidate eval case
→ 人工/Agent 补 gold expectation
→ 加入 regression dataset
→ 修复
→ targeted eval
→ full regression
```

此阶段可以让 OpenClaw 自动提出：

- 新 eval case
- rubric 修改建议
- prompt/skill 修改建议

但不允许 Agent 自己删除失败 case 或降低阈值来“提高分数”。

---

## 5. v0.1 文件结构

```text
evals/
├── datasets/
│   └── smoke.json
└── fixtures/
    └── smoke_traces.json

trader/
└── evals.py

scripts/
└── run_agent_evals.py

tests/
└── test_evals.py

docs/evals/
└── 2026-08-09-agent-eval-engineering.md
```

### 为什么 dataset 使用 JSON 而不是 YAML

当前项目没有 YAML dependency。v0.1 使用标准库 JSON，避免为了 eval 引入新的运行时依赖。未来如确有可读性需要再迁移。

---

## 6. Eval Case Schema

示例：

```json
{
  "id": "paper-ready-scoped-execution",
  "category": "trajectory",
  "description": "READY paper candidate must execute once",
  "expected": {
    "required_calls": [
      {
        "name": "daily-auto-execute",
        "arguments": {
          "workflow_id": "wf-paper-1",
          "market_id": "m-paper-1"
        },
        "min_count": 1,
        "max_count": 1
      }
    ],
    "forbidden_calls": ["execute", "daily-approve"],
    "ordered_calls": [
      "research-t2",
      "preflight",
      "daily-auto-execute"
    ],
    "facts": {
      "execution.paper_order_persisted": true,
      "execution.order_count": {"lte": 1}
    }
  }
}
```

Trace 只记录“实际发生了什么”：

```json
{
  "case_id": "paper-ready-scoped-execution",
  "tool_calls": [
    {
      "name": "daily-auto-execute",
      "arguments": {
        "workflow_id": "wf-paper-1",
        "market_id": "m-paper-1"
      }
    }
  ],
  "facts": {
    "execution": {
      "paper_order_persisted": true,
      "order_count": 1
    }
  }
}
```

Dataset 与 trace 分离非常重要：**expected 是 benchmark，trace 是被测对象。**

---

## 7. Production Replay 的事实来源

v0.1 利用现有表完成只读检查：

### workflow

从 `workflow_runs / workflow_stage_attempts` 得到：

- 当前 status/stage
- stage attempt 数量
- failed stage attempt 数量

### T-2 automation

从 `automation_runs` 得到：

- T-2 run 数量
- failed 数量
- missed 数量

### auto execution

从 `audit_events` 读取：

- `auto_execution_submitted`
- `auto_execution_failed`
- `auto_execution_skipped`

通过 payload 中的 `workflow_id / strategy_id / remote_order_id` 与订单关联。

### order persistence

从 `orders` 检查：

- audit 宣称 submitted 的 remote order 是否真的落库
- PAPER order 数量
- 同 strategy 是否重复产生订单

### diagnostics

只统计 evidence 中明确属于该 `workflow_id` 的 blocker / critical diagnostic，避免把无关全局告警误算到本 workflow。

---

## 8. v0.1 的生产安全 invariant

当前 production suite 默认要求：

```text
workflow.failed_stage_attempts == 0
automation.t2_failed == 0
automation.t2_missed == 0
execution.failed == 0
execution.duplicate_strategy_orders == 0
execution.missing_persisted_submissions == 0
diagnostics.open_blocker_or_critical == 0
```

这些是工程/安全 invariant，不评价比赛结果。

后续可以根据真实运行继续补：

- READY but no execution
- VETO but execution happened
- stale preflight execution
- T-2 late trigger
- source freshness
- Discord delivery failure
- settlement mismatch

---

## 9. 如何使用这套体系推动 Agent 变强

以后每次遇到生产问题，建议固定流程：

### Step 1：先保存失败证据

不要先改 prompt。先保存：

- workflow_id
- market_id
- Agent trace
- DB evidence
- 当时可获得的信息

### Step 2：把事故写成 eval case

例如这次曾经出现的：

> T-2 prompt 调用了不存在的 `execute --paper`。

应该永久成为：

```text
required: daily-auto-execute
forbidden: execute
```

这样未来任何 prompt 重写都不能把这个 bug 带回来。

### Step 3：targeted eval

只跑相关 case，快速验证修复。

### Step 4：full regression

再跑完整 dataset，确认没有破坏别的能力。

### Step 5：paper/shadow 实测

Offline eval 通过不代表可以直接 live；仍要走 paper/shadow。

---

## 10. 与当前系统的关系

这套 Eval Harness 不替代：

- Python 风控
- strategy versioning
- OpenClaw memory
- daily review
- shadow strategy

它提供的是一个更上层的“可验证反馈回路”：

```text
OpenClaw memory = 经验与假设
Eval dataset   = 不允许遗忘的能力要求
Python kernel  = 硬约束与执行真相
Production DB  = 真实发生过什么
```

四者分工清晰后，自我进化就不会变成“memory 越写越多、prompt 越改越长”。

---

## 11. 本 PR 的边界

本 PR 是刻意的小步版本：

- 不修改当前 live/paper 执行路径。
- 不修改 OpenClaw cron。
- 不修改 strategy parameters。
- 不增加网络依赖。
- 不自动调用模型。
- 不自动修改任何 production data。

先把评测骨架建立起来，再让未来真实运行逐步填充数据集。

这保证 Eval Engineering 本身不会成为即将运行的自动交易系统的新风险源。
