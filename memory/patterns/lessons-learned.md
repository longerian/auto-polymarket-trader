# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-09-12 21:10 北京时间（21:00 run：canonical 更新至 198 市场/115 命中 58.1%；9/11 晚 3 场 resolve 2 中 1 错）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 198 distinct markets |
| 累计命中 | 138 条 | 115 |
| 策略级胜率 | 51.9% | 58.1% |
| 比赛级胜率 | 52.5% | 58.1% |
| paper_settled | 23 条（-$10.32） | 94 笔（+93.17 USD，executed_cost 534.68） |

**分联赛（重置前快照，样本/命中/胜率）：**
- 意甲 17/14（82.4%）｜法甲 8/6（75.0%）｜欧联杯 27/19（70.4%）｜西甲 19/13（68.4%）｜英超 9/6（66.7%）
- MLS 76/36（47.4%）｜墨西哥 32/15（46.9%）｜欧冠 12/5（41.7%）｜K联赛 8/3（37.5%）｜巴甲 58/21（36.2%）

**live canonical 分联赛要点（performance-summary 2026-09-12，T2+T24 合并）：**
- 强势：sea 33 样本 26 中（78.8%）；**ucl 35 样本 26 中（74.3%，回升）**；kor 4 样本 3 中（75.0%，小样本）
- 中游：lal 39 样本 27 中（69.2%，逼近 70% 上调线）；uel 13 样本 9 中（69.2%）；**epl 33 样本 17 中（51.5%，较 9/11 的 48.6% 回升出 <50% 区间）**；fl1 31 样本 16 中（51.6%）；bun 22 样本 12 中（54.5%）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%，维持 0.45）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-09-10：4 场 UCL resolve 3 中 1 错（PSV 1-1 Shakhtar miss）；纸盘 4 笔 3 中 1 错
- 2026-09-11（本 run 结算归因，北京 9/12 02:53-05:24 resolve）：3 场 resolve 2 中 1 错——Rennes vs Marseille home ✅（fl1）、Sevilla vs Valencia home ✅（lal T2）、**Union Berlin 1-3 Schalke home ❌（bun，T24 low 0.43，升班马沙尔克客场爆冷取 2023 年 5 月以来首胜）**
- 待 resolve：19 笔 paper 订单未结算（paper_settle dry-run：0 ready / 19 waiting）

**目标**: 总胜率 ≥70%（2026-09-11 老板裁定；live canonical 当前 58.1%，差距 -11.9pp）

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本回升至 74.3%（9/12），8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次样本：Newcastle home 0.46 ❌、Fiorentina home 0.42 ❌、Fulham home 0.44 ❌、Nice home 0.46 ❌；9/11 Union Berlin home 0.43 ❌ 再添一例——0.42-0.47 低带 miss 持续积累

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本转好，维持 0.45 高门槛观察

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
- paper 累计 94 笔 +93.17 USD（9/12 canonical）；9/10 PSV @0.66 miss 单笔 -7.48 为近期最大单笔损失，0.60+ 客队市场纸盘定价偏高需警惕

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-09-12 更新）
- epl 开季样本 33 场胜率回升至 51.5%（9/11 曾 48.6% <50%，第 3-4 轮冷门后企稳）；条目维持 0.45 观察期
- **观察假设**: 开季前 4 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周六大批量结算的平局集中风险（2026-09-06 新增，观察）
- 9/5 周六 18 场 resolve 中 7 场平局（策略 miss 6 场），平局再次成为最大杀手
- **观察假设**: 周六跨联赛大批场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）
- 9/10-9/11 延续：PSV 1-1 Shakhtar（draw 概率 0.24 次高）——平局 Kill 再添一例

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-09-12 更新）
- 已完成 28 场错误市场归因：**0 场 research_gap**——绝大多数为 execution_of_known_risk（contrary_case 已列风险落地）与 match_variance（门将超常/转化率随机）；pending 清零
- 9/12 新增 1 场：Union Berlin 1-3 Schalke（execution_of_known_risk：Union 防线脆弱 7 失球 + 长伤病名单、Schalke 0-0 拜仁验证的精英防守均已写入 T24 contrary_case/summary，confidence 已标 low → 已知风险落地）
- 含义：当前 miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"，调优方向应是入场门槛/场景过滤，而非扩大检索面；missing-signals 登记表自 9/6 起无新增

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增，观察）
- V2 影子在 9/9 UCL 场次与主策略方向分歧且 miss；V2 累计 5 市场 1 中（epl 0/2、fl1 1/1、ucl 0/2）
- **观察假设**: edge-sized 次优 outcome 定价在强势主队场次系统性偏差，待 shadow 样本积累验证（9/11-9/12 批次 V2 订单待 resolve）

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发（维持为主） | ucl 35 样本 74.3%>70% 再触发、sea 78.8% 再触发，均按一调一停维持（0.43/0.40）；bra 35.7%/mls 47.1%/mex 47.4% <50% 再触发，一调一停维持 0.45；epl 回升 51.5%∈(50%,70%) 维持 0.45 |
| 2 | 联赛熔断 | ❎ 不触发 | 9/12 窗口唯一 miss 为 bun 1 场（Union Berlin），无任何联赛连续 3 错 |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 58.1%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
