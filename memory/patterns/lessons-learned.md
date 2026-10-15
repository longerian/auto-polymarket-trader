# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-10-15 21:1x 北京时间（21:00 run：canonical 331 市场/195 命中 58.9%；今日欧战 MD 批 8 市场 5 中 3 错（全部中低带 miss）；hindsight drain 3 全部 match_variance（5009117/5009062/5009024）；修复 10/14 checkpoint 漂移（5009006）；pending 11）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 331 distinct markets（T2 245 / T24 86） |
| 累计命中 | 138 条 | 195 |
| 策略级胜率 | 51.9% | 58.9% |
| 比赛级胜率 | 52.5% | 58.9% |
| paper_settled | 23 条（-$10.32） | 274 笔（+63.32 USD，executed_cost 1630.39；另排除 8 笔重复结算 -5.04） |

**live canonical 分联赛要点（performance-summary 2026-10-15 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：ucl 53 样本 38 中（71.7%，本批 +9 自 72.7% 回落，仍 >70%）；kor 4/3（小样本）
- 中游偏强：lal 85 样本 59 中（69.4%）；sea 65 样本 45 中（69.2%）；uel 43 样本 26 中（60.5%，本批 +2 全中）；fl1 57 样本 34 中（59.6%）；bun 50 样本 29 中（58.0%）
- 中游：—
- 偏弱：**epl 65 样本 31 中（47.7%）**；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-12~14：见对应日报（10/12 周日批 7/10、10/13 晚批 1/2、10/14 欧冠 MD 批 6/9）
- 2026-10-15：结算 10/14 欧战 MD 双日批 8 unique 市场 5 中 3 错（LASK-Liverpool/Slovan-Stuttgart/Roma-RealMadrid/Betis-Porto/Villa-Fener ✅；Feyenoord-Como 0.44 ❌、ManCity-PSG 0.49 ❌、Bodø/Glimt-Dortmund 0.44 ❌——3 错全部中低带、全部非 draw miss）
- 待 resolve：4182985（9/15 遗留，第 30 天）、5158638/5184018 已结算、10/14 新单 13 笔（5187240/5187237/5187252/5187249/5211978/5211972/5211957/5211984/5187231/5187246/5211966/5211975 等）

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 58.9%，差距 -11.1pp；**vs 市场热门基准 58.9%，超额 0.0pp**

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本 71.7%，8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次 0.42-0.55 带密集 miss；9/13 反例：Levante-Barcelona 0.84 ✅、Real Sociedad-Atlético 0.45 ✅
- **9/21 批证据**：中低带密集 miss 再现——Fiorentina-Napoli 0.44 ❌、Nice-Lille 0.44 ❌、Fulham-Man Utd 0.49 ❌、Schalke-Elversberg 0.50 ❌、Frosinone-Como 0.65 ❌、Paderborn-Hoffenheim 0.57 ❌；命中侧 Bournemouth-Liverpool 0.43 ✅、Getafe 0.48 ✅ 说明仍属"中带+对手质量"组合问题而非单纯概率带
- **2026-10-13 证据**：Coventry-Newcastle pick away 0.46 ❌（低带客胜再 miss）；该观察已作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）
- **2026-10-14 证据**：Sabah-Slavia pick away 0.52 ❌（欧战中低带客胜 miss 再 +1）
- **2026-10-15 证据（三连）**：Feyenoord-Como pick away 0.44 ❌、ManCity-PSG pick home 0.49 ❌、Bodø/Glimt-Dortmund pick away 0.44 ❌——单批 3 错全部落在 0.44-0.49 中低带（v1.3.0 hypothesis 目标带），且全部非 draw miss

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本，维持 0.45 高门槛观察

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、Chelsea home 0.81 ❌）
- 9/13 反例：Bayern away 0.85 ✅、Man City 德比客胜 ✅、Barcelona 客胜 ✅
- **10/13 hindsight 证据（5009049 Augsburg-Bayern 2-2）**：0.84 away 高概率 miss——德甲历史最快进球（8.4 秒 Neuer 开球失误）+ VAR 越位取消扳平 + Kane 中楣，纯比赛方差，无赛前可知信号
- **10/14 证据（双 miss，待 3a drain）**：Inter-Brugge 0.79 home ❌（客胜爆冷）+ Viking-Bayern 0.88 away ❌（平局，Bayern 连续第二场 draw miss）——**Bayern 欧战 MD 周轮换/赛程拥塞应作为 T-2 lineup 必查项加权核对**（与 #7 交叉）
- 豪门轮换幅度（周中欧战后）仍是 T-2 lineup 确认时的必查项（9/12 Liverpool 0-0 教训）

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern；9/12 证据：Liverpool 0-0 Fulham；9/13 对照：Atalanta 欧战拥塞 → 1-2 Cagliari
- **10/13 对照**：Atalanta-Venezia 主胜 ✅；**10/14 反证**：Viking-Bayern 0.88 ❌（拜仁周中欧战 MD 后联赛客平弱旅）——欧战 MD 周后的联赛豪门客场是高危场景，drain 后定分类

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）
- 10/15 ManCity-PSG 0.49 ❌ 为该场景再 +1（欧战豪门对决中带）

### 9. 执行仍是瓶颈
- paper 累计 274 笔 +63.32 USD（10/15 canonical 后，本批 +29.12 其中 edge-sized-v2 大单 +18.72）；10/15 批 paper 净 +29.12

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-10-15 更新）
- epl 样本 65 场胜率 47.7%（10/14-15 无新 epl 结算，维持）；条目维持 0.45 观察期
- **观察假设**: 开季前 4-6 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周末大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据；2026-10-12 五次复现）
- 9/5 周六 18 场 7 平局；9/12 周六 16 场再现 7 平局；9/20（周日）16 市场 5 平局；10/10-11 周末批与 10/11 周日档继续 draw 集中
- **观察假设**: 周末跨联赛大批（≥10 场）场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）
- 与 #2 一并作为 v1.3.0 shadow 的 hypothesis 参考
- 10/15 反向注记：本批 3 错全部非 draw miss（欧战 MD 周中批），draw 集中风险主要在周末联赛批

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-10-15 更新）
- 已完成 55 场错误市场归因：**research_gap 5 场**（9/12 Villa-Forest、9/20 Nice-Lille、9/20 Depor-Betis、9/20 Atlético-Real、9/20 Paderborn-Hoffenheim）——其余绝大多数为 execution_of_known_risk 与 match_variance
- **2026-10-15 run（drain 3 全部成功）**：5009117 Man Utd-Tottenham（match_variance：research home 仅 0.45，补时被 10 人热刺扳平，定价内残差；pick 0.57 vs research 0.45 为校准问题）；5009062 Lorient-Paris FC（match_variance：Paris FC 60% 控球 17 射压制但 0-1，conversion variance；#383 date-only 时间戳由编排层按 4319490 先例规范化后 promote 成功）；5009024 Monaco-Toulouse（match_variance：2-0 领先后 48'/59' 连丢，contrary_case 已列 draw 0.25 定价内）
- **10/14 checkpoint 漂移事件**：10/14 run 声称已写 checkpoint 但 state.json 未落地（updated_at 停留 10/13）；10/15 管线 reconcile 捕获并由编排层修复（5009006 backfill + 10/14 三场错误市场补登记）——**run 收尾建议用 pipeline --step hindsight-reconcile dry-run 自检**
- **pending 剩余 11 场**（4319528/5057123/5057134/5065336/5114397/5134409/5158620/5158627/5158638/5184010/5184014）
- 含义：miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"；missing-signals 登记表维持 6 条；specialist schema 纪律在枚举提示信封下已改善（本 run 3/3 promote 成功，1 场仅需时间戳规范化）

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增；2026-10-15 更新）
- 10/15 强兑现样本：Feyenoord-Como 同市场 conservative away 0.44 ❌ vs edge-sized-v2 home ✅ +18.72（单笔最大贡献）；高方差定性维持，继续 shadow 积累
- 10/14 新增 5 笔 edge-sized-v2 单待结算

### 15. 🧬 shadow 实验状态核对（2026-09-13 新增；2026-10-15 更新）
- **v1.2.0 已退役**（retired，111 对历史窗口 hit 69.6%）；**active shadow exp-69ec057dae14a186（v1.3.0，minimum_top_gap 0.10→0.12）status=hold**：当前窗口 paired 55 对（≥30 已过线），hit_rate 69.1% delta 0.0、cumulative_return delta 0.0（shadow 2.52 vs baseline 2.52）、drawdown delta 0.0——**三项非回归全部通过**，HOLD 阻塞项仅为 eval 侧证据缺口（candidate/baseline_eval_missing，low_confidence）；10/15 批 3 错全部落在 hypothesis 目标带（0.44-0.49），方向一致继续积累
- evolution review evo-09a6160430cb5042：active_shadow_exists_no_new_proposal（66 新样本 ≥30 触发审视，不生成新 proposal）
- lesson lifecycle：v2cal-73e7aaf92d15 validate INCONCLUSIVE（n=39，p=0.205，holdout 效应塌缩）；L001-L004/L006 backoff 至 11/01、v2cal-3b5b1ad45518 backoff 至 10/18
- production eval 指纹 pass_rate 0.90 且 eval_failures_is_new=true——sidecar 域观察项，core run 不消费
- lineage_warning 复查（10/01 遗留）：evo-20261001-001 proposal 无 cited-lessons record——实验继续 hold，无进一步影响

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发（全部一调一停维持） | epl 47.7%（65 样本）/bra 35.7%（28）/mls 47.1%（34）/mex 47.4%（19）维持 0.45；ucl 71.7%（53 样本，本批 +9 自 72.7% 回落）再触发维持 0.43；lal 69.4%/sea 69.2% 区间内不动（均 <70%） |
| 2 | 联赛熔断 | ❎ 不触发 | 今日 3 错（ucl）均被批内 ucl 命中打断，无联赛达 3 连错；sea 旧观察期 2 连错未变（今日无 sea 结算） |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 58.9%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
