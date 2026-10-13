# PR-B 正式分析 v2.1：提高筛选门槛的增量价值（2026-10-13，按两轮审核整改）

工件（同 commit）：`scripts/prb_analysis.py` + `docs/reviews/prb-analysis.json` + `tests/test_prb_quote_validation.py`（14 项测试）。输入摘要：db sha256 `ae86483a…191ca1`；复现：`python scripts/prb_analysis.py --db <trader.db> --out prb-analysis.json`。

## 整改对照（P0-A / P0-B / P1）

- **P0-A 符号**：机器 JSON 同时输出 `foregone_baseline_filtered_net`（正 = baseline 被放弃的利润）与 `candidate_minus_baseline_incremental`（= 配对 Δ，负 = 候选放弃价值）；两个方向各有单测（过滤盈利→负增量、过滤亏损→正增量）
- **P0-A 配对对账**：前向窗口配对按 result-backed / resolution-only / baseline-only 分类——V1.2 窗口：result-backed **111**（= Stage-1 结果表配对数）、**market_resolved_result_row_missing** 35（市场已有赛果、strategy_results 行未同步，**非未结算**——已核实仅 1 条此类行在本宇宙外）、baseline_only_candidate_no_row 10；V1.3：**46** / 67 / 2。差异原因：本宇宙限定 RESOLVED+PIT+映射验证，Stage-1 用 strategy_results 表含未同步行，as-of 不同，已在 JSON asof_note 说明
- **P0-B 配对检验**：共同宇宙（baseline 接受 + PIT 有效 + 已结算 + 映射验证 = **802 决策 / 317 市场**，剔除 29 未验证 + 5 无结算）上构造逐市场 Δ = 候选利润 − baseline 利润（候选 abstain → 利润 0，no-trade 与零收益下注语义分开），市场同步配对 cluster bootstrap
- **P1**：validate_quotes 强制 outcome 集合**恰好** {home,draw,away}（第四 outcome 拒绝，含测试）；hyp_pnl 断言 BUY/单一 covered/有限 lp/有效结算，否则 unknown；ROI=Σpnl/Σcost（traded-only 条件口径，与组合口径分开）+ fee 1% + fill-at-ask 敏感性；无法重建指标显式 N/A（回撤路径、市场热门 alpha）

## 结果

**前向窗口（观测实验内，配对 Δ = 候选 − baseline，95% CI 为市场配对 bootstrap）**

| | Δ 点估计 | 95% CI | 放弃的 baseline 利润 | 保留集窗口 ROI（fee 0 / fee 1%） |
| --- | --- | --- | --- | --- |
| V1.2 | **−1.61** | [−4.98, +1.79] | +1.61（10 abstain） | +2.2% / +1.2% |
| V1.3 | **−0.14** | [−1.71, +1.29] | +0.14（2 abstain） | +16.9% / +15.9% |

**全期回溯重放（retrospective hypothetical，同一宇宙 802/317）**

| | abstain | Δ 点估计 | 95% CI | fresh≤6h 子集 Δ |
| --- | --- | --- | --- | --- |
| V1.2 | 60 | **−2.65** | [−13.09, +7.31] | −0.25 [−6.26, +5.58] |
| V1.3 | 24 | **−3.61** | [−12.08, +3.78] | **+0.17** [−3.25, +3.47]（**方向相反，见下**） |

- 回溯 ROI（traded-only）：V1.2 保留集 −1.8%（fee 1% −2.8%、fill-at-ask −1.8%）；V1.3 −1.9%
- baseline 家族：802 决策净 −5.80（cluster 均值 −0.0106）——**数据不足以确认显著偏离零，不能排除实质正/负期望**（措辞已按审核修正）

**⚠️ 新鲜度方向反转披露（第二轮审核要求）**：V1.3 全期回溯 fresh≤6h 子集 Δ=+0.17，与全期主样本 Δ=−3.61 **方向相反**——全期负值主要由 stale（>6h）报价决策驱动；机器 JSON `fresh_vs_full_direction.opposite_direction=true` 自动标记。V1.2 无此反转（全期 −2.65 / fresh −0.25，同向）。这进一步削弱任何方向的强结论。

**ROI 口径声明**：全部 ROI 为**每条机会买入一份的模拟口径**（traded-only Σpnl/Σcost），未结合真实风险预算加权、同场 T24/T2 资金复用、成交/流动性约束与 bankroll 效应，**不构成投资组合实际收益率**（机器 JSON 每项 roi 附 interpretation 字段）。

**数据库一致性快照**：读取时点各表 rows+max_rowid 已写入 JSON `input_digest.db_consistency_snapshot`；生产库接受日常自动化写入，摘要仅对同一 db 状态可复现。

## 结论（证据边界内，最终判定 INCONCLUSIVE）

1. 四个口径（前向×2、回溯×2）的 Δ 点估计**全部为负**（V1.2 −1.61/−2.65，V1.3 −0.14/−3.61）——方向一致：门槛提高放弃的 baseline 利润大于任何保留集差异
2. **所有 95% CI 均跨零**：无法在统计上确认门槛造成损失，也无法确认创造价值——INCONCLUSIVE
3. 保留集在前向窗口有正 ROI（+2.2%/+16.9%），但那是窗口行情所致，与门槛无关（保留集 Δ=0 构造性）
4. 证据边界不变：假设限价模拟、零真实成交、无深度；fill-at-ask 与 fee 敏感性已列；29 条未验证映射行、5 条无结算行已剔除

## 建议（不变）

优先报价新鲜度（42% T24 决策 >6h 旧报价）与真实成交验证，而非继续调门槛。
