# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> 最近更新：2026-09-13 21:0x 北京时间（21:00 run：canonical 更新至 214 市场/119 命中 55.6%；9/12 晚周六大批量 16 场 resolve 4 中 12 错，7 平局）

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 本文件历史统计（下表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 214 distinct markets |
| 累计命中 | 138 条 | 119 |
| 策略级胜率 | 51.9% | 55.6% |
| 比赛级胜率 | 52.5% | 55.6% |
| paper_settled | 23 条（-$10.32） | 117 笔（+32.08 USD，executed_cost 671.59） |

**分联赛（重置前快照，样本/命中/胜率）：**
- 意甲 17/14（82.4%）｜法甲 8/6（75.0%）｜欧联杯 27/19（70.4%）｜西甲 19/13（68.4%）｜英超 9/6（66.7%）
- MLS 76/36（47.4%）｜墨西哥 32/15（46.9%）｜欧冠 12/5（41.7%）｜K联赛 8/3（37.5%）｜巴甲 58/21（36.2%）

**live canonical 分联赛要点（performance-summary 2026-09-13，T2+T24 合并）：**
- 强势：sea 37 样本 26 中（70.3%，自 78.8% 回落仍 >70%）；ucl 37 样本 26 中（70.3%）；kor 4 样本 3 中（75.0%，小样本）
- 中游：lal 46 样本 30 中（65.2%，回落出逼近区）；uel 13 样本 9 中（69.2%）；bun 32 样本 16 中（50.0%）；fl1 34 样本 17 中（50.0%）
- 偏弱：**epl 47 样本 20 中（42.6%，重回 <50% 区间且恶化）**；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-09-11（北京 9/12 凌晨）：3 场 2 中 1 错（Union Berlin 1-3 Schalke miss）
- 2026-09-12 晚（北京 9/12 深夜-9/13 凌晨，本 run 结算）：**16 场 resolve 4 中 12 错（胜率 25%），其中 7 场平局 miss**——Chelsea 0-0 Hull、Liverpool 0-0 Fulham、Strasbourg-Monaco、Augsburg 2-2 Leverkusen、Köln-Bremen、Athletic-Elche、Lazio 2-2 Milan；命中：Dortmund home、Freiburg home、Sunderland away(Arsenal)、Real Madrid home。纸盘本批 14 笔 daily + 2 笔 edge-sized 结算合计约 -43.8 USD，canonical paper realized 累计自 +93.17 回落至 +32.08
- 待 resolve：14 笔 paper 订单（本 run 结算后 waiting）

**目标（2026-09-14 用户裁定，三 gate 科学目标，替代单一胜率线）**：
1. **跑赢市场**：研究概率的 Brier/LogLoss 显著优于市场价格隐含概率；
2. **正期望**：扣费后 ROI>0 且对「无脑买热门」基准有超额收益；
3. **校准达标**：#135 Phase2 校准器结果显著（预测 60% 实赢 60%，偏差<5pp）。

胜率降级为描述性指标，不再作目标线。实盘切换条件：**gate1+gate2 连续达标 30 场结算 + 用户人工授权**（替代原「胜率 70%+手动授权」）。

> 历史沿革：60% → 70%（2026-09-11 老板裁定）→ 三 gate（2026-09-14 用户裁定：55.6% 胜率≈热门基准、无 edge、目标错配）。当前胜率仅作描述性观察（live canonical 55.6%）。

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本 70.3%（9/13），8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次继续：Chelsea home 0.81/0.65 ❌、Mainz home 0.55 ❌、Strasbourg away 0.45/0.46 ❌、Köln home 0.47 ❌、Lazio away ❌ 等低-中带密集 miss——0.42-0.55 带是本批重灾区

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本转好，维持 0.45 高门槛观察

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、PSG 1-2 Monaco ❌）
- 9/12 新例：Chelsea home 0.81 ❌（0-0 Hull）、Augsburg 场 Leverkusen 反向高带 miss；豪门/强队中高带对弱旅落平仍需警惕
- 9/5 反例：Bayern away 0.78 ❌（Schalke 0-0，Karius 5 扑 + Kane/Olise 替补未首发）；豪门客场高概率落平仍需警惕

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern（Kompany 轮换 Kane+Olise）；豪门轮换幅度是 T-2 lineup 确认时的必查项
- 9/12 新证据：Liverpool 0-0 Fulham——周中欧冠（vs Atletico）后 Iraola 赛后直言 "lack of freshness"，三处轮换留力联赛杯；欧战后疲劳/轮换再次落平

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）

### 9. 执行仍是瓶颈
- paper 累计 117 笔 +32.08 USD（9/13 canonical，本批回吐约 -61）；9/12 批次单日亏损为 8/28 重置以来最大，0.60+ 强队市场纸盘定价偏高需警惕

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-09-13 更新）
- epl 开季样本 47 场胜率 42.6%（9/12 曾回升 51.5%，本批 5 场 1 中暴跌回 <50%）；条目维持 0.45 观察期
- **观察假设**: 开季前 4-6 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）；9/12 epl 曾出现 4 连错（后被 Sunderland 命中打断），距熔断仅一步

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周六大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据更新）
- 9/5 周六 18 场 resolve 7 平局；**9/12 周六 16 场 resolve 再现 7 平局（miss 12 场中 7 场为 draw）**——模式二次复现，教训升级为强观察
- **观察假设**: 周六跨联赛大批场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）
- 本批 7 平局中至少 3 场（Liverpool 0-0、Augsburg 2-2、Lazio 2-2）contrary_case 已明示 draw case → execution_of_known_risk，属入场门槛问题而非检索问题

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-09-13 更新）
- 已完成 31 场错误市场归因：**0 场 research_gap**——绝大多数为 execution_of_known_risk（contrary_case 已列风险落地）与 match_variance（门将超常/转化率随机）
- 9/13 新增 3 场（9/12 批次）：Liverpool 0-0 Fulham / Lazio 2-2 Milan / Augsburg 2-2 Leverkusen，全部 execution_of_known_risk（draw case 均在 contrary_case 明示）
- pending 尚余 9 场（9/12 批次其余错误市场），下次 run 续跑
- 含义：当前 miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"，调优方向应是入场门槛/场景过滤，而非扩大检索面；missing-signals 登记表自 9/6 起无新增

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增；2026-09-13 更新）
- 9/12 批次 V2 两笔全 miss：Dortmund away -4.64（主策略 home ✅）、Sunderland home -4.32（主策略 away ✅）——V2 次优 outcome 反向押注连续两场与主策略分歧且方向全错
- **观察假设**: edge-sized 次优 outcome 定价在强队场次系统性偏差，V2 样本继续恶化，待 shadow 积累后评估是否提前退役

### 15. 🧬 shadow 实验状态核对（2026-09-13 新增）
- evolution tracker 显示 exp-15f3006fc38d8a6b（football_1x2_bounded_loss，status=collecting，创建 2026-09-12T14:04:26Z）——与 9/12 日报"dry-run 被拒、无新 shadow"表述冲突；需核对 proposal ledger 确认该实验是否为预算防火墙拒绝后仍被创建（若为拒绝产物应清理 tracker）

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ✅ 触发（全部一调一停维持） | epl 47 样本 42.6%<50% 再触发→维持 0.45（9/11 已上调）；bra 35.7%/mls 47.1%/mex 47.4% 再触发→维持 0.45；sea 70.3%/ucl 70.3% 再触发→维持 0.40/0.43；lal 65.2%/bun 50%/fl1 50% 区间内不动 |
| 2 | 联赛熔断 | ❎ 不触发 | epl 9/12 出现 4 连错但被 Sunderland 命中打断（当前连续 0）；sea/bun/fl1 各 2 连错未达 3 |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发 | canonical 55.6%∈(45%,60%)，维持 0.008 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
