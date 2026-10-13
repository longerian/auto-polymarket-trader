# PR：配对评估收益口径归一化（Issue #389 第一阶段小修复）

**性质**：评估层只读归一化 + 回归测试。无生产代码行为变更（paired evaluator 仅用于评估/审核报告）、无 DB 写入、无策略晋升/淘汰/参数变更。**不包含 PR-B 反事实分析**。

## 1. 问题（PR-A 已证实，见 master `docs/reviews/2026-10-13-strategy-quality-audit-pr-a.md`）

`strategy_results.decision_return_per_share` 有两个 writer、两种口径：

| writer | provenance | 口径 |
|---|---|---|
| `scripts/paper_settle.py` | `payload_json.paper_trading=1` | payout/share：win=1.0、loss=0.0 |
| `trader/settlement.py` | `payload_json.not_cash_pnl=1` | net/share：win=1−lp、loss=−lp（含 `paper_settled` 状态行——`execution_status` 不能判别 writer） |

`trader/paired_evaluator.py` 直接对混合行求和，产生 V1.2 −30.96、V1.3 −18.12 的**虚假 delta**。

## 2. 修复（本 PR）

- `infer_writer_semantics()`：按 `strategy_results.payload_json` provenance 判别 writer（不看 execution_status）。
- `normalized_net_return()`：payout 行按策略 payload `limit_price` 只读重算为 net（win=1−lp / loss=−lp）；net 行原样透传；provenance 缺失行保留原值并以 `unknown` 标签暴露残余不确定性，**不编造数值**。
- `PairRow` 新增 `*_writer_semantics` 与 `*_decision_return_normalized` 字段；**raw 原值字段原样保留**供审计；`realized_pnl`（真实现金口径）完全不动。
- `compute_group_metrics` 改用 normalized 收益。

口径三分（要求 4）：模拟决策收益 = normalized net/share（本修复）；真实现金收益 = `realized_pnl / executed_cost`（未触碰）；反事实收益 = 不在本 PR 构造（PR-B 范围，且需真实赛前报价假设）。

防晋升护栏（要求 5）：本修复不触碰 `promotion_gate` / 任何 lifecycle 写路径；评估入口与输出契约不变（delta 数值变化仅反映口径修正）。

## 3. 修复前后对照（生产库 `data/trader.db` 只读副本，2026-10-13 14:50）

配对加载前将副本中 retired 的 V1.2/V1.3 定义临时置 shadow（仅为通过评估器校验；**生产库零接触**）。

| 指标 | V1.2 (1.1.1→1.2.0) | V1.3 (1.1.1→1.3.0) |
|---|---|---|
| n | 111 | 46 |
| baseline writer 混合 | 49 payout + 62 net | 29 payout + 17 net |
| **raw** baseline/shadow/delta | 31.05 / 0.09 / **−30.96** | 20.61 / 2.49 / **−18.12** |
| **normalized** baseline/shadow/delta | 0.09 / 0.09 / **0.00** | 2.49 / 2.49 / **0.00** |

解释：配对定义下 baseline 与 shadow 在同机会上命中完全一致（delta 命中率=0），故 net 口径下累计差恒为 0——**提高门槛并不改变被配对机会集内的单场结果**（两版本同价同命中）。真实差异只能来自"被过滤的机会"（shadow-only/baseline-only 反事实），属 PR-B。此前的负 delta 全部是 mixed-writer 伪影。

## 4. 测试

`tests/test_paired_return_caliber.py`（9 项）：

- writer 判别：paper_trading / not_cash_pnl / execution_status 不可判别 / 缺失与坏 payload → unknown
- payout→net 重算（win@0.94→0.06；loss→−0.94；缺 limit_price 不编造）
- net 透传、unknown 保留原值
- **49/20/42 生产形态回归 fixture**（缩比 16/7/14 + 37 行）：混合 cohort 归一化后 producer-invariant（baseline_norm == shadow_norm，delta=0）、raw 保留 1/0、显式算术对照（raw 4.15 vs normalized −9.45）

全量：`test_paired_return_caliber + test_paired_evaluator + test_paired_promotion_gate` = **64 passed**。

## 5. 复现

```bash
cp data/trader.db /tmp/trader-caliber-eval.db
# 副本中将 1.2.0/1.3.0 lifecycle 临时置 shadow（生产库不接触）
# 运行 docs/reviews/2026-10-13-paired-return-caliber-before-after.json 中 repro 命令
```
