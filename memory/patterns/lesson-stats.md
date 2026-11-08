# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py` 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-11-08 21:1x 北京时间（21:00 run：周六跨日批 15 unique 市场 10 中 5 错 66.7%——sea 2 错（Cagliari ❌ 爆冷/Torino ❌ draw）、Fulham ❌ draw、Forest-City ❌、Osasuna ❌ draw；paper 本日 -1.51 至 81.53；canonical 499 市场/304 命中 60.9%；Hindsight drain 3 场（6091103 无预测错误 match_variance、6163400/6163449 execution_of_known_risk），pending 3；uel 熔断维持至 11-13；T-2 suggest_scale_up）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 499 distinct markets（T2 411 / T24 88） |
| 累计命中 | 138 条 | 304 |
| 策略级胜率 | 51.9% | 60.9% |
| 比赛级胜率 | 52.5% | 60.9% |
| paper_settled | 23 条（-$10.32） | 388 笔（+81.53 USD，executed_cost 2281.44；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 7 笔 -1.51） |

**live canonical 分联赛要点（daily_review_pipeline 2026-11-08 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：ucl 81 样本 58 中（71.6%，UCL MD4 跨窗口补账，本日无新 ucl 结算）；sea 92 样本 63 中（68.5%，本批 +4 中 2，跌出 >70%）
- 中游偏强：uel 93 样本 62 中（66.7%，熔断中无新结算）；fl1 73 样本 46 中（63.0%，本批 Auxerre ✅ PSG ✅ +2 全中）
- 中游：lal 107 样本 73 中（68.2%，本批 Osasuna ❌ + Valencia-Real Madrid ✅）；bun 71 样本 41 中（57.7%，本批 Leipzig/Dortmund/Mainz ✅ +3 全中）
- 中游偏弱：epl 82 样本 41 中（50.0%，本批 Arsenal ✅ + Fulham ❌ + Forest-City ❌）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-11-08：周六跨日批 15 unique 市场 10 中 5 错（66.7%）：Cagliari-Frosinone ❌（pick away 0.47，home 1-0 爆冷，execution_of_known_risk）、Torino-Lecce ❌（pick home 0.48，draw 1-1，execution_of_known_risk）、Fulham-Newcastle ❌（draw miss，pending 归因）、Forest-City ❌（home 胜，pending）、Osasuna-Athletic ❌（draw miss，pending），其余 10 场 ✅（含 bun 3 场/fl1 2 场全中）；paper 本日 -1.51 至 81.53；Hindsight drain 3 场全链成功，pending 3
- 2026-11-07：空窗日（0 新 resolved；周五晚批 5 场在途全部在本窗口结算）；当日工作为 11-06 state.json 事故修复 + drain 昨留 3 场 UEL pending
- 2026-11-06：UEL MD4 周四批 13 unique 市场 6 中 7 错（46.2%）；uel 批尾 3+1 连错触发 7 天熔断至 11-13；Hindsight drain 3/3，登记表 +3
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.9%，差距 -9.1pp；**vs 市场热门基准 60.7%，超额 +0.2pp（连续第十八日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-11-03 证据：Newcastle-Everton pick home 0.45 ❌（0-1 客胜）——严格 <0.50 目标带 miss，与 #2 画像连续（归因 pending，待 specialist 重派后复核是否含研究缺口）
- 2026-11-08 证据：Cagliari-Frosinone pick away 0.47 ❌（home 1-0 爆冷）——严格 <0.50 目标带 miss，与 #2 画像连续（归因 execution_of_known_risk：contrary 分支已注册，权重不足）

### #8 五五开比赛应跳过 — 每日证据
- 2026-11-03 证据：Newcastle-Everton 0.45 ❌（<0.50，#8 目标带 miss；与 #2 同源）
- 2026-11-08 证据：Cagliari-Frosinone 0.47 ❌（<0.50，#8 目标带 miss；与 #2 同源）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-11-03 注记：周二跨日批 2 错均为方向性爆冷（0-3 / 0-1 客胜），无 draw miss；#12 定性维持周末联赛批为主
- 2026-11-08 证据：**周六跨日批 5 错中 3 个 draw miss（Torino 1-1、Fulham、Osasuna）——#12 周末平局集中风险再现**；已归因 2 场均 execution_of_known_risk（draw 分支已预注册但权重不足），「低迷进攻方互撞 draw 权重系统性低估」模式与 10 月多场同构
