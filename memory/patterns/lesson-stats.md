# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-11-02 21:0x 北京时间（21:00 run：4 unique 市场全部结算 4 命中 0 错——Frankfurt-Hamburg ✅、Juventus-Napoli ✅、Marseille-Toulouse ✅、Athletic-Real Sociedad ✅）；canonical 455 市场/276 命中 60.7%（+0.5pp）；paper 本日 +19.23（步骤 2 追加结算 9 笔：8 中 1 错 -5.92）paper_cash 88.47 创新高；sea 70.1% 重返 >70% 再触发维持 0.40，sea 熔断警戒解除（连续错误归 0）；Hindsight 无新错误市场 pending 0；T-2 容量回落 lanes_sufficient

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 455 distinct markets（T2 367 / T24 88） |
| 累计命中 | 138 条 | 276 |
| 策略级胜率 | 51.9% | 60.7% |
| 比赛级胜率 | 52.5% | 60.7% |
| paper_settled | 23 条（-$10.32） | 378 笔（+88.47 USD，executed_cost 2236.73；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 9 笔 +19.23） |

**live canonical 分联赛要点（daily_review_pipeline 2026-11-02 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：sea 87 样本 61 中（**70.1%，本批 Juventus-Napoli ✅ +1 +1 重返 >70% 再触发，一调一停维持 0.40；熔断警戒解除**）；kor 4/3（小样本）
- 中游偏强：lal 104 样本 71 中（68.3%，本批 Athletic-Real Sociedad ✅ +1 +1）；ucl 68 样本 47 中（69.1%，无新 ucl 结算）；uel 80 样本 53 中（66.3%，无新 uel 结算）
- 中游：fl1 71 样本 44 中（62.0%，本批 Marseille-Toulouse ✅ +1 +1）
- 中游偏弱：bun 67 样本 37 中（55.2%，本批 Frankfurt-Hamburg ✅ +1 +1）；epl 78 样本 40 中（51.3%，无新 epl 结算）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-11-02：跨日批 4 unique 市场 4 中 0 错（100%）：Frankfurt-Hamburg ✅（home）、Juventus-Napoli ✅（home）、Marseille-Toulouse ✅（home）、Athletic-Real Sociedad ✅（home）——步骤 2 另结算 10/30-31 批 9 笔（8 中 1 错：pick home 0.59 客胜 -5.92），paper 本日 +19.23 至 88.47；Hindsight 无新错误市场，#436 迁移 8 场后 pending 0
- 2026-11-01：跨日批 5 unique 市场 4 中 1 错（80%）：Schalke-Leipzig ✅、Tottenham-Crystal Palace ✅、Betis-Málaga ✅、Troyes-Le Mans ✅、Leverkusen-Stuttgart ❌（research_gap：伤停+H2H 双缺口）；paper_cash 69.24
- 2026-10-31：意甲批 3 市场 1 中 2 错 + 西甲单市场 0 中（Villarreal 0.71 ❌ -5.96）；sea 观察期 2 连错警戒（本日已被 Juventus ✅ 解除）
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.7%，差距 -9.3pp；**vs 市场热门基准 60.4%，超额 +0.2pp（连续第十六日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-10-28 反向注记：Sassuolo-Lazio pick away 0.47 ✅ 命中——目标带概率同样可以兑现（与 10/21 Bournemouth 0.43 ✅ 同类反例）
- 2026-10-29 证据：Genoa-Juventus pick away 0.54 ❌（2-0 home 爆冷）——0.54 属中带贴边非严格目标带，与 #2"中低带+组合条件"画像连续
- 2026-11-01：无新增（本批唯一 miss 为 Leverkusen pick home 0.52 中带，非 <0.50 目标带；归因 research_gap 记 missing-signals）
- 2026-11-02：无新增（本批 0 miss；步骤 2 补结算唯一 miss 为 10/30 批 pick home 0.59 中高带）

### #8 五五开比赛应跳过 — 每日证据
- 2026-10-29 证据：Genoa-Juventus 0.54 ❌（≥0.50 贴边，非严格 <0.50 目标带）
- 2026-11-01：无新增（本批无 <0.50 miss）
- 2026-11-02：无新增（本批 0 miss）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-10-29 注记：意甲周中批 2 错均为方向爆冷，无 draw miss——周中批爆冷主导结构延续
- 2026-10-31 注记：周六单市场批 miss 为高带方向爆冷（Villarreal 0.71 ❌ 0-1），无 draw miss
- 2026-11-01 注记：周日晚跨日批 4/5 命中，唯一 miss 为方向性爆冷（Leverkusen 主场首败 2-4），无 draw miss
- 2026-11-02 注记：周一跨日批 4/4 全中，无 miss 无 draw miss；#12 定性维持周末联赛批为主
