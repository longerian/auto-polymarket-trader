# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-09-21 21:1x 北京时间（21:00 run：canonical 更新至 282 市场/163 命中 57.8%；9/20 晚批 16 市场 8 中 8 错（50%）；纸盘 211 笔 +17.19；Hindsight drain 3 场（全 match_variance）后 pending=11）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 282 distinct markets（T2 196 / T24 86） |
| 累计命中 | 138 条 | 163 |
| 策略级胜率 | 51.9% | 57.8% |
| 比赛级胜率 | 52.5% | 57.8% |
| paper_settled | 23 条（-$10.32） | 211 笔（+17.19 USD，executed_cost 1237.25；另排除 8 笔重复结算 -5.04） |

**live canonical 分联赛要点（performance-summary 2026-09-21，T2+T24 合并）：**
- 强势：ucl 35 样本 26 中（74.3%，多日 >70%）；kor 4/3（小样本）
- 中游偏强：sea 51 样本 35 中（**68.6%，跌出 >70% 区间**）；lal 76 样本 51 中（67.1%）；uel 43 样本 26 中（60.5%）；bun 40 样本 24 中（60.0%）
- 中游：fl1 47 样本 26 中（55.3%）
- 偏弱：**epl 60 样本 29 中（48.3%，<50% 再触发）**；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
（2026-09-15/16 起前一日记录见 git 历史）
- 2026-09-15 晚-9/16：见 9/16 日报
- 2026-09-17~19：见对应日报（9/19 窗口 5 市场 4 挂，9/20 窗口 9 市场 7 挂含 Brighton-Arsenal 三重结算事故 #296）
- **2026-09-21（北京 9/21 凌晨-上午，本 run 结算 9/20 晚批）：16 distinct 市场 8 中 8 错（50%）**
  - 命中（8）：Getafe-Málaga home、Man City-Sunderland home、Bournemouth-Liverpool away、Leverkusen-Leipzig home、Juventus-Atalanta home、Villarreal-Levante home、Marseille-PSG away、Milan-Lecce home
  - 错（8）：Fiorentina-Napoli（away，实际 draw）、Frosinone-Como（away，实际 home）、Nice-Lille（away，实际 home）、Schalke-Elversberg（home，实际 draw）、Fulham-Man Utd（away，实际 draw）、Paderborn-Hoffenheim（away，实际 home）、Atlético-Real Madrid（away，实际 home）、Deportivo-Betis（away，实际 draw）
  - 纸盘本批 12 笔（6 中 6 挂）净 **-5.12 USD**；draw 类 miss 4 场（周末大批量日 draw 集中模式在周日复现，与教训 #12 呼应，但本次未形成可注册候选——冻结 schema 的 condition 词表不含该场景）
- 待 resolve：1 笔 9/15 遗留订单（market 4182985）+ 新批未结算订单

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 57.8%，差距 -12.2pp；**vs 市场热门基准 57.8%，超额 0.0pp**

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本 74.3%，8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次 0.42-0.55 带密集 miss；9/13 反例：Levante-Barcelona 0.84 ✅、Real Sociedad-Atlético 0.45 ✅
- **9/21 批证据**：中低带密集 miss 再现——Fiorentina-Napoli 0.44 ❌、Nice-Lille 0.44 ❌、Fulham-Man Utd 0.49 ❌、Schalke-Elversberg 0.50 ❌、Frosinone-Como 0.65 ❌、Paderborn-Hoffenheim 0.57 ❌；命中侧 Bournemouth-Liverpool 0.43 ✅、Getafe 0.48 ✅ 说明仍属"中带+对手质量"组合问题而非单纯概率带

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本，维持 0.45 高门槛观察

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、Chelsea home 0.81 ❌）
- 9/13 反例：Bayern away 0.85 ✅、Man City 德比客胜 ✅、Barcelona 客胜 ✅
- **9/21 批**：Man City 0.73 ✅、Marseille-PSG away ✅——豪门强强对话客胜持续兑现；Atlético-Real away ❌（马德里德比主场胜，德比类特殊场景）
- 豪门轮换幅度（周中欧战后）仍是 T-2 lineup 确认时的必查项（9/12 Liverpool 0-0 教训）

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern；9/12 证据：Liverpool 0-0 Fulham；9/13 对照：Atalanta 欧战拥塞 → 1-2 Cagliari
- **9/21 对照**：Juventus-Atalanta home ✅（无欧战拥塞的 Atalanta 被正确命中方向相反一侧）

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）

### 9. 执行仍是瓶颈
- paper 累计 211 笔 +17.19 USD（9/21 canonical）；9/20 批 12 笔 6/6 净 -5.12

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-09-21 更新）
- epl 开季样本 60 场胜率 48.3%（9/20 批 Man City ✅/Bournemouth ✅/Fulham ❌ 后仍 <50%）；条目维持 0.45 观察期
- **观察假设**: 开季前 4-6 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周末大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据；2026-09-21 再更新）
- 9/5 周六 18 场 7 平局；9/12 周六 16 场再现 7 平局——模式二度复现，强观察
- **9/20（周日）批第三次复现**：16 市场 5 平局（Fiorentina-Napoli、Schalke-Elversberg、Fulham-Man Utd、Deportivo-Betis + Athletic-Alavés 侧），8 错中 4 错为 draw miss——平局集中不再仅限周六批，升级为"周末大批量日"场景
- **观察假设**: 周末跨联赛大批（≥10 场）场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源；本次尝试注册 structured candidate 因冻结 schema condition 词表不含该场景未成，待 schema 扩展）

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-09-21 更新）
- 已完成 40 场错误市场归因：**1 场 research_gap（2026-09-15，Villa-Forest）**——其余绝大多数为 execution_of_known_risk 与 match_variance
- 9/21 新 drain 3 场（9/12 批老 backlog）：Köln-Bremen 1-1（Dallinga 失点+对方门将，match_variance）、Osasuna-Espanyol 0-2（后防送礼×2+争议判罚，match_variance）、Athletic-Elche 1-1（点球落后+折射扳平，match_variance），全部 match_variance、无新增登记表条目
- pending 尚余 11 场（9/13 批 3 场：Celta-Málaga、Le Mans-Lens、Sassuolo-Juventus + 9/20 批新增 8 场），下次 run 续跑
- 含义：miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"，调优方向仍是入场门槛/场景过滤；missing-signals 登记表维持 6 条

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增；2026-09-13 更新）
- 9/13 批 V2 两笔已结算净 +13.68；高方差定性维持，继续 shadow 积累

### 15. 🧬 shadow 实验状态核对（2026-09-13 新增；2026-09-21 更新）
- exp-15f3006fc38d8a6b（football_1x2_bounded_loss 1.2.0，status=collecting，创建 2026-09-12T14:04:26Z）：9/21 evidence 显示 recommendation=active_shadow_exists_no_new_proposal，pair_count=93；继续收集，未达 paired evaluation 触发条件
- production eval（sidecar 域）pass_rate 0.65 被 evidence 标记为新 eval 失败指纹——属 sidecar 观察项，core run 不消费

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发（全部一调一停维持） | epl 60 样本 48.3%<50% 再触发→维持 0.45；bra 35.7%/mls 47.1%/mex 47.4% 再触发→维持 0.45；ucl 74.3%>70% 再触发→维持 0.43；**sea 68.6%（51 样本）跌出 >70% 区间不再触发**；lal 67.1%/uel 60.5%/bun 60.0%/fl1 55.3% 区间内不动 |
| 2 | 联赛熔断 | ❎ 不触发 | 各联赛无 ≥3 连错（9/20 批 miss 分散于 bun/epl/sea/lal/fl1，无单一联赛连错达 3） |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 57.8%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
