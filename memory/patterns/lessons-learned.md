# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-09-15 23:2x 北京时间（21:00 run：canonical 更新至 229 市场/131 命中 57.2%；本批 2 场全中（Como、Betis）；Hindsight 34 场后首个 research_gap（Villa-Forest）；纸盘 138 笔 +38.26）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 229 distinct markets |
| 累计命中 | 138 条 | 131 |
| 策略级胜率 | 51.9% | 57.2% |
| 比赛级胜率 | 52.5% | 57.2% |
| paper_settled | 23 条（-$10.32） | 138 笔（+38.26 USD，executed_cost 808.74） |

**分联赛（重置前快照，样本/命中/胜率）：**
- 意甲 17/14（82.4%）｜法甲 8/6（75.0%）｜欧联杯 27/19（70.4%）｜西甲 19/13（68.4%）｜英超 9/6（66.7%）
- MLS 76/36（47.4%）｜墨西哥 32/15（46.9%）｜欧冠 12/5（41.7%）｜K联赛 8/3（37.5%）｜巴甲 58/21（36.2%）

**live canonical 分联赛要点（performance-summary 2026-09-15，T2+T24 合并）：**
- 强势：ucl 35 样本 26 中（74.3%，连续多日 >70%）；sea 45 样本 33 中（**73.3%，Como 命中后重返 >70% 区间**）；uel 13 样本 9 中（69.2%）
- 中游：lal 49 样本 32 中（65.3%）；bun 34 样本 20 中（58.8%，本批 Leipzig/Hamburg、Bayern 客场双命中回升）；fl1 39 样本 20 中（51.3%，本批 Lille home ✅ 但 Le Mans-Lens miss）
- 偏弱：**epl 46 样本 22 中（47.8%，<50% 再触发）**；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）
- kor 4 样本（小样本，无结论）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-09-11（北京 9/12 凌晨）：3 场 2 中 1 错（Union Berlin 1-3 Schalke miss）
- 2026-09-12 晚（北京 9/12 深夜-9/13 凌晨）：16 场 resolve 4 中 12 错（胜率 25%，7 平局 miss）
（2026-09-14 起）前一日记录见 git 历史
- 2026-09-13 晚：**12 场 9 中 3 错（75%）强势反弹**——命中：Coventry-Brighton away、Lille-Troyes home、Leipzig-Hamburg home、Levante-Barcelona away、Man Utd-Man City away（曼城客胜德比）、Elversberg-Bayern away、Napoli-Bologna home、Brest-PSG away（主策略）、Real Sociedad-Atlético away、Sassuolo 场 miss 见下；miss：Celta-Málaga draw、Le Mans-Lens draw、Sassuolo-Juventus home。纸盘本批 10 笔（7 中 3 错）净 **+0.18 USD**
- **勘误**：9/13 日报将 Chelsea-Hull 记为 0-0，实际比分 **2-2**（Belloumi 梅开二度、João Pedro 扳回；winner=draw 不变，归因结论不变）
- 2026-09-14 晚（北京 9/14 晚-9/15 凌晨，本 run 结算）：**2 场全中（100%）**——Como-Parma home ✅、Villarreal-Betis away ✅；edge-v2 同批净 +13.68（Betis away 大中 +17.76 / Como away miss -4.08）
- 待 resolve：12 笔 paper 订单（9/14 批 3 笔 + 9/15 批 9 笔，含 edge-v2 3 笔）

**目标**: 三门科学目标（2026-09-14 起：跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 57.2%，差距 -12.8pp；**vs 市场热门基准 57.2%，超额 0.0pp（快照覆盖 100%）**

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本 74.3%（9/14），8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次 0.42-0.55 带密集 miss；**9/13 反例**：Levante-Barcelona away 0.84 ✅、Real Sociedad-Atlético 0.45 ✅、Elversberg-Bayern 0.85 ✅——强弱分明客胜高带本批全中，说明 9/12 的重灾更多是"中带+平局风险"组合而非单纯概率带问题

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本转好，维持 0.45 高门槛观察

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、PSG 1-2 Monaco ❌、Chelsea home 0.81 ❌）
- 9/5 反例：Bayern away 0.78 ❌（Schalke 0-0）；**9/13 反例**：Bayern away 0.85 ✅（Elversberg 客胜）、Man City 德比客胜 ✅、Barcelona 客胜 ✅——豪门客场对弱旅本批集体兑现
- 豪门轮换幅度（周中欧战后）仍是 T-2 lineup 确认时的必查项（9/12 Liverpool 0-0 教训）

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern（Kompany 轮换 Kane+Olise）；9/12 证据：Liverpool 0-0 Fulham（周中欧冠后 Iraola "lack of freshness"）
- 9/13 对照：Atalanta 周中 Conference League 拥塞 + 轮换（Kessie/Rowe 首发）→ 1-2 Cagliari——欧战拥塞次日常态化 miss 风险，与主场强弱无关

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）

### 9. 执行仍是瓶颈
- paper 累计 134 笔 +20.93 USD（9/14 canonical）；9/12 单日 -43.8 后 9/13 批基本打平（+0.18）

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-09-14 更新）
- epl 开季样本 46 场胜率 47.8%（9/13 批 epl 两场全中使跌幅收窄）；条目维持 0.45 观察期
- **观察假设**: 开季前 4-6 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周六大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据更新）
- 9/5 周六 18 场 resolve 7 平局；9/12 周六 16 场 resolve 再现 7 平局（miss 12 中 7 draw）——模式二次复现，教训升级为强观察
- **观察假设**: 周六跨联赛大批场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）
- 9/13 周日批对照：12 场仅 2 平局 miss——平局集中目前仅周六批显现，暂不推广到全周

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-09-14 更新）
- 已完成 37 场错误市场归因：**1 场 research_gap（2026-09-15，Villa-Forest：低迷近况被淹没+欧战体能负荷+教练 H2H 未查，3 条入登记表）**——其余绝大多数为 execution_of_known_risk 与 match_variance
- 9/14 新增 3 场（9/12 批 backlog drain）：Atalanta-Cagliari / Chelsea-Hull（实际 2-2，勘误）/ Strasbourg-Monaco，全部 execution_of_known_risk
- pending 尚余 6 场（9/12 批余量 3 场：Köln-Bremen、Osasuna-Espanyol、Athletic-Elche + 9/13 批 3 场：Celta-Málaga、Le Mans-Lens、Sassuolo-Juventus），下次 run 续跑
- 含义：当前 miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"，调优方向应是入场门槛/场景过滤，而非扩大检索面；missing-signals 登记表 9/15 新增 3 条（research_gap 首次产生）

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增；2026-09-13 更新）
- 9/13 批 V2 两笔已结算：Betis away ✅ +17.76 / Como away ❌ -4.08，净 +13.68
- **修正观察**: V2 更正为高方差（前期"系统性恶化"判断下修），大赔率次优 outcome 命中时收益量级大，继续 shadow 积累

### 15. 🧬 shadow 实验状态核对（2026-09-13 新增；2026-09-14 更新）
- exp-15f3006fc38d8a6b（football_1x2_bounded_loss 1.2.0，status=collecting，创建 2026-09-12T14:04:26Z）：9/14 evidence 显示 materializer_receipts status=active_shadow，确认该实验为实际运行中的 shadow（9/12 日报"dry-run 被拒"表述指 9/12 新 proposal，非该实验）；1.2.0 shadow 样本 T2+T24 合计约 33（hit_rate ~64%），继续收集，未达 paired evaluation 触发条件

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发（全部一调一停维持） | epl 46 样本 47.8%<50% 再触发→维持 0.45；bra 35.7%/mls 47.1%/mex 47.4% 再触发→维持 0.45；ucl 74.3%>70% 再触发→维持 0.43；sea 73.3%（45 样本，Como 命中）重返 >70% 再触发→一调一停维持 0.40；lal 65.3%/bun 58.8%/fl1 51.3% 区间内不动 |
| 2 | 联赛熔断 | ❎ 不触发 | epl 当前连续 0（9/13 批两场全中）；lal/fl1/sea 各 ≤2 连错未达 3 |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 57.2%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
