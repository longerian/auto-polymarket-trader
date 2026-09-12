# Issue #110 — v2 dual-paper cohort 结算证据（2026-09-12）

**任务**: 为 GitHub issue #110（策略架构 v2 dual-paper）收集 head-to-head 结算证据。
**方法**: 全程只读（`sqlite3 ...?mode=ro` + 只读 Python 脚本调用 `trader.promotion_metrics_v2.head_to_head_report`），未修改任何代码/数据/flag/cron。
**数据源**:
- `~/Documents/auto-polymarket-trader/data/trader.db`（v1/v2 paper strategy_results、markets）
- `~/Documents/auto-polymarket-trader/data/strategy-v2/ledgers.db`（forecast / counterfactual / executed 三账本）
- `~/Documents/auto-polymarket-trader/data/strategy-v2/head-to-head.json`（生产 hook 每次结算后自动再生成；最近一次 2026-09-12T00:08:59Z，与本次 fresh 调用结果一致）

**所用工具**: 无独立 CLI；报告函数为 `trader/promotion_metrics_v2.py::head_to_head_report(storage, ledgers)`，由 `trader/pipeline_v2.py::StrategyV2SettlementHook.on_market_resolved` 在每次结算后写 `head-to-head.json`。本次用只读 shim 重新调用该函数核对，输出与生产 artifact 完全一致。复核脚本：`/tmp/ev.py`（只读连接两个 db）。

---

## 1. 样本量与结算状态（截至 2026-09-12）

| 账本 | 总行数 | 已结算 |
|---|---|---|
| forecast_ledger（v2 校准预测） | 57 | 47 |
| counterfactual_ledger（H/D/A 全机会账本） | 171 | 141 |
| executed_ledger（v2 paper 下单账本） | 7 | 5 |
| strategy_results 中 v2 (edge_sized_v2) paper 行 | 5 | 5 |
| strategy_results 中 v1.1.1 baseline 行 | 411 | 89 |

首个 dual-paper cohort（2026-08-30 run 20260830T000603Z，T-24，2026-08-31 开球）的 5 场（3684972 Lecce-Roma、3691276 Osasuna-Getafe、3684977 Atalanta-Bologna、3688206 Aston Villa-Arsenal、3691284 Barcelona-Rayo）全部结算于 2026-09-01；后续 cohort（弗赖堡-不来梅 3989284、切尔西 3989227、Toulouse-Lille 3755906 等）均已结算。forecast 账本尚有 10 条未结算（多属 09-11/09-12 决策的进行中场次）。

## 2. v1 vs v2 head-to-head（配对口径，n=4 cohorts）

配对键 `(market_id, market_snapshot_id, research_lineage_id)`，baseline = `football_1x2_bounded_loss/1.1.1`（generation 为空），challenger = `edge_sized_v2`。

| 指标 | v1.1.1 paper | v2 paper |
|---|---|---|
| n（配对 cohort 内） | 4 | 4 |
| hits / hit_rate | 4 / 100% | 0 / 0% |
| net P&L | **+11.43** | **−14.72** |
| ROI（stake 口径） | +37.5% | −100% |
| max drawdown | 0.00 | 14.72 |
| execution statuses | paper_settled ×4 | paper_settled ×4 |

配对显著性（paired bootstrap + swap permutation，seed 20260901）：net_pnl 差 −26.15（CI −36.76 ~ −18.65，p=0.129）；ROI 差 −1.375（p=0.129）→ **"insufficient evidence"（n=4 太小，不显著）**。未配对：baseline 407 条（历史缺 lineage），challenger 1 条（见下）。

### ⚠️ 重要口径注记
- v2 的大赢单 **PSG vs Monaco (3772744)，paper +43.50**（37 股 @0.13 买 away，命中）落在 **unpaired**（challenger_unpaired=1）：该 cohort 上 v1 baseline 只有 `not_executed` 行、无配对 lineage。配对口径里 v2 是 4 场全输，但 **v2 paper 全量（trading_quality 口径，n=5）净 P&L = +23.53，ROI +88.9%**，其中 4 场亏损（含 3688206 按账本 −5.25）。
- 数据完整性疑点：3688206（Aston Villa-Arsenal）v2 paper 在 `executed_ledger` 为 −5.25，但在 `strategy_results`（head-to-head 数据源）记为 cost 0 / pnl 0（结算时序：strategy_results 01:36 vs executed ledger 02:43）。如需精确 head-to-head，建议核对这笔。

## 3. Forecast / Counterfactual 指标（v2 校准层，n=47 已结算）

- **Brier (AI)**: 0.525013 vs **市场 0.501949** → **Brier Skill Score = −0.046**（v2 略差于市场）
- **Log Loss (AI)**: 0.898032 vs 市场 0.862845 → 改善 −0.035（更差）
- 显著性（paired bootstrap + permutation，n=47）：Brier 改善 p=0.264、LogLoss 改善 p=0.276、BSS CI [−0.145, 0.029] → 全部 **不显著**
- Top-1 预测准确率 65.96%；selected-trade 命中率 59.57%
- Edge buckets：0-0.05 bucket（n=40）realized_alpha +0.045 vs claimed −0.059；0.1-0.2 bucket（n=6）realized +0.161 vs claimed +0.119；0.05-0.1（n=1）realized −0.528
- **Counterfactual 账本（141 已结算）净 P&L = +18.82**：away +39.17 / draw −8.70 / home −11.65（每 outcome 各 47）

## 4. v2 paper 逐场明细（executed_ledger + strategy_results）

| 市场 | 场次 | 方向 | size@price | P&L (executed_ledger) | 结果 |
|---|---|---|---|---|---|
| 3688206 | Aston Villa vs Arsenal (EPL) | home | 35@0.15 | **−5.25** | 负（away 胜）※ |
| 3772660 | Ipswich vs Liverpool (EPL) | home | 37@0.17 | **−6.29** | 负 |
| 3772744 | PSG vs Monaco (L1) | away | 50@0.13 | **+43.50** | 胜 |
| 3977532 | Barcelona vs Feyenoord (UCL) | draw | 60@0.07 | **−4.20** | 负 |
| 3977536 | Stuttgart vs Viking (UCL) | away | 47@0.09 | **−4.23** | 负 |
| 3989249 | Dortmund vs Paderborn (未结算) | away | 58@0.08 | — | 待结算 |
| 3989338 | Sunderland vs Arsenal (未结算) | home | 36@0.12 | — | 待结算 |

※ strategy_results 中该行记 0/0（见第 2 节口径注记）。

已结算 5 单：1 胜 4 负，净 +23.53（ROI +88.9%，max DD 11.54 [bootstrap 上界 27.28]）。

同市场 v1.1.1 paper 对照（paper_settled 行）：3688206 +4.28、3772660 +4.28、3977532 +0.85/+2.02（两条 lineage）、3977536 +2.02/+2.12；3772744 v1 未下单（not_executed）。

## 5. 首个 cohort（2026-08-30 决策）5 场 forecast 结果

| 市场 | 场次 | selected | 实际 | Brier AI / 市场 |
|---|---|---|---|---|
| 3684972 | Lecce vs Roma | away | away ✅ | 0.266 / 0.178 |
| 3691276 | Osasuna vs Getafe | home | home ✅ | 0.505 / 0.478 |
| 3684977 | Atalanta vs Bologna | home | home ✅ | 0.406 / 0.365 |
| 3688206 | Aston Villa vs Arsenal | home | away ❌ | 0.406 / 0.206 |
| 3691284 | Barcelona vs Rayo | home | home ✅ | 0.102 / 0.035 |

## 6. 核心结论

1. **配对 head-to-head（n=4）**：v1 paper +11.43（4/4 命中）vs v2 paper −14.72（0/4），差异方向对 v1 有利但**统计不显著**（n 太小）。
2. **v2 paper 全量（n=5 已结算）**：净 +23.53 / ROI +88.9%，但由 PSG 单场大赢单贡献（去掉后 4 连败）；风险集中度高。
3. **校准层（n=47）**：v2 forecast Brier 0.525 / LogLoss 0.898，**均略差于市场基准**（BSS −0.046），全部不显著；top-1 准确率 66%。
4. **Counterfactual 全机会账本（n=141）净 +18.82**，由 away 侧驱动（+39.17）。
5. 成熟度门槛（min_samples=30）：forecast 样本 47 已达标（sufficient=true），但 paired paper 样本仅 4，远不足以做 promotion 决策。
6. 待办核对项：3688206 的 strategy_results vs executed_ledger 口径不一致（0 vs −5.25）。

*生成：2026-09-12 09:36 CST，subagent issue110-evidence，只读采集。*
