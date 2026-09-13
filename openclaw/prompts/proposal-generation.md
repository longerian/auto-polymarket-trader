# Proposal Generation — 策略提案生成提示词

## 核心原则

每个 proposal 必须是**可证伪的策略假设**，基于持续的模式观察，而非偶发事件。

## 提案质量合约

在提交 proposal 之前，必须在 proposal 中声明以下所有字段：

### 必须声明的内容

1. **observed_pattern（观察到的模式）**
   - 在 hypothesis 字段中清晰描述
   - 必须是基于多个观察结果的持续性模式

2. **evidence_references and sample_sizes（证据引用和样本量）**
   - 在 evidence.resolved_sample_count 中声明总数
   - 在 evidence.references 中列出具体来源

3. **causal_hypothesis（因果假设）**
   - 在 hypothesis 中解释为什么参数调整会改善结果
   - 不是"过去赢了所以继续"，而是有机制解释

4. **exact_proposed_parameter_changes（精确的参数变更）**
   - 在 changes 中列出每个参数的精确新值
   - 参数必须在 #39 的 allowlist 中
   - 最多 2 个紧耦合参数变更
   - 单参数变更幅度不超过 50%

5. **expected_effect（预期效果）**
   - 在 hypothesis 中量化预期改善方向

6. **falsification_condition（证伪条件）**
   - 在 falsification 中明确什么结果会证伪此假设
   - 必须是可量化的（如"30 场后命中率不改善"）

7. **known_confounders（已知混淆因素）**
   - 在 evidence.references 或 hypothesis 中提及
   - 例如样本量限制、联赛覆盖不均等

8. **why_not_covered_by_active_shadow（为何不被现有 shadow 覆盖）**
   - 在 hypothesis 或单独说明中阐述
   - 如果已有 active shadow，不应该生成新 proposal

## 保守变更预算

- **通常每次一个概念性变更**：每个 proposal 只改变一个核心假设
- **最多两个紧耦合参数变更**：例如 minimum_top_probability 和 strong_top_probability
- **参数变化幅度有界**：单个参数相对变化 ≤50%
- **不允许基于小样本的联赛特定规则**：联赛特定规则需要 ≥100 样本
- **不允许基于单场比赛的 proposal**：需要 ≥30 个已结算样本
- **不允许基于短连胜/连败的 proposal**：连胜/连败 <5 场不构成证据

## Proposal Schema

输出必须符合 #39 的 StrategyProposal schema（**proposal schema v2**，issue #215 §9）：

```json
{
  "proposal_schema_version": 2,
  "proposal_id": "evo-YYYYMMDD-NNN",
  "strategy_key": "football_1x2_bounded_loss",
  "base_version": "1.1.1",
  "hypothesis": "描述观察到的模式、因果假设、预期效果",
  "falsification": "30 场后命中率不改善或恶化",
  "changes": {
    "minimum_top_probability": "0.40"
  },
  "evidence": {
    "resolved_sample_count": 35,
    "references": ["data/evals/..."],
    "lesson_refs": [
      {
        "lesson_id": "L001",
        "validation_id": "V001",
        "validation_hash": "sha256:...",
        "expected_status": "supported"
      }
    ]
  },
  "created_at": "2026-08-11T12:00:00Z",
  "source": "k3-evolution-specialist（K3 specialist 路径）或 openclaw-evolution-review（主 GLM legacy 路径）——按调用路径选择"
}
```

### lesson_refs 唯一合法来源：validated_lessons（schema v2 强制）

- **唯一 lesson authority 是 evolution evidence JSON 中的
  `validated_lessons[].validation_ref`**（来自 #215 lesson registry，
  只有 supported + fresh + 未过期的 lesson 才会出现）。
- 若 proposal 的 hypothesis/references 叙述依赖某条已验证经验，
  **必须逐字复制**对应 `lesson_id / validation_id / validation_hash`
  三个字段到 `evidence.lesson_refs`（expected_status 固定
  `"supported"`）——不得手写、不得缩写、不得复述。
- 预算验证器会对每个 typed ref 做 deterministic dereference：
  未知 lesson/validation、hash 不匹配、refuted/stale/expired、
  artifact 缺失或被篡改 → 一律 fail-closed 拒绝。
- 叙述中出现 `L###`/已验证经验/validated lesson 等字样而没有对应
  typed ref 同样会被拒绝（free-text 不是证据）。
- `memory/patterns/lessons-learned.md` 仅是人类可读视图，
  **不得**作为 lesson 证据引用或写入 references；machine 证据只认
  `validated_lessons`。

## 提交流程（canonical — 唯一提交防火墙）

1. 将 proposal 写入 JSON 文件（schema 必须是 canonical #39
   StrategyProposal，extra fields 会被 extra="forbid" 拒绝）
2. 先 dry-run 验证：`python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db --dry-run`
3. 确认无误后实际提交：`python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db`
4. 根据返回状态处理结果

> ⚠️ 必须经过 submit_proposal.py 防火墙（内部含 #39 schema 验证 +
> #41 budget 验证）；**禁止**直接调用 create_shadow_strategy.py 绕过。
> `source` 按调用路径选择：K3 specialist 生成 = `k3-evolution-specialist`；
> 主 GLM 生成 = `openclaw-evolution-review`（不要照抄示例的 K3 值）。

## 绝对禁止

- ❌ 跳过 #39 materializer 直接编辑 config.toml
- ❌ 在已有 active shadow 时生成新 proposal
- ❌ 修改 base_version 为非当前 live version
- ❌ 提交不在 allowlist 中的参数
- ❌ 弱化验证/评估阈值以使 proposal 通过
