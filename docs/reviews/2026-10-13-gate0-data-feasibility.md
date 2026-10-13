# Gate 0 数据可行性审计（PR-B，2026-10-13）

只读审计：全部查询针对生产库 `data/trader.db`（sqlite3 只读 SELECT），零写入。每项结论附可复现 SQL。目标：判断"提高筛选门槛是否创造增量价值"这一问题的数据边界，不产出收益结论。

## 1. 机会集还原

**基线事实**（SQL 1）：

```sql
-- SQL 1: defs / accepted decisions / results / phases
SELECT d.id, d.version, d.lifecycle, MIN(s.created_at), MAX(s.created_at),
       COUNT(*) accepted, SUM(s.decision_phase='T24') t24, SUM(s.decision_phase='T2') t2
FROM strategies s JOIN strategy_definitions d ON s.strategy_definition_id=d.id
WHERE d.id IN (4,7,14) GROUP BY d.id;
```

- def 4 = V1.1.1 (live): 窗口 2026-08-07 → 10-13，accepted 836（T24 603 / T2 233），results 633
- def 7 = V1.2.0 (retired): 窗口 09-12 → 09-20，accepted 147（T24 86 / T2 61），results 111（36 市场未结算/缺 resolution）
- def 14 = V1.3.0 (shadow): 窗口 10-08 → 10-13，accepted 115（T24 84 / T2 31），results 46（69 未结算，其中 2 市场确认无 resolution，其余待结）
- 去重市场 324；research_runs 861 条（机会 = research_run，跨 def 共享 research_id）

**显式拒绝记录：不存在。**

```sql
-- SQL 2: research_runs 无任何策略行 / veto 非空
SELECT (SELECT COUNT(*) FROM research_runs r WHERE NOT EXISTS
          (SELECT 1 FROM strategies s WHERE s.research_id=r.id)) runs_wo_strategy,
       (SELECT COUNT(*) FROM research_runs r
         WHERE json_extract(r.assessment_json,'$.veto_reasons') NOT IN ('','[]')
           AND json_extract(r.assessment_json,'$.veto_reasons') IS NOT NULL) with_vetos;
-- → 1 | 0
```

- `veto_reasons` 全部为空；无独立 rejection 表。**因此 522/587 unpaired_baseline 不能当作"被过滤机会"证据**（正确假设成立）。
- 但机会矩阵可经确定性重放补全（§2）：每条 research_run × {V1.1.1, V1.2, V1.3} 划分为：
  - 双方/多方接受：对应 def 存在 strategies 行
  - baseline 接受、候选拒绝：baseline 有行，候选无行且 replay 不过候选门槛
  - baseline 拒绝、候选接受：对称
  - 双方拒绝：双方均无行且 replay 均不过
  - 未运行/异常：replay 通过但无行（**单独列异常清单，不混入"被过滤"**）；1 条 research_run 无任何策略行

## 2. 历史门槛重放：PASS（确定性）

```sql
-- SQL 3: 决策时点 top/gap 持久化率（payload 内嵌 "normalized top X, gap Y" 文本）
SELECT strategy_definition_id, COUNT(*), SUM(payload_json LIKE '%normalized top%')
FROM strategies WHERE strategy_definition_id IN (4,7,14) GROUP BY 1;
-- → 836/836, 147/147, 115/115（100%）
```

- `top_probability`/`top_gap`：以 "normalized top/gap" 形式 100% 内嵌于决策时点 payload（赛前记录，无赛后信息回填）；另有 research_runs.assessment_json（新结构含 `forecast_probabilities` 结构化字典，837 条旧结构含 `ranking` 排序）
- 门槛规则 100% 已知：`strategy_definitions.parameters_json` 全量 diff——V1.1.1→V1.2 **仅** `minimum_top_probability` 0.42→0.45；V1.1.1→V1.3 **仅** `minimum_top_gap` 0.10→0.12；其余参数（max_loss_fraction、evidence sources、risk multipliers、strong 阈值）逐键相同 → **无其他伴随条件**
- research 输入共享：候选与 baseline 用同一 research_id（861 runs），重放输入单一来源
- cutover/快照/研究关联：strategies.market_snapshot_id、research_id 100% 非空且可 JOIN

## 3. 历史价格数据

| 类别 | 状态 | 证据 |
| --- | --- | --- |
| 已验证成交价格 | **缺失（0 条真实成交）** | `fills` 0 行；`orders` 267 条全部 PAPER；execution_status 仅 not_executed 551 / paper_settled 239 |
| 决策时点赛前 Polymarket 报价 | **存在** | market_snapshots.payload_json.quotes：best_bid/best_ask/no_bid/no_ask/tick_size/min_order_size；1857/1857 快照均含 quotes；324 个市场均有含报价快照（market 级 100%，快照最早 2026-08-07 = 实验起点） |
| 策略假设限价 | 存在 | `limit_price` 100% 持久化 |
| 博彩赔率代理 | 缺失（快速扫描） | `data/football.db` 无表；如需代理另行盘点 data/ 备份 |
| 盘口深度/可成交数量 | 部分 | 仅 min_order_size + tick_size，无深度档位 → 深度不可得 |

Direct-link 缺口 TODO：`market_snapshot_id` 直连报价快照覆盖 790/1098（72%），308 条需用同市场其他快照回补（repro：`SELECT COUNT(*) FROM strategies s JOIN market_snapshots ms ON ms.id=s.market_snapshot_id WHERE ... ms.payload_json LIKE '%best_bid%'`）；market 级回补可行（缺口为 0）。

**判定：假设限价下模拟收益可算（PASS-as-proxy）；"已验证可交易 Alpha" = BLOCKED（零真实成交）。**

## 4. 时间窗口与样本独立性

- V1.2 窗口（9 天）与 V1.3 窗口（5 天，未全结算）均完整落入 V1.1.1 窗口 → 共同重叠窗口 = 各实验窗口本身
- 实验开始前无本策略数据（V1.1.1 起点即数据起点）
- **独立性警告**：324 市场 → 1098 决策，同场比赛 T24/T2 强相关；任何置信区间必须按比赛聚类（cluster bootstrap / cluster-robust），不可当独立样本

## 5. 覆盖表（研究目标判定）

| 研究目标 | 判定 | 原因 |
| --- | --- | --- |
| 可靠重建被过滤机会 | **PASS** | 确定性重放：决策时点 top/gap 100% 持久化 + 门槛规则全已知 + 共享 research 输入；拒绝类由 replay 判定，异常（replay 通过但无行）单独列清单 |
| 假设限价下增量收益 | **PASS（仅代理情景）** | 输入完备（重放 + limit_price + resolution + 决策时点报价对照）；受结算覆盖限制（V1.2 111 对、V1.3 46 对可立即算；def14 未结算部分随后续结算补） |
| 市场热门策略比较 | **PASS** | 决策时点双边报价自实验起点 100% market 覆盖，可定义赛前市场热门；模型热门可对照。注：仅有 top-of-book 报价，非深度 |
| 验证真实可交易 Alpha | **BLOCKED** | 零真实成交、零深度数据；paper hypothetical ≠ 可实现收益 |
| 结论定位 | 全部为代理情景分析 | 不得宣称已验证 alpha；报告须区分 "paper hypothetical (assumed limit price)" 与 "actual fill P&L（不存在）" |

## 6. 后续（Gate 0 通过后）

按修订后 PR-B 方案执行：重放机会矩阵 → 假设限价模拟（敏感性：limit vs 快照 mid/ask）→ 比赛聚类统计。正式计算启动以 ChatGPT 对本报告审核通过为准。
