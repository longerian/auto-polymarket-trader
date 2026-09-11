# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-09-10 21:20 北京时间（21:00 run：canonical 更新至 191 市场/110 命中 57.6%；9/9 晚 UCL 7 场 resolve 研究维度全部命中）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 191 distinct markets |
| 累计命中 | 138 条 | 110 |
| 策略级胜率 | 51.9% | 57.6% |
| 比赛级胜率 | 52.5% | 57.6% |
| paper_settled | 23 条（-$10.32） | 84 笔（+91.70 USD，executed_cost 474.17） |

**分联赛（重置前快照，样本/命中/胜率）：**
- 意甲 17/14（82.4%）｜法甲 8/6（75.0%）｜欧联杯 27/19（70.4%）｜西甲 19/13（68.4%）｜英超 9/6（66.7%）
- MLS 76/36（47.4%）｜墨西哥 32/15（46.9%）｜欧冠 12/5（41.7%）｜K联赛 8/3（37.5%）｜巴甲 58/21（36.2%）

**live canonical 分联赛要点（performance-summary 2026-09-10）：**
- 强势：sea 合计 33 样本 26 中（78.8%，T2 11/14 + T24 15/19）；**ucl 合计 28 样本 21 中（75.0%，T2 10/14 + T24 11/14）**——联赛阶段连胜累积，8/27 附加赛冷门期（41.7%）已彻底稀释；lal 合计 37 样本 25 中（67.6%）；uel 13 样本 9 中（69.2%）
- 中游：bun 21 样本 12 中（57.1%）；epl 33 样本 17 中（51.5%）；fl1 30 样本 15 中（50.0%）
- 偏弱：bra 28 样本 10 中（35.7%，维持 0.45 高门槛）；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）
- 较 9/9：总量 185→191，命中 104→110；ucl 61.1%→75.0%（触发规则1下调条件 0.45→0.43）；sea 78.8% 触发新增条目 0.40

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-09-08：3 场 UCL resolve 全部命中（Porto/曼城 away、皇马 home、多特 home）
- 2026-09-09（本 run 结算，北京 9/10 02:55-05:16）：7 场 UCL resolve 研究维度全部命中——Stuttgart home ✅、Barcelona home ✅、PSG home ✅、Liverpool home ✅、Napoli vs Arsenal away pick ✅、Sporting home ✅；纸盘 4 笔结算（含 Stuttgart home +2.12）；**edge-sized-v2 影子 2 市场 miss**（Barcelona draw pick ❌、Stuttgart away pick ❌）
- 待 resolve：6 笔 paper 订单（9/9 批次 3 笔 + 9/10 批次 3 笔）

**目标**: 总胜率 ≥70%（2026-09-11 老板裁定，原 ≥60%，先75%后定为70%；live canonical 当前 57.9%，差距 -12.1pp）

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本回升至 75.0%（9/9 七场全中），8/27 弱势期主要来自附加赛/资格赛两回合制；9/10 已按规则1将门槛回调 0.45→0.43，继续观察联赛阶段样本

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次样本：Newcastle home 0.46 ❌、Fiorentina home 0.42 ❌、Fulham home 0.44 ❌、Nice home 0.46 ❌——0.42-0.47 区间 miss 密集，继续积累

### 3. K联赛观察期
- 累计 3/8（37.5%）整体偏弱；熔断已解除（8/26），保持 0.45 高门槛观察，不降门槛

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、PSG 1-2 Monaco ❌）
- 9/5 反例：Bayern away 0.78 ❌（Schalke 0-0，Karius 5 扑 + Kane/Olise 替补未首发）；豪门客场高概率落平仍需警惕

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern（Kompany 轮换 Kane+Olise）；豪门轮换幅度是 T-2 lineup 确认时的必查项

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）

### 9. 执行仍是瓶颈
- paper 累计 84 笔 +91.70 USD（9/10 canonical）；命中率维持 >55% 仍为正期望，累计盈亏持续走高

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-06 修正）
- 意甲/法甲开季强势判断需修正：9/5 批次显示 epl/fl1/lal 开季第 2-3 轮样本大量 miss，首轮后"信息真空 + 新帅/新援磨合"冷门不减
- **观察假设**: 开季前 3 轮对 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周六大批量结算的平局集中风险（2026-09-06 新增，观察）
- 9/5 周六 18 场 resolve 中 7 场平局（策略 miss 6 场），平局再次成为最大杀手
- **观察假设**: 周六跨联赛大批场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）

### 13. Hindsight 归因积累画像（2026-09-10 汇总，观察）
- 已完成 24 场错误市场归因：**0 场 research_gap**——绝大多数为 execution_of_known_risk（contrary_case 已列风险落地）与 match_variance（门将超常/转化率随机）
- 9/10 新增 3 场归因均为 execution_of_known_risk：Villarreal 2-3 Deportivo（Deportivo 不败+Aubameyang+低块反击已列 contrary_case）、Everton 2-2 Man Utd（Everton 不败+最佳防守+主场+曼联 5 缺席已列，96' 绝平属已知风险内 variance）、Frankfurt 1-4 Augsburg（防线脆弱+Koch 缺阵已列，xG 1.87-1.29 占优仍溃败）
- 含义：当前 miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"，调优方向应是入场门槛/场景过滤，而非扩大检索面；missing-signals 登记表自 9/6 起无新增

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增，观察）
- V2 影子在 9/9 UCL 场次与主策略方向分歧且 miss（Barcelona draw ❌、Stuttgart away ❌，主策略 home 均 ✅）；V2 累计 5 市场 1 中
- **观察假设**: edge-sized 次优 outcome 定价在强势主队场次系统性偏差，待 shadow 样本积累验证

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发 | ucl 28 样本 75.0%>70% → 0.45→0.43（8/27 上调后的新观察期触发回调）；sea 33 样本 78.8%>70% → 新增条目 0.40；bra/mls/mex 维持 0.45；epl/fl1 温和修复；无其他新增触发 |
| 2 | 联赛熔断 | ❎ 不触发 | 9/7-9/10 窗口 12 场 resolve 研究维度全命中，无连续 3 错单一联赛证据 |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 57.6%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
