# Lessons Learned — Polymarket Trader

> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。
> **每日统计活账本已分离到 `memory/patterns/lesson-stats.md`（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、钉住小节的每日证据 feed 均在该文件维护，本文件不参与每日统计更新。

## ⚠️ 数据源重大事件（2026-08-29 记录）

- **live DB（data/trader.db）于 2026-08-28 21:45 被重置**（`data/apol-data-bak/`，含 `data-aside-112` 备份目录）：当前 live 库 strategy_results 仅 1 条（8/28 AC Milan 主胜 ✅）
- **完整历史保留在** `data/apol-data-bak/data-aside-112/trader.db`（266 条 / 138 中，resolved_at ≤ 2026-08-27T23:09Z）
- 历史统计（lesson-stats.md 胜率追踪表"重置前快照"列）来自该备份库的聚合查询；live 列为重置后真实值
- **待办**：确认重置意图（issue 归档 or 事故）；eval-traces / research-bench 状态目录同批被清空，已从备份恢复 adjudication-state.json

📈 胜率追踪 / 分联赛要点 / 每日结算明细 / 三门目标差距：见 `memory/patterns/lesson-stats.md`（每日活账本，不参与 lineage pin）。

---

## 🔑 观察性教训 (Observational Lessons)

> ⚠️ **以下为观察性记录，非生产规则。任何策略变更必须通过 shadow/paper → eval → 人工审批流程。DO NOT APPLY TO LIVE.**

### 1. 巴甲平局是系统性风险（观察）
- 巴甲整体平局率约 33%（小样本观察）；中游vs中下游对决尤其容易平局
- **观察假设**: 当双方赛季平局率均 >30% 时，可能需要提高入场门槛（待 shadow 验证）

### 1.5 欧冠淘汰赛平局风险（观察；2026-09-09 修正）
- 两回合制淘汰赛平局/冷门概率显著高于联赛（Lyon 次回合主负 Fenerbahçe 等）
- **修正**：欧冠联赛阶段（单场 Swiss 模型）样本 60 场 70.0%，8/27 附加赛冷门期主要来自两回合制；0.43 门槛观察期继续

### 2. 低概率区间风险（观察）
- 0.45 区间的预测可靠性存疑；**观察假设**: 0.50 以下概率可能不适合入场（待更大样本验证）
- 9/5 批次：Newcastle 0.46 ❌、Fiorentina 0.42 ❌、Fulham 0.44 ❌、Nice 0.46 ❌；9/11 Union Berlin 0.43 ❌；9/12 批次 0.42-0.55 带密集 miss；9/13 反例：Levante-Barcelona 0.84 ✅、Real Sociedad-Atlético 0.45 ✅
- **9/21 批证据**：中低带密集 miss 再现——Fiorentina-Napoli 0.44 ❌、Nice-Lille 0.44 ❌、Fulham-Man Utd 0.49 ❌、Schalke-Elversberg 0.50 ❌、Frosinone-Como 0.65 ❌、Paderborn-Hoffenheim 0.57 ❌；命中侧 Bournemouth-Liverpool 0.43 ✅、Getafe 0.48 ✅ 说明仍属"中带+对手质量"组合问题而非单纯概率带
- **已裁定（2026-10-01）**：该观察作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）；此后每日带日期证据一律记入 lesson-stats.md 的 #2 feed（#425 分离），本节不再追加

### 3. K联赛观察期
- 熔断已解除（8/26）；canonical 4 样本 3 中（75.0%），小样本，维持 0.45 高门槛观察

### 4. 高概率区间风险（观察）
- 0.60+ 区间小样本可靠，但欧战/豪门高概率≠确定性（红星 0.81 ❌、PSG 平雷恩 ❌、Chelsea home 0.81 ❌）
- 9/13 反例：Bayern away 0.85 ✅、Man City 德比客胜 ✅、Barcelona 客胜 ✅
- **10/13 hindsight 证据（5009049 Augsburg-Bayern 2-2）**：0.84 away 高概率 miss——德甲历史最快进球（8.4 秒 Neuer 开球失误）+ VAR 越位取消扳平 + Kane 中楣，纯比赛方差，无赛前可知信号
- **10/14 证据（双 miss，已 drain）**：Inter-Brugge 0.79 home ❌（客胜爆冷）+ Viking-Bayern 0.88 away ❌（平局）——**Bayern 欧战 MD 周轮换/赛程拥塞应作为 T-2 lineup 必查项加权核对**（与 #7 交叉）
- **10/21 证据（已 drain）**：Porto-PSV 0.65 home ❌（0-1 客胜，Til 57'；contrary_case 已列 PSV 客胜路径）——中带欧战 miss 归 match_variance
- **10/24 证据（已 drain）**：Stuttgart-Gladbach 0.73 home ❌（2-3 客胜）——归因 execution_of_known_risk：contrary_case 已列伤停（Zagadou/Al-Dakhil 等 5 伤）+ 周中欧冠拥塞 + 对手同级；高带 miss 但属"已知风险下注"，支持"高带≠确定性、欧战周后必查轮换/伤停"结论
- 豪门轮换幅度（周中欧战后）仍是 T-2 lineup 确认时的必查项（9/12 Liverpool 0-0 教训）

### 5. MLS 中游对决平局/冷门高发（观察）
- 平局仍是最大杀手；**观察假设**: 双方积分差距<10分且均处季后赛边缘时提高门槛（待 shadow 验证）

### 6. 主场魔咒 vs 客场状态热度冲突（观察）
- **观察假设**: research 模板增加"历史交锋主场不败"信号权重（待 shadow 验证）

### 7. 多线作战轮换不确定性（观察）
- **观察假设**: 密集赛程（<3天休息）场景降低 confidence（待 shadow 验证）
- 9/5 证据：Schalke 0-0 Bayern；9/12 证据：Liverpool 0-0 Fulham；9/13 对照：Atalanta 欧战拥塞 → 1-2 Cagliari
- **10/13 对照**：Atalanta-Venezia 主胜 ✅；**10/14 反证**：Viking-Bayern 0.88 ❌（拜仁周中欧战 MD 后联赛客平弱旅）——欧战 MD 周后的联赛豪门客场是高危场景
- **10/24 再证**：Stuttgart 0.73 ❌（周中欧冠对马竞后联赛输球）——欧战周后联赛场次的拥塞/伤停因子持续有效

### 8. 五五开比赛应跳过（观察）
- **观察假设**: 概率<0.52 且 confidence=low 场景自动 veto（待 shadow 验证）
- **已裁定（2026-10-01）**：与 #2 同源进入 v1.3.0 shadow 的 hypothesis 参考；此后每日带日期证据一律记入 lesson-stats.md 的 #8 feed（#425 分离），本节不再追加

### 9. 执行仍是瓶颈
- paper 累计 369 笔 +69.24 USD（10/31 canonical，本批 -5.9569 高带爆冷）；10/29-10/31 三日 -0.64/+0/-5.96，四日连亏后 10/28 +9.85 反弹再回落

### 10. 欧洲主流联赛开季强势（观察，2026-08-26 新增；2026-09-11 再修正；2026-10-20 更新）
- epl 样本 72 场胜率 51.4%（10/24 本批 Ipswich ❌ +1 +0）；条目维持 0.45 观察期
- **观察假设**: 开季前 4-6 轮对 epl 0.55 以下 leading probability 谨慎（待 shadow 验证）

### 11. ⚠️ 数据基础设施风险（2026-08-29 新增）
- live DB 重置导致统计基准清零：所有"样本≥5"类调优规则在 live 库暂时全部无法触发
- **教训**: 重大数据操作（reset/migration）应预先通知复盘 cron 并约定统计口径切换日，避免误读样本=1 的胜率

### 12. 周末大批量结算的平局集中风险（2026-09-06 新增；2026-09-13 强证据；2026-10-12 五次复现）
- 9/5 周六 18 场 7 平局；9/12 周六 16 场再现 7 平局；9/20（周日）16 市场 5 平局；10/10-11 周末批与 10/11 周日档继续 draw 集中
- **观察假设**: 周末跨联赛大批（≥10 场）场次中，对 draw 概率 ≥0.26 且 top <0.56 的场次考虑跳过或降级（待 shadow 验证；与教训 #2/#8 同源）
- 与 #2 一并作为 v1.3.0 shadow 的 hypothesis 参考
- **已裁定（2026-10-01）**：draw 集中风险定性为周末联赛批现象；此后每日带日期证据/反向注记一律记入 lesson-stats.md 的 #12 feed（#425 分离），本节不再追加

### 13. Hindsight 归因积累画像（2026-09-11 汇总；2026-10-24 更新）
- 已完成 59 场错误市场归因：**research_gap 5 场**（9/12 Villa-Forest、9/20 Nice-Lille、9/20 Depor-Betis、9/20 Atlético-Real、9/20 Paderborn-Hoffenheim）——其余绝大多数为 execution_of_known_risk 与 match_variance
- **2026-10-24 run（drain 1/2）**：5479421 Stuttgart-Gladbach（execution_of_known_risk：contrary_case 已列 5 伤+欧战拥塞+对手同级，客胜 0.27 已知风险兑现；specialist 外网不可达，归因基于 #333 结算事实+决策 artifact，reliability_note 已声明）；5479429 Ipswich-Forest promote exit 4（post_match_evidence 空，specialist 同因外网不可达）留 pending
- **pending 剩余 1 场**（5479429，下一次 run 重派）；#436 自动迁移连续第三日无人工 reconcile；repo_staged_unpromoted=[5479429]（validation failed staging 保留）
- ⚠️ specialist 外网不可达（search 0 结果 + web_fetch 私网阻断）连续第二日影响 post-match evidence 质量（10/23 5383472、10/24 两场均受限）——多源交叉印证缺失，归因结论可靠性降级，登记遗留观察
- 含义：miss 主要不是"漏查信号"而是"已知风险下注"与"随机性"；missing-signals 登记表维持既有条目

### 14. edge-sized-v2 影子与主策略分歧（2026-09-10 新增；2026-10-15 更新）
- 10/15 强兑现样本：Feyenoord-Como 同市场 conservative away 0.44 ❌ vs edge-sized-v2 home ✅ +18.72（单笔最大贡献）；高方差定性维持，继续 shadow 积累
- 10/14 新增 5 笔 edge-sized-v2 单待结算

### 15. 🧬 shadow 实验状态核对（2026-09-13 新增；2026-10-24 更新）
- **v1.2.0 已退役**（retired，112 对历史窗口 hit 63.4%）；**active shadow exp-69ec057dae14a186（v1.3.0，minimum_top_gap 0.10→0.12）status=hold**：当前 153 样本 106 中（69.3%）；HOLD 阻塞项仍为 eval 侧证据缺口（candidate/baseline_eval_missing，low_confidence，sidecar 域）
- evolution review（10/24，resolved 596 样本）：active_shadow_exists_no_new_proposal，不生成新 proposal
- lesson lifecycle：L005 process_invariant 有效（valid_until 2027-09）；其余 lesson 状态以 lesson-registry 为准
- lineage_warning 复查（10/01 遗留）：evo-20261001-001 proposal 无 cited-lessons record——实验继续 hold，无进一步影响

## 🎚️ 调优规则状态

| # | 规则 | 状态 | 详情 |
|---|---|---|---|
| 1 | 联赛门槛自动调整 | ❎ 不触发（全部维持） | sea 本批 +1 +1 至 73 样本 68.5% 仍 <70% 维持 0.40；epl 72 样本 51.4% 区间内维持 0.45；bun 57 样本 56.1%（熔断中）；ucl 69.1%（68）/lal 68.4%（95）/uel 66.3%（80）/fl1 60.6%（66）无新结算不动；bra 35.7%（28）/mls 47.1%（34）/mex 47.4%（19）再触发维持 0.45 |
| 2 | 联赛熔断 | ❎ 不触发 | epl Ipswich ❌ 观察期第 1 错（<3）；sea Torino ✅ 重置；bun Stuttgart ❌ 为熔断激活前既有决策不计入观察（熔断维持至 10-25 明日到期）；ucl 连错 2 / uel 连错 1 维持 |
| 3 | 置信度校准 | ❎ 不触发 | 样本不足 |
| 4 | 仓位动态调整 | ❎ 不触发（维持 0.012） | canonical 60.10% ≥60%，加仓后第五日，⚠️ 连续第五日下行（60.73→…→60.10）距破线仅 0.10pp 高度警戒；paper 四日连亏 |
| 5 | 跳过策略优化 | ❎ 不触发 | 无跳过准确率数据 |
