# Gate 0 v3 证据包：可执行重放 + 守恒对账 + PIT 漏斗 + 被过滤证明（2026-10-13）

按 ChatGPT Gate 0 v2 复审意见补齐。工件：`scripts/gate0_v3_replay.py`（可执行只读重放，忠实复刻 `bounded_loss_strategy_v1_1.research_blockers/assess_market_strength`）+ `docs/reviews/gate0-v3-matrix.json`（机器矩阵）。

**复现**：`python scripts/gate0_v3_replay.py --db <trader.db> --out matrix.json`（Python ≥3.11，只读 URI 打开生产库）。

## 1. 分母守恒（P0-1）

- 唯一输入全集：research_runs 861 = **daily 837**（unique ids 837，sha256 `9b43ea7f…728569`）+ **edge-sized-v2 24** + other 0
- daily-only 矩阵 `SUM(cells) = 837 = daily universe` ✅（机器矩阵 `daily_matrix_cells` + `matrix_sum`）
- v2 报告的 861 格矩阵错误（混入 edge）：已废弃；v2 的"791/41/24/4"系 rationale 特征泄漏所致，以本 v3 PIT 精确矩阵为准
- **重要修正**：候选被过滤数由 v2 的 16/2 修正为 **V1.2: 11 / V1.3: 2**（PIT 原价精确重算 vs rationale 四舍五入回放，差异已逐条定位）

## 2. 重放一致性（P0-2，非循环论证）

**方法**：top/gap 从**决策前最近快照的原始 bid/ask 中点**精确重算（Decimal，无 :.4f 舍入），门槛用 `strategy_definitions.parameters_json` 原值，证据/一致性规则复刻源码；不读 rationale 文本。

| def | 窗口内 daily runs | 一致 | 不一致 | 一致率 |
| --- | --- | --- | --- | --- |
| V1.1.1 | 837 | 834 | 3 | 99.64% |
| V1.2.0 | 159 | 158 | 1 | 99.37% |
| V1.3.0 | 117 | 117 | 0 | **100%** |

**4 条不一致 100% 归因**（机器矩阵含逐条 ID）：
- 2 条 def4 行引用的快照 id（228/232，2026-08-14 早期）已不在 market_snapshots 表（历史清理），重放只能用同时段另快照 → 边界翻转（top≈0.43/gap≈0.09，均在边界带附近）
- 1 条 `daily-20260912T120522Z-m009-t24`：重放通过但无任何 V1.x 行（def4 与 V1.2 均无）→ 标 **not_observed**（无法归因门槛；v2 曾误计入 16 条）
- 上述 m009-t24 同时构成 V1.2 的 1 条不一致（同因）

边界自检（脚本 self_test）：恰在阈值上接受、1e-6 之下拒绝 ✅。

**快照同源性**（P0-3 附带）：def4 行的 research-cutoff 快照 vs 行自带 market_snapshot_id：486/836 相同、350 不同（策略落库晚于 research，用了更晚快照）、2 条引用已清理快照。**后续正式计算对已观测行一律用行自带快照；对无行机会用 research-cutoff 快照**，两口径分开列。

## 3. 完整机会集 PIT 漏斗（P0-3，cutoff=research created_at，覆盖无行机会）

| phase | valid PIT | fresh ≤6h | stale >6h | missing/unknown |
| --- | --- | --- | --- | --- |
| T24 | 604/604 | 252 | 352 | 0 |
| T2 | 233/233 | 233 | 0 | 0 |
| 合计 | 837/837 | 485（58%） | 352（42%） | 0 |

- 全机会集均有决策前有效双边报价；**无未来回填**；UNKNOWN 集 = 0
- 新鲜度警告成立：42% 机会的最近报价滞后 >6h（全在 T24）→ 正式计算将以 fresh≤6h 子集做敏感性分析；市场热门基准仅限 validated PIT 子样本

## 4. 被过滤机会逐条证明（11+2 条，全字段见机器 JSON）

**V1.2（11 条，baseline 接受 + 窗口内 + PIT 重放确定拒绝，拒绝原因全部为 threshold: top<0.45）**：

| research_id | phase | top | gap | 赛果 | 假设限价下 |
| --- | --- | --- | --- | --- | --- |
| m009-t2 | T2 | 0.4428 | 0.1393 | away | 负 |
| m014-t2 | T2 | 0.4472 | 0.1608 | away | 负 |
| m001(0914) | T24 | 0.4372 | 0.1508 | home | 正 |
| m002-t24 | T24 | 0.4271 | 0.1206 | away | 负 |
| m005-t2 | T2 | 0.4229 | 0.1095 | away | 负 |
| m013-t2 | T2 | 0.4372 | 0.1508 | unresolved | 待结 |
| m003-t2 | T2 | 0.4428 | 0.1393 | away | 负 |
| m001(0920) | T24 | 0.4229 | 0.1294 | draw | 负 |
| m001-t2 | T2 | 0.4328 | 0.1493 | draw | 负 |
| m003-t2 | T2 | 0.4271 | 0.1106 | away | 负 |
| m011-t2 | T2 | 0.4372 | 0.1508 | home | 正 |

（方向性速览：10 已结 = 3 正 7 负，cluster 后约 9 个独立市场；仅为方向参考，非结论）

**V1.3（2 条，均为 gap<0.12，且两条赛果都是 leader 获胜 = 假设限价下为正收益被滤掉）**：`daily-20261010T000328Z-m005-t2`（top 0.4229/gap 0.1094，res: home）、`daily-20261010T000328Z-m017-t2`（同值，res: home）。

## 5. 窗口与统计预期（P1）

- 无 def 激活/调度记录可考（evolution_events 为突变谱系，非生命周期）：候选窗口只能取观测行跨度，窗口外一律标 counterfactual_hypothetical，m009-t24 类 not_observed 单列
- **统计预期预设为很可能 inconclusive**：有效被过滤样本 V1.2=11（约 9 个市场 cluster）、V1.3=2（1 个比赛日、2 市场）；任何 CI 均按 market cluster 报告；全期门槛重放为 retrospective hypothetical，不得冒充 forward 证据；研究问题限定为"筛选方向是否合理"，不预设"已稳定创造 Alpha"

## 6. 判定

- 完整机会集重放：**PASS（可执行工件 + 守恒 + 一致率 99.4–100% 且不一致 100% 归因）**
- PIT 报价时点：**PASS（837/837 valid，0 UNKNOWN，0 未来回填；新鲜度分层已给）**
- 被过滤 cohort：**V1.2=11 / V1.3=2（PIT 精确，逐条证明）**
- 正式 PR-B 收益计算仍待审核批准；真实 executable alpha 维持 BLOCKED
