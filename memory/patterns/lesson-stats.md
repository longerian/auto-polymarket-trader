# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-11-03 21:0x 北京时间（21:00 run：3 unique 市场结算 1 中 2 错——Atalanta-Parma ❌ 0-3 客胜爆冷、Newcastle-Everton ❌ 0-1、Depor-Osasuna ✅）；canonical 458 市场/277 命中 60.5%（-0.2pp）；paper 本日 -5.43 至 83.04；epl 观察期第 1 错；Hindsight 5950785 已归因（match_variance，specialist 全链成功）、5957352 specialist 超时留 pending 1；T-2 容量 lanes_sufficient 连续第二日

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 458 distinct markets（T2 370 / T24 88） |
| 累计命中 | 138 条 | 277 |
| 策略级胜率 | 51.9% | 60.5% |
| 比赛级胜率 | 52.5% | 60.5% |
| paper_settled | 23 条（-$10.32） | 381 笔（+83.04 USD，executed_cost 2248.55；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 3 笔 -5.43） |

**live canonical 分联赛要点（daily_review_pipeline 2026-11-03 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：sea 88 样本 62 中（70.5%，无新 sea 结算，维持 >70% 观察期 0.40）；kor 4/3（小样本）
- 中游偏强：lal 105 样本 72 中（68.6%，本批 Depor-Osasuna ✅ +1 +1）；ucl 68 样本 47 中（69.1%，无新 ucl 结算）；uel 80 样本 53 中（66.3%，无新 uel 结算）
- 中游：fl1 71 样本 44 中（62.0%，无新 fl1 结算）
- 中游偏弱：bun 67 样本 37 中（55.2%，无新 bun 结算）；epl 79 样本 40 中（50.6%，本批 Newcastle-Everton ❌ +1 +0，观察期第 1 错）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-11-03：跨日批 3 unique 市场 1 中 2 错（33.3%）：Atalanta-Parma ❌（pick home 0.67，away 0-3 爆冷，归因 match_variance：门将 Daffara 满分+乌龙，xG 2.80 vs 0.36 被浪费）、Newcastle-Everton ❌（pick home 0.45，away 0-1，归因 pending）、Depor-Osasuna ✅（home）；paper 本日 -5.43 至 83.04；Hindsight 5950785 specialist 全链成功（match_variance）、5957352 超时 bail-out 留 pending 1
- 2026-11-02：跨日批 4 unique 市场 4 中 0 错（100%）：Frankfurt-Hamburg ✅、Juventus-Napoli ✅、Marseille-Toulouse ✅、Athletic-Real Sociedad ✅——步骤 2 另结算 10/30-31 批 9 笔（8 中 1 错），paper 本日 +19.23 至 88.47
- 2026-11-01：跨日批 5 unique 市场 4 中 1 错（80%）：Schalke-Leipzig ✅、Tottenham-Crystal Palace ✅、Betis-Málaga ✅、Troyes-Le Mans ✅、Leverkusen-Stuttgart ❌（research_gap：伤停+H2H 双缺口）
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.5%，差距 -9.5pp；**vs 市场热门基准 60.3%，超额 +0.2pp（连续第十七日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-10-28 反向注记：Sassuolo-Lazio pick away 0.47 ✅ 命中——目标带概率同样可以兑现（与 10/21 Bournemouth 0.43 ✅ 同类反例）
- 2026-10-29 证据：Genoa-Juventus pick away 0.54 ❌（2-0 home 爆冷）——0.54 属中带贴边非严格目标带，与 #2"中低带+组合条件"画像连续
- 2026-11-01：无新增（本批唯一 miss 为 Leverkusen pick home 0.52 中带，非 <0.50 目标带；归因 research_gap 记 missing-signals）
- 2026-11-02：无新增（本批 0 miss；步骤 2 补结算唯一 miss 为 10/30 批 pick home 0.59 中高带）
- 2026-11-03 证据：Newcastle-Everton pick home 0.45 ❌（0-1 客胜）——严格 <0.50 目标带 miss，与 #2 画像连续（归因 pending，待 specialist 重派后复核是否含研究缺口）

### #8 五五开比赛应跳过 — 每日证据
- 2026-10-29 证据：Genoa-Juventus 0.54 ❌（≥0.50 贴边，非严格 <0.50 目标带）
- 2026-11-01：无新增（本批无 <0.50 miss）
- 2026-11-02：无新增（本批 0 miss）
- 2026-11-03 证据：Newcastle-Everton 0.45 ❌（<0.50，#8 目标带 miss；与 #2 同源）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-10-29 注记：意甲周中批 2 错均为方向爆冷，无 draw miss——周中批爆冷主导结构延续
- 2026-10-31 注记：周六单市场批 miss 为高带方向爆冷（Villarreal 0.71 ❌ 0-1），无 draw miss
- 2026-11-01 注记：周日晚跨日批 4/5 命中，唯一 miss 为方向性爆冷（Leverkusen 主场首败 2-4），无 draw miss
- 2026-11-02 注记：周一跨日批 4/4 全中，无 miss 无 draw miss；#12 定性维持周末联赛批为主
- 2026-11-03 注记：周二跨日批 2 错均为方向性爆冷（0-3 / 0-1 客胜），无 draw miss；#12 定性维持
