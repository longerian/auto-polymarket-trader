# Experiment Tracking — 实验追踪提示词

## 职责

OpenClaw 负责追踪 active shadow experiment 的进度，并在 evidence 发生重大变化时触发评估。

## 追踪状态

使用 experiment tracker CLI 查询当前状态：

```bash
python scripts/track_experiments.py --list
python scripts/track_experiments.py --show <experiment_id>
```

### 关键状态字段

- **experiment_id / proposal_id**：实验标识
- **base_version / shadow_version**：版本对照
- **hypothesis / falsification**：假设和证伪条件
- **paired_samples / sample_tier**：配对样本数和置信层级
- **status**：当前状态
  - `collecting` — 收集数据中
  - `hold` — 评估结果不够充分
  - `rejected` — 评估发现严重回退
  - `ready_for_human_review` — 达标，等待人工审查
  - `retired` — 实验结束（未 promote）
  - `promoted` — shadow 已人工 promote 为 live

### 样本置信层级

| 层级 | 样本数 | 含义 |
|---||---|
| insufficient | <30 | 证据不足，继续收集 |
| low_confidence | 30-99 | 初步证据，谨慎对待 |
| stronger_evidence | ≥100 | 较强证据 |

## 更新实验状态

在 evidence 收集或评估后，使用确定性 adapter 同步 #40 报告：

```bash
# 从 #40 paired evaluation 报告同步（推荐路径）
python scripts/sync_experiment_report.py \
  --report data/evolution/experiments/<id>/paired-eval-latest.json \
  --experiment-id <id>
```

手动更新（仅在无 #40 报告时）：

```bash
python scripts/track_experiments.py update <experiment_id> \
  --paired-samples 45 \
  --status collecting
```

## 触发 Promotion 评估

在以下 evidence 里程碑变化时，自动调用 read-only promotion evaluator：

1. **候选达到 30 paired samples** — 初步评估
2. **候选达到 100 paired samples** — 更强证据评估
3. **Eval/ResearchBench 状态变化** — 新的评估结果
4. **出现 material regression** — 检测回退

### 评估命令

必须传入版本绑定的 baseline/candidate Eval artifacts：

```bash
python scripts/evaluate_shadow_experiment.py \
  --db data/trader.db \
  --strategy-key football_1x2_bounded_loss \
  --baseline-version 1.1.1 \
  --candidate-version 1.2.0 \
  --baseline-eval data/eval-reports/baseline-v1.1.1.json \
  --candidate-eval data/eval-reports/candidate-v1.2.0.json
```

退出码约定：0=评估完成；3=SKIP（candidate lifecycle 非 shadow/paper 或定义不在 DB，
属可预期状态、非失败，编排侧不应当错误上报；处置见
`scripts/close_retired_experiments.py`）；其余非零=失败。

### 评估频率控制

不在每次扫描时都运行 gate 评估。只在上述里程碑触发。
如果 gate 结果未变化（HOLD 仍然是 HOLD 且样本数未变），不重复运行。

## 处理评估结果

- **HOLD**：在 daily review 中报告，不单独通知
- **REJECT**：在 daily review 中报告，考虑 retire experiment
- **READY_FOR_HUMAN_REVIEW**：触发通知（见 `evolution-notifications` 逻辑）