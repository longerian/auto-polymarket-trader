# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、
> 分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md
> #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-20 21:0x 北京时间（21:00 run：周中空窗单市场批 Tottenham-Coventry ✅，canonical 382 市场/232 命中 60.73% 站上 60% 线第二日、仓位 0.012 首个结算日 +4.22；无联赛门槛/熔断变更；hindsight-sync 自动迁移 8 场 pending→analyzed（#436 首次无人工 reconcile 治愈漂移）；paper_cash +4.22 至 112.50；pending 1）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 382 distinct markets（T2 294 / T24 88） |
| 累计命中 | 138 条 | 232 |
| 策略级胜率 | 51.9% | 60.7% |
| 比赛级胜率 | 52.5% | 60.7% |
| paper_settled | 23 条（-$10.32） | 324 笔（+112.50 USD，executed_cost 1922.94；另排除 8 笔重复结算 -5.04） |

**live canonical 分联赛要点（performance-summary 2026-10-20 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：ucl 53 样本 38 中（71.7%，>70% 观察期维持，无新 ucl 结算）；kor 4/3（小样本）
- 中游偏强：lal 93 样本 65 中（69.9%，距 70% 仅 0.1pp）；uel 70 样本 48 中（68.6%）；sea 72 样本 49 中（68.1%）；fl1 66 样本 40 中（60.6%）
- 中游：bun 56 样本 32 中（57.1%，无新 bun 结算，熔断中）；**epl 71 样本 37 中（52.1%，本批 +1✅ Tottenham-Coventry，区间内第二日）**
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-18：结算周六欧洲大联批 14 unique 市场 8 中 6 错（57.1%）：命中 Fulham-Hull ✅、ManCity-Ipswich ✅、Strasbourg-PSG ✅、Bologna-Inter ✅、Bayern-Leipzig ✅、Betis-Barcelona ✅、Roma-Genoa ✅、Troyes-Lens ✅；miss Union Berlin-Dortmund ❌（draw）、Hamburg-Stuttgart ❌（home 爆冷）、Bremen-Paderborn ❌（draw）、Villarreal-Elche ❌（draw）、Venezia-Napoli ❌（home 爆冷）、Lille-Brest ❌（draw）
- 2026-10-19：结算周日批 10 unique 市场 7 中 3 错（70%）：命中 Celta-Alavés ✅、Paris FC-Rennes ✅、Forest-Arsenal ✅、Milan-Atalanta ✅、Málaga-Real Sociedad ✅、Lyon-Nice ✅、Real Madrid-Sevilla ✅；miss Le Havre-Auxerre ❌（away 爆冷）、Lorient-Monaco ❌（home 爆冷）、Juventus-Lazio ❌（away 爆冷）——3 错全为方向性爆冷非 draw miss
- 2026-10-20：周中空窗单市场批 1 unique 市场 1 中 0 错（Tottenham-Coventry 主胜 ✅，paper +4.22）
- 待 resolve：4182985（9/15 遗留，第 35 天）

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.7%，差距 -9.3pp；**vs 市场热门基准 60.5%，超额 +0.3pp（连续第五日正超额）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- **2026-10-13 证据**：Coventry-Newcastle pick away 0.46 ❌（低带客胜再 miss）；该观察已作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）
- **2026-10-14 证据**：Sabah-Slavia pick away 0.52 ❌（欧战中低带客胜 miss 再 +1）
- **2026-10-15 证据（三连）**：Feyenoord-Como pick away 0.44 ❌、ManCity-PSG pick home 0.49 ❌、Bodø/Glimt-Dortmund pick away 0.44 ❌——单批 3 错全部落在 0.44-0.49 中低带（v1.3.0 hypothesis 目标带），且全部非 draw miss
- **2026-10-16 证据**：5187240 Sparta-Lillestrøm pick home 0.58 ❌、5211969 NEC-Levski pick home 0.44 ❌（均 draw miss；前者 10/17 归因=match_variance 补时绝平，后者 10/18 归因=execution_of_known_risk 连续 1-1 模式让渡不足）
- **2026-10-17 证据**：5226620 Depor-Levante pick home 0.46 ❌（draw，中带 miss；10/18 归因=match_variance 门将失误+空门中框）
- **2026-10-18 证据（德甲批）**：5263920 Bremen-Paderborn pick home 0.56 ❌（draw）、5263902 Hamburg-Stuttgart pick away 0.54 ❌（home 爆冷）、5263877 Lille-Brest pick home 0.48 ❌（draw）——周六批 4 draw miss 中 2 个 + 1 爆冷落 0.48-0.56 中带；另 5263867 Union-Dortmund 0.64 为中高带 miss（德甲熔断主驱动，超出 #2 目标带）
- 2026-10-20：无新增（单市场全中批，Tottenham 0.64 命中）

### #8 五五开比赛应跳过 — 每日证据
- 10/15 ManCity-PSG 0.49 ❌ 为该场景再 +1（欧战豪门对决中带）；10/18 Lille-Brest 0.48 ❌ 勉强贴边（<0.50 且 draw miss），10/17 无新增；10/20 无新增

### #12 周末大批量结算的平局集中风险 — 每日证据
- 10/15 反向注记：本批 3 错全部非 draw miss（欧战 MD 周中批）
- 10/16-10/17 注记：周中欧战批 draw miss 亦不罕见，#12 定性维持周末联赛批为主但弱化限定
- **2026-10-18 证据（强复现）**：周六欧洲大联批 14 unique 市场 6 错中 **4 个 draw miss（66.7%）**——Union Berlin-Dortmund、Bremen-Paderborn、Villarreal-Elche、Lille-Brest 全平；与 9/5、9/12、9/20、10/10-11 模式一致，#12 第六次强复现
- 10/20：无新增（周中空窗单市场全中）
