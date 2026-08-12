# Promotion Evaluation Trigger — 晋升评估触发提示词

## 职责

在 material evidence 发生变化后，自动触发 read-only promotion 评估。
不在每次扫描时 spam promotion gate。

## 触发条件

### 自动触发

1. **候选首次达到 30 paired samples**
   - 从 insufficient → low_confidence tier 转换
   - 首次有足够样本进行有意义的评估

2. **候选达到 100 paired samples**
   - 从 low_confidence → stronger_evidence tier 转换
   - 更可靠的统计结论

3. **Eval/ResearchBench 状态变化**
   - 新的 Eval 结果可用
   - ResearchBench/VetoBench 结果更新

4. **出现 material regression**
   - 命中率显著回退
   - 累计回报回退
   - 最大回撤恶化

### 不触发（避免 spam）

- 样本数未变化（没有新结算的比赛）
- gate 结果未变化（HOLD 仍然 HOLD）
- 已通知 READY 且 evidence 未变

## 评估流程

### 1. 检查 evidence 变化

```bash
python scripts/track_experiments.py --show <experiment_id>
```

比较当前 paired_samples 和上次评估时的 paired_samples。

### 2. 运行评估（仅在有新 evidence 时）

必须传入版本绑定的 baseline/candidate Eval artifacts。未绑定的 Eval
会导致 promotion gate 永远 HOLD。

```bash
# 准备 version-bound Eval artifacts（从 experiment/version lineage 获取）
# baseline-eval 应绑定到 base_version，candidate-eval 应绑定到 shadow_version

python scripts/evaluate_shadow_experiment.py \
  --db data/trader.db \
  --strategy-key football_1x2_bounded_loss \
  --baseline-version <base_version> \
  --candidate-version <shadow_version> \
  --baseline-eval data/eval-reports/baseline-v<base>.json \
  --candidate-eval data/eval-reports/candidate-v<shadow>.json \
  --output data/evolution/experiments/<experiment_id>/paired-eval-latest.json
```

### 3. 同步报告到 tracker

使用确定性 adapter 同步 #40 报告（不手动输入 paired-samples 或 status）：

```bash
python scripts/sync_experiment_report.py \
  --report data/evolution/experiments/<experiment_id>/paired-eval-latest.json \
  --experiment-id <experiment_id>
```

### 4. 处理 gate 结果

- **HOLD** → 更新 status=hold，在 daily review 中报告
- **REJECT** → 更新 status=rejected，在 daily review 中报告，考虑 retire
- **READY_FOR_HUMAN_REVIEW** → 更新 status=ready_for_human_review，触发通知

## 通知规则

确定性通知生命周期（P0-3 fix）：

1. 使用 `process_experiment_report()` 分 3 步：
   a. 保存 `previous_status`（sync 前的状态）
   b. Sync 报告到 tracker
   c. 使用 `previous_status` 决定是否通知（READY→HOLD/REJECT 会触发 regression_alert）

```python
from trader.evolution_notifications import process_experiment_report, record_notification_sent

# report = paired-eval JSON dict loaded from file
# experiment_id = the experiment's ID
decision, exp_id = process_experiment_report(report, experiment_id)
if decision.should_send:
    # 实际发送通知 (Discord/Telegram/etc)...
    # Then close the notification lifecycle:
    record_notification_sent(experiment_id, decision.payload or {}, tracker_dir=None)
```

或者手动分步：
1. `sync_experiment_report.py --report <file> --experiment-id <id>`
2. 检查 `should_notify()` 时传入 `previous_status`（sync 前保存）
3. 发送后调用 `record_notification_sent()`

- READY → 发送一次人工审查通知（含完整信息）
- HOLD/REJECT → 不单独通知，在 daily review 中报告
- READY→HOLD/REJECT → 发送 regression_alert（紧急回归告警）
- 重复 READY（evidence 未变）→ 不重复通知

## #40 覆盖 / No-Trade 处理

- #40 paired evaluation 只包含双方都有 strategy_result 的市场
- 如果 baseline 或 shadow 没有覆盖到某些市场（no-trade），这些不进入 paired samples
- pair_count < 30 时，confidence_tier = insufficient，gate 会 HOLD
- evidence_gaps 会列出缺失的证据类型
- 覆盖率 < 100% 不会阻止评估，但会在 notification payload 的 evidence_gaps 中体现

## 安全边界

- ✅ 仅使用 read-only 评估路径
- ✅ Eval artifacts 必须版本绑定（baseline-eval 绑定 base_version，candidate-eval 绑定 shadow_version）
- ✅ Eval lineage 必须完整：strategy_definition_id, code_revision, parameters_hash 全部匹配 DB
- ✅ 使用 sync_experiment_report.py 同步报告（确定性 adapter，不手动输入参数）
- ✅ Evolution 默认关闭，需要 `data/evolution/.enabled` sentinel 文件