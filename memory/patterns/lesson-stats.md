# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、
> 分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md
> #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-15 21:1x 北京时间（21:00 run：canonical 331 市场/195 命中 58.9%；今日欧战 MD 批 8 市场 5 中 3 错（全部中低带 miss）；hindsight drain 3 全部 match_variance（5009117/5009062/5009024）；修复 10/14 checkpoint 漂移（5009006）；pending 11）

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

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- **2026-10-13 证据**：Coventry-Newcastle pick away 0.46 ❌（低带客胜再 miss）；该观察已作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）
- **2026-10-14 证据**：Sabah-Slavia pick away 0.52 ❌（欧战中低带客胜 miss 再 +1）
- **2026-10-15 证据（三连）**：Feyenoord-Como pick away 0.44 ❌、ManCity-PSG pick home 0.49 ❌、Bodø/Glimt-Dortmund pick away 0.44 ❌——单批 3 错全部落在 0.44-0.49 中低带（v1.3.0 hypothesis 目标带），且全部非 draw miss

### #8 五五开比赛应跳过 — 每日证据
- 10/15 ManCity-PSG 0.49 ❌ 为该场景再 +1（欧战豪门对决中带）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 10/15 反向注记：本批 3 错全部非 draw miss（欧战 MD 周中批），draw 集中风险主要在周末联赛批
