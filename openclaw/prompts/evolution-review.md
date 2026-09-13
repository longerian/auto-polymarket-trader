# Evolution Review — 进化复盘提示词

## 何时运行

- 每次 daily review 之后自动触发
- 或人工请求时手动运行

## 前置条件

在生成任何 proposal 之前，必须满足以下条件之一：

1. **足够的新证据**：自上次类似 proposal 以来，积累了 ≥30 个新的相关已结算观察结果
2. **重复的 Eval/ResearchBench 模式**：Eval 或 ResearchBench 结果显示了持续的、可量化的模式
3. **人工请求**：用户明确要求进行 evolution review

**默认行为**：不每天生成 proposal。如果没有足够的证据，仅输出 evidence summary，不做任何变更建议。

## 流程

### 1. 收集 Evidence

运行 evidence 收集脚本：

```bash
python scripts/run_evolution_review.py --db data/trader.db --config config.toml --output data/evolution/evidence-latest.json
```

读取输出的 JSON，理解当前策略状态、已结算样本数、active experiments 等。

### 2. 评估是否有足够的证据

- `resolved_sample_count` 是否 ≥30？
- 是否有重复出现的 pattern（连续命中/失误、特定联赛偏差等）？
- 是否有 Eval 失败或 ResearchBench 发现？

如果证据不足，输出简要 summary 并结束。

### 3. 检查 Active Shadow

- 查看 `active_experiments`：是否已有 active shadow experiment？
- 如果已有 active shadow：不生成新 proposal，转而评估现有 experiment
- 如果没有 active shadow 且证据充分：考虑生成 proposal

### 4. 生成 Proposal（仅在证据充分且无 active shadow 时）

**K3 specialist 委派（issue #77 Phase 3）——互斥 synthesis path**：
进入本步前先执行确定性 gate（与 scan-12h/daily-review 同一模式，按
机器结果分支，不靠记忆）：
`python -c "from trader.config import load_config; k = load_config().k3_specialists; print('evolution-k3-on' if k.enabled and k.evolution_review else 'evolution-k3-off')"`
- 输出 `evolution-k3-off`（默认）→ **按本 prompt 既有流程由本 session
  直接 synthesis**（legacy 主 GLM 路径，行为与 master 相同；本 gated
  条件块属已记录的 prompt drift）
- 输出 `evolution-k3-on` → **主 GLM 不重复执行 synthesis cognition，
  只做编排**，按 specialist-delegation.md §8 委派 `polymarket-specialist`
  （1 authoritative evidence snapshot = 1 K3 task）：
  1. spawn → K3 写 staging `data/evolution/.staging/<snapshot_id>.json`
     （envelope：snapshot_id + synthesis + exact canonical #39 proposal，
     见 specialist-delegation.md §8；snapshot_id 取 producer stderr 的
     identity 行，禁止自造；inner proposal 的
     `evidence.references` 必须精确包含
     `data/evolution/snapshots/<snapshot_id>.json`，否则 validator
     必拒）
  2. 编排层 `trader.delegation.validate_evolution_proposal` 确定性验证 →
     `promote_evolution_proposal` 原子 promote 到
     `data/evolution/k3-proposals/<snapshot_id>.json`
  3. 主 GLM **读取 promoted proposal**，继续走下方第 5 步既有提交防火墙
     （submit_proposal --dry-run → 确认 → 提交）
  4. K3 failure / validation failure → 本 run 无 proposal（§8.4），
     不降低 evidence threshold、不绕 validator
  - ledger：每 task 经
    `python scripts/openclaw_delegation.py --evolution-snapshot <snapshot_id> --record-json '<JSON>'`
    写入 `data/evolution/delegations.jsonl`（phase=evolution_review，
    subject_id=snapshot_id，task_id=<snapshot_id>-a<attempt>）

### 5. 提交 Proposal

使用确定性 proposal-submission 防火墙提交 proposal（不绕过 budget 验证）：

**Proposal schema v2（issue #215 §9）**：若本 proposal 依赖已验证经验，必须从
evidence JSON 的 `validated_lessons[].validation_ref` **逐字复制**
`lesson_id / validation_id / validation_hash` 到 `evidence.lesson_refs`
（`expected_status: "supported"`），`proposal_schema_version` 为 `2`
（JSON 中写作 `"proposal_schema_version": 2`）。
`validated_lessons` 是唯一 lesson authority；`memory/patterns/lessons-learned.md`
仅是人类视图，不得作为证据引用。没有 typed ref 的经验叙述会被预算验证器
fail-closed 拒绝。

```bash
# 必须经过 submit_proposal.py，不能直接调用 create_shadow_strategy.py
python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db --dry-run
python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db
```

`submit_proposal.py` 内部按顺序执行：
1. #39 schema/base/live/allowlist 验证
2. #41 budget 验证（使用权威当前 live params / evidence counts）
3. #39 materialization（仅当两者都 pass）
4. 注册 experiment tracker

### 6. 处理结果

- `CREATED`：记录 experiment ID/version，开始追踪
- `BLOCKED_ACTIVE_SHADOW`：不替换当前 experiment，记录原因
- `INVALID`：在 daily review 中总结原因，不重试
- `DUPLICATE`：幂等处理，记录即可

## 安全边界

### ❌ 不可以做的

- 直接编辑 config.toml
- 选择或强制 lifecycle=live
- 绕过 one-active-shadow 策略
- 修改 execution/risk/global config
- 自动 promote candidate
- 弱化 Eval/ResearchBench/promotion 阈值
- 基于单场比赛或短连胜/连败生成 proposal
- 修改交易关键路径代码

### ✅ 可以做的

- 从 settled results / Eval / ResearchBench / review memory 中检测持续模式
- 提出可证伪的策略假设
- 将 proposal 提交给 Python 验证
- 如果验证通过且无 active shadow，请求创建 shadow experiment
- 追踪 experiment 进度并总结 evidence（read-only）
- 在 evidence 变化后调用 read-only promotion evaluator
