# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、
> 分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md
> #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-17 21:1x 北京时间（21:00 run：canonical 349 市场/209 命中 59.9%；今日 T-2 批 3 市场 2 中 1 错（Depor-Levante draw miss）；hindsight drain 3 全成功（5065336 execution_of_known_risk / 5114397 match_variance / 5187240 match_variance）；修复 6 场 reconcile 漂移 + 补登记 2 场；pending 3）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 349 distinct markets（T2 261 / T24 88） |
| 累计命中 | 138 条 | 209 |
| 策略级胜率 | 51.9% | 59.9% |
| 比赛级胜率 | 52.5% | 59.9% |
| paper_settled | 23 条（-$10.32） | 295 笔（+61.87 USD，executed_cost 1750.64；另排除 8 笔重复结算 -5.04） |

**live canonical 分联赛要点（performance-summary 2026-10-17 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：ucl 53 样本 38 中（71.7%，>70% 观察期维持）；kor 4/3（小样本）
- 中游偏强：lal 86 样本 59 中（68.6%，本批 -1）；uel 70 样本 48 中（68.6%）；sea 65 样本 45 中（69.2%）；fl1 58 样本 35 中（60.3%，本批 +1）；bun 51 样本 30 中（58.8%，本批 +1）
- 中游：—
- 偏弱：**epl 65 样本 31 中（47.7%）**；mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-15~16：见对应日报（10/15 欧战 MD 双日批 5/8、10/16 欧战 MD2 晚间批 13/15）
- 2026-10-17：结算 T-2 批 3 unique 市场 2 中 1 错（Frankfurt-Köln home ✅、Le Mans-Toulouse away ✅、Depor-Levante home 0.46 ❌ draw）
- 待 resolve：4182985（9/15 遗留，第 32 天）、5268743/5263920/5263867/5263902/5263907（10/16 新单 6 笔中 5 笔）

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 59.9%，差距 -10.1pp；**vs 市场热门基准 59.6%，超额 0.3pp（连续两日正超额）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- **2026-10-13 证据**：Coventry-Newcastle pick away 0.46 ❌（低带客胜再 miss）；该观察已作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）
- **2026-10-14 证据**：Sabah-Slavia pick away 0.52 ❌（欧战中低带客胜 miss 再 +1）
- **2026-10-15 证据（三连）**：Feyenoord-Como pick away 0.44 ❌、ManCity-PSG pick home 0.49 ❌、Bodø/Glimt-Dortmund pick away 0.44 ❌——单批 3 错全部落在 0.44-0.49 中低带（v1.3.0 hypothesis 目标带），且全部非 draw miss
- **2026-10-16 证据**：5187240 Sparta-Lillestrøm pick home 0.58 ❌、5211969 NEC-Levski pick home 0.44 ❌（均 draw miss；10/17 run 完成前者归因=match_variance 补时绝平）
- **2026-10-17 证据**：5226620 Depor-Levante pick home 0.46 ❌（draw，中带 miss 再 +1）

### #8 五五开比赛应跳过 — 每日证据
- 10/15 ManCity-PSG 0.49 ❌ 为该场景再 +1（欧战豪门对决中带）；10/17 无新增

### #12 周末大批量结算的平局集中风险 — 每日证据
- 10/15 反向注记：本批 3 错全部非 draw miss（欧战 MD 周中批），draw 集中风险主要在周末联赛批
- 10/17 注记：本批唯一 miss 为 draw（Depor-Levante），周六 T-2 小批；10/16 晚间批 2 错也均 draw miss——周中欧战批 draw miss 亦不罕见，#12 定性维持周末联赛批为主但弱化限定
