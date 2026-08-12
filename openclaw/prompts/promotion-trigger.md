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

使用确定性 conformance pipeline——OpenClaw 只传入 version 和 experiment_id，
不传入 Eval scores 或 candidate-eval JSON。Pipeline 自动生成 baseline/candidate
conformance Eval artifacts 并调用 #40 paired evaluator。

```bash
python scripts/run_conformance_pipeline.py \
  --db data/trader.db \
  --strategy-key football_1x2_bounded_loss \
  --baseline-version <base_version> \
  --candidate-version <shadow_version> \
  --experiment-id <experiment_id> \
  --output-dir data/evolution/experiments/<experiment_id>/
```

⚠️ 不要手动传入外部 candidate-eval JSON。Conformance pipeline 自己调用
`run_candidate_eval.py` 生成确定性的 Eval artifacts（包含策略决策输出和
 provenance hashes），然后调用 #40 paired evaluator。

### 3. 处理 gate 结果 + 同步 + 通知（单一路径）

⚠️ 使用 `process_experiment_report()` 作为唯一路径——它会先保存 previous_status，
然后同步报告到 tracker，最后决定是否通知。不要在调用前手动 sync。

```python
from trader.evolution_notifications import process_experiment_report, record_notification_sent

# report = paired-eval JSON dict loaded from file
# experiment_id = the experiment's ID
decision, exp_id = process_experiment_report(report, experiment_id)
if decision.should_send:
    # 实际发送通知 (Discord/Telegram/etc)...
    # Then close the notification lifecycle:
    record_notification_sent(experiment_id)
```

- READY → 发送一次人工审查通知（含完整信息）
- HOLD/REJECT → 不单独通知，在 daily review 中报告
- READY→HOLD/REJECT → 发送 regression_alert（紧急回归告警）
- 重复 READY（evidence 未变）→ 不重复通知

**不要**在 `process_experiment_report()` 之前手动调用 `sync_experiment_report.py`——
那会导致 previous_status 被覆盖，READY→HOLD/REJECT 回归检测失效。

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