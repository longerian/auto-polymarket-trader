# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、
> 分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md
> #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-21 21:0x 北京时间（21:00 run：欧冠 MD3 周二批 7 unique 市场 4 中 3 错 57.1%，ucl 60 样本 42 中 70.0% 恰落边界未触发、维持 0.43；canonical 389 市场/236 命中 60.7% 连续第二日站上 60% 线、仓位 0.012；Hindsight #436 自动迁移 8 + drain 3/3 全成功（均 match_variance），**pending 首次清零**；paper_cash 本批 -3.59 至 108.90；T-2 容量 suggest_scale_up（drain 150.3min））

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 389 distinct markets（T2 301 / T24 88） |
| 累计命中 | 138 条 | 236 |
| 策略级胜率 | 51.9% | 60.7% |
| 比赛级胜率 | 52.5% | 60.7% |
| paper_settled | 23 条（-$10.32） | 329 笔（+108.90 USD，executed_cost 1956.84；另排除 8 笔重复结算 -5.04） |

**live canonical 分联赛要点（performance-summary 2026-10-21 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：**ucl 60 样本 42 中（70.0%，本批 +7 样本 +4 中，恰好落在 70% 边界未 >70%）**；kor 4/3（小样本）
- 中游偏强：lal 93 样本 65 中（69.9%，无新 lal 结算）；uel 70 样本 48 中（68.6%，无新 uel 结算）；sea 72 样本 49 中（68.1%，无新 sea 结算）；fl1 66 样本 40 中（60.6%，无新 fl1 结算）
- 中游：bun 56 样本 32 中（57.1%，熔断中至 10-25，无新 bun 结算）；epl 71 样本 37 中（52.1%，无新 epl 结算）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-19：结算周日批 10 unique 市场 7 中 3 错（70%）：命中 Celta-Alavés ✅、Paris FC-Rennes ✅、Forest-Arsenal ✅、Milan-Atalanta ✅、Málaga-Real Sociedad ✅、Lyon-Nice ✅、Real Madrid-Sevilla ✅；miss Le Havre-Auxerre ❌、Lorient-Monaco ❌、Juventus-Lazio ❌（3 错全为方向性爆冷）
- 2026-10-20：周中空窗单市场批 1 unique 市场 1 中 0 错（Tottenham-Coventry ✅，paper +4.22）
- 2026-10-21：欧冠 MD3 周二批 7 unique 市场 4 中 3 错（57.1%，全 ucl）：命中 Sabah-Dortmund ✅（away 0.76）、Roma-Slovan Bratislava ✅（home 0.88）、Liverpool-Villarreal ✅（home 0.64）、Napoli-Bodø/Glimt ✅（home）；miss Fenerbahçe-Slavia ❌（pick home 0.46，2-2 draw）、Stuttgart-Atlético ❌（pick away 0.48，1-1 draw，10 人 Atlético 扳平）、Porto-PSV ❌（pick home 0.65，0-1 客胜爆冷）——2 draw miss + 1 客胜爆冷，paper 净 -3.59
- 待 resolve：4182985（9/15 遗留，第 36 天）

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.7%，差距 -9.3pp；**vs 市场热门基准 60.4%，超额 +0.3pp（连续第六日正超额）**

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
- **2026-10-21 证据（双 miss）**：5383472 Fenerbahçe-Slavia pick home 0.46 ❌（draw，2-2）、5409629 Stuttgart-Atlético pick away 0.48 ❌（draw，1-1）——本批 3 错中 2 个落 0.44-0.49 目标带且均为 draw miss；另 5409388 Porto-PSV 0.65 为中带客胜爆冷（contrary_case 已列路径，超出 #2 目标带）；两 draw miss 均 10/21 归因=match_variance

### #8 五五开比赛应跳过 — 每日证据
- 10/15 ManCity-PSG 0.49 ❌ 为该场景再 +1（欧战豪门对决中带）；10/18 Lille-Brest 0.48 ❌ 勉强贴边（<0.50 且 draw miss），10/17 无新增；10/20 无新增
- **2026-10-21 证据**：5409629 Stuttgart-Atlético 0.48 ❌（<0.50 且 draw miss，10 人对手扳平）贴边再 +1；5383472 0.46 ❌ 同批贴边（<0.50 draw miss）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 10/15 反向注记：本批 3 错全部非 draw miss（欧战 MD 周中批）
- 10/16-10/17 注记：周中欧战批 draw miss 亦不罕见，#12 定性维持周末联赛批为主但弱化限定
- **2026-10-18 证据（强复现）**：周六欧洲大联批 14 unique 市场 6 错中 **4 个 draw miss（66.7%）**——Union Berlin-Dortmund、Bremen-Paderborn、Villarreal-Elche、Lille-Brest 全平；与 9/5、9/12、9/20、10/10-11 模式一致，#12 第六次强复现
- 10/20：无新增（周中空窗单市场全中）
- **2026-10-21 注记**：欧冠 MD3 周二批 3 错中 2 个 draw miss（66.7%），延续 10/16-10/17 "周中欧战批 draw miss 不罕见" 的弱化限定；#12 定性维持周末联赛批为主
