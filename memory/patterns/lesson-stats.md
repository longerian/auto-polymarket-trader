# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-11-01 21:1x 北京时间（21:00 run：5 unique 市场全部结算 4 命中 1 错——Schalke-Leipzig ✅、Tottenham-Crystal Palace ✅、Betis-Málaga ✅、Troyes-Le Mans ✅、Leverkusen-Stuttgart ❌（pick home，实际 away 2-4，paper 本批全部 not_executed 无现金流影响））；canonical 450 市场/271 命中 60.2%（+0.2pp 重返 60% 线上）；Hindsight 5852322 K3 委派 a1 全链完成（research_gap：伤停名单+H2H 双缺口，2 条 missing-signals 登记，pending 0）；T-2 suggest_scale_up 连续第三日（3 个 slot drain>90min）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 450 distinct markets（T2 362 / T24 88） |
| 累计命中 | 138 条 | 271 |
| 策略级胜率 | 51.9% | 60.2% |
| 比赛级胜率 | 52.5% | 60.2% |
| paper_settled | 23 条（-$10.32） | 369 笔（+69.24 USD，executed_cost 2195.26；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 1 笔 -5.9569） |

**live canonical 分联赛要点（daily_review_pipeline 2026-11-01 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：kor 4/3（小样本）；sea 85 样本 59 中（69.4%，无新 sea 结算，⚠️ 观察期 2 连错距熔断仅 1 场）；ucl 68 样本 47 中（69.1%，无新 ucl 结算）
- 中游偏强：lal 103 样本 70 中（68.0%，本批 Betis-Málaga ✅ +1 +1 自 67.6% 回升）；uel 80 样本 53 中（66.3%，无新 uel 结算）
- 中游：fl1 70 样本 43 中（61.4%，本批 Troyes-Le Mans ✅ +1 +1）
- 中游偏弱：bun 66 样本 36 中（54.5%，本批 Schalke ✅ + Leverkusen ❌ +2 +1）；epl 78 样本 40 中（51.3%，本批 Tottenham-Crystal Palace ✅ +1 +1）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-11-01：跨日批 5 unique 市场 4 中 1 错（80%）：Schalke-Leipzig ✅（away 0-2 客胜）、Leverkusen-Stuttgart ❌（pick home 0.52，实际 away 2-4，本赛季主场首败）、Tottenham-Crystal Palace ✅（home）、Betis-Málaga ✅（home）、Troyes-Le Mans ✅（home）——全部 not_executed，paper_cash 69.24 不变；Hindsight 5852322 K3 a1 spawn→staging(30s)→promote(编排层修正 2 处 source_type 枚举)→消费全链完成（research_gap），pending 0
- 2026-10-30：无新结算（周六空窗日）；Hindsight #436 批量迁移 8 场 pending→analyzed
- 2026-10-31：（见下）意甲批 3 unique 市场 1 中 2 错（33.3%）：Venezia-Inter ✅（away，+2.3128）、Milan-Bologna ❌（away 2-4 主场惨败）、Genoa-Juventus ❌（pick away 0.54，home 2-0 爆冷，-2.9538）——paper 本批 -0.6410；sea 观察期 2 连错；Hindsight specialist 2/2 超时 pending 2
- 2026-10-31：西甲单市场批 1 unique 0 中（0%）：Villarreal-Espanyol ❌（pick home 0.71，实际 away 0-1 高带爆冷，paper -5.9569）——paper_cash 75.20→69.24；Hindsight 5797216 K3 a1 全链完成（execution_of_known_risk），pending 0
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.2%，差距 -9.8pp；**vs 市场热门基准 60.0%，超额 +0.2pp（连续第十五日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-10-28 反向注记：Sassuolo-Lazio pick away 0.47 ✅ 命中——目标带概率同样可以兑现（与 10/21 Bournemouth 0.43 ✅ 同类反例）
- 2026-10-29 证据：Genoa-Juventus pick away 0.54 ❌（2-0 home 爆冷）——0.54 属中带贴边非严格目标带，与 #2"中低带+组合条件"画像连续
- 2026-11-01：无新增（本批唯一 miss 为 Leverkusen pick home 0.52 中带，非 <0.50 目标带；归因 research_gap 记 missing-signals）

### #8 五五开比赛应跳过 — 每日证据
- 2026-10-29 证据：Genoa-Juventus 0.54 ❌（≥0.50 贴边，非严格 <0.50 目标带）
- 2026-11-01：无新增（本批无 <0.50 miss）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-10-29 注记：意甲周中批 2 错均为方向爆冷，无 draw miss——周中批爆冷主导结构延续
- 2026-10-31 注记：周六单市场批 miss 为高带方向爆冷（Villarreal 0.71 ❌ 0-1），无 draw miss，#12 定性维持周末联赛批为主
- 2026-11-01 注记：周日晚跨日批 4/5 命中，唯一 miss 为方向性爆冷（Leverkusen 主场首败 2-4），无 draw miss
