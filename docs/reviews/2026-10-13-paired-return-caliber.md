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
- `normalized_net_return()`：payout 行按策略 payload `limit_price` 只读重算为 net（win=1−lp / loss=−lp）；net 行原样透传；provenance 缺失/未知/冲突行 normalized 返回 **None（fail-closed）**，不进入任何净口径统计，以 `caliber_invalid_reasons` 暴露残余不确定性，**不编造数值**。
- `PairRow` 新增 `*_writer_semantics` 与 `*_decision_return_normalized` 字段；**raw 原值字段原样保留**供审计；`realized_pnl`（真实现金口径）完全不动。
- `compute_group_metrics` 改用 normalized 收益。

口径三分（要求 4）：模拟决策收益 = normalized net/share（本修复）；真实现金收益 = `realized_pnl / executed_cost`（未触碰）；反事实收益 = 不在本 PR 构造（PR-B 范围，且需真实赛前报价假设）。

防晋升护栏（要求 5）：paired 晋升门控新增 `return_caliber_complete` 硬检查（口径不完整即 HOLD）；**任何 lifecycle 写路径 / 交易参数零改动**，READY 仍为人工审核状态（delta 数值变化仅反映口径修正）。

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
- net 透传、unknown 返回 None（fail-closed，不入统计）
- **49/20/42 生产形态回归 fixture**（缩比 16/7/14 + 37 行）：混合 cohort 归一化后 producer-invariant（baseline_norm == shadow_norm，delta=0）、raw 保留 1/0、显式算术对照（raw 4.15 vs normalized −9.45）

全量：`test_paired_return_caliber + test_paired_evaluator + test_paired_promotion_gate` = **69 passed（v3 后）**。

## 5. 复现

```bash
cp data/trader.db /tmp/trader-caliber-eval.db
# 副本中将 1.2.0/1.3.0 lifecycle 临时置 shadow（生产库不接触）
# 运行 docs/reviews/2026-10-13-paired-return-caliber-before-after.json 中 repro 命令
```


## 2b. 复审整改（2026-10-13 15:20，P0-1/P0-2/P1-1/P1-2 全项）

- **P0-1 fail-closed**：`normalized_net_return` 对 unknown/conflict provenance、缺失或非法（NaN/越界）limit_price 一律返回 **None**；`compute_group_metrics` 只用双侧均有效的 pair 计算统计，**无效 pair 从所有统计与分母中剔除**（绝不静默回填原值）；`GroupMetrics` 新增 `caliber_total/valid/invalid/invalid_reasons/coverage`；`evaluate_paired` 在口径不完整时写 `return_caliber_incomplete` evidence gap。
- **P0-2 gate 防误判**：`paired_promotion_gate` 新增硬检查 **`return_caliber_complete`**（任何无效 pair → HOLD）。生产库 dry-run（副本）：
  - V1.2：n=111，valid=111，invalid=0，coverage=1.0；`cumulative_non_regression` 旧(raw)=False → 新(normalized)=True；gate outcome=HOLD（因缺 eval evidence，与口径无关）
  - V1.3：n=46，valid=46，同上
  - **注入验证**：抹去 1 行 provenance → valid=110/111（reasons=`unknown_semantics:1`，coverage=0.991，分母=110），`return_caliber_complete=False` → **HOLD**（blocking reasons 含 `return_caliber_complete`）
- **P1-1**：非 dict JSON（`[]`/`null`/`"text"`/`123`）→ unknown 不抛异常；双 provenance 同真 → `conflict`（不猜 writer），全部 fail-closed 剔除并有测试覆盖。
- **P1-2**：fixture 的 baseline `execution_status` 改为按 cohort 矩阵写入（16 paper_settled/payout + 7 paper_settled/net + 14 not_executed/net），并逐组断言 producer×status counts。
- 归一化分母（生产库）：V1.2 total/valid/unknown/missing_price/conflict = 111/111/0/0/0；V1.3 = 46/46/0/0/0。历史行全部有 provenance，口径完整。
- 测试：套件 **69 passed（v3 后）**（含新增 malformed/conflict/fail-closed/注入用例）。

## 复现（gate dry-run）

见 `docs/reviews/2026-10-13-paired-return-caliber-before-after.json` 的 `gate_dry_run` 节。

## 2c. 第三轮整改（v3，2026-10-13 16:05）

- **序列化 blocker**：`GroupMetrics.to_dict()` 补齐 `caliber_total/valid/invalid/invalid_reasons/coverage` + 新增 `metrics_status`；经 `PairedEvaluationResult.to_dict()` 与 `PairedEvidenceBundle.to_dict()`（`paired_metrics.overall`）透传至全部持久化 JSON。
- **0/N 边界**：`metrics_status="unavailable"`（0 有效样本时），JSON 永不把占位 0.0 表述为真实零收益；`pair_count`（原始配对数）与 `overall.sample_count`（净口径有效分母）差异已文档化并加断言。
- **NET 透传 finite 校验**：net 行 as_recorded 非 finite → None；口径说明对齐——价格质量校验（limit_price）适用于 payout→net 转换，net 行自身仅做 finite 校验，code/docs/tests 三方一致。
- **完整 Eval 下门控行为**：新增测试 `full_eval_evidence_gate_caliber_diff`——Eval 证据全绿时，口径完整 → READY_FOR_HUMAN_REVIEW；单行无效 → HOLD（`return_caliber_complete`）。取代此前"口径修正单独不可能翻 READY"的绝对化表述：口径完整性在 Eval 全绿时**可以**决定 READY 与否，但 READY 始终是人审状态、非自动晋升。
- 测试 **68 passed**（+4 契约/边界用例）。
