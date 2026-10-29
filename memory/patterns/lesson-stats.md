# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-29 21:1x 北京时间（21:00 run：意甲批 3 unique 市场 1 中（Venezia-Inter away ✅ / Milan-Bologna ❌ 爆冷 2-4 / Genoa-Juventus ❌ 爆冷 2-0））；canonical 444 市场/267 命中 60.14% 再度跌破 60% 线（-0.18pp，破线第三日），仓位维持 0.012 待人工裁定；sea 观察期 2 连错距熔断仅 1 场；Hindsight specialist 2/2 委派超时（180s staging 未现）pending 2 待 drain；paper_cash 75.84→75.20（本批 -0.64）；#2/#8/#12 feed 更新；T-2 容量 suggest_scale_up）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 444 distinct markets（T2 356 / T24 88） |
| 累计命中 | 138 条 | 267 |
| 策略级胜率 | 51.9% | 60.1% |
| 比赛级胜率 | 52.5% | 60.1% |
| paper_settled | 23 条（-$10.32） | 366 笔（+75.84 USD，executed_cost 2180.40；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 2 笔 -0.64 后约 +75.20） |

**live canonical 分联赛要点（performance-summary 2026-10-29 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：kor 4/3（小样本）；sea 85 样本 59 中（69.4%，10/29 本批 +3 +1（Inter ✅ Milan ❌ Genoa ❌）自 70.7% 回落跌出 >70%，⚠️ sea 观察期 2 连错距熔断仅 1 场）
- 中游偏强：ucl 68 样本 47 中（69.1%，无新 ucl 结算）；lal 101 样本 69 中（68.3%，无新 lal 结算）；uel 80 样本 53 中（66.3%，无新 uel 结算）
- 中游：fl1 69 样本 42 中（60.9%，无新 fl1 结算）；bun 64 样本 35 中（54.7%，无新 bun 结算）；epl 77 样本 39 中（50.6%，无新 epl 结算）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-27：周中空窗单市场批 1 unique 市场 1 中（100%）：Sevilla-Osasuna ✅（home，paper +2.5162）；Hindsight #436 自动迁移 8 场 pending 清零（含 10/26 超时 5 场补迁移）；paper_cash 65.99
- 2026-10-28：意甲中周补赛批 3 unique 市场 3 中（100%）：Sassuolo-Lazio ✅（away 0.47，+3.3178）、Roma-Cagliari ✅（home 0.76，+1.8864）、Torino-Como ✅（away 0.56，+4.6464）——paper 本批 +9.8506 至 75.84 连续第二日盈利；Hindsight #436 补落账 8 场（state 滞后 ledger 修复），pending 0，无错误样本
- 2026-10-29：意甲批 3 unique 市场 1 中 2 错（33.3%，2 爆冷方向 miss）：Venezia-Inter ✅（away，paper +2.3128）、Milan-Bologna ❌（实际 away 2-4，主场惨败爆冷）、Genoa-Juventus ❌（pick away 0.54，实际 home 2-0 爆冷，paper -2.9538）——paper 本批 -0.6410 至约 75.20；Hindsight specialist 2/2 委派超时（staging 180s 未现），pending 2 待下次 drain；sea 观察期 2 连错（<3 不触发）
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.1%，差距 -9.9pp；**vs 市场热门基准 59.9%，超额 +0.2pp（连续第十三日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- **2026-10-13 证据**：Coventry-Newcastle pick away 0.46 ❌；该观察已作为 hypothesis 依据进入 shadow v1.3.0（minimum_top_gap 0.10→0.12）
- **2026-10-14 证据**：Sabah-Slavia pick away 0.52 ❌
- **2026-10-15 证据（三连）**：Feyenoord-Como 0.44 ❌、ManCity-PSG 0.49 ❌、Bodø/Glimt-Dortmund 0.44 ❌——单批 3 错全落 0.44-0.49 中低带且全部非 draw miss
- **2026-10-16 证据**：Sparta-Lillestrøm 0.58 ❌、NEC-Levski 0.44 ❌（均 draw miss）
- **2026-10-17 证据**：Depor-Levante 0.46 ❌（draw）
- **2026-10-18 证据（德甲批）**：Bremen-Paderborn 0.56 ❌（draw）、Hamburg-Stuttgart 0.54 ❌（home 爆冷）、Lille-Brest 0.48 ❌（draw）
- 2026-10-20：无新增
- **2026-10-21 证据（双 miss）**：Fenerbahçe-Slavia 0.46 ❌（draw）、Stuttgart-Atlético 0.48 ❌（draw）；另 Porto-PSV 0.65 中带客胜爆冷（超目标带）
- **2026-10-22 证据（三连）**：Lille-Galatasaray pick home 0.44 ❌（2-4 客胜）、Levante-Athletic pick away 0.45 ❌（1-3 主胜，T24 延期场）、Bayern-Arsenal pick home 0.44 ❌（2-2 draw）——本批 4 错中 3 个落 0.44-0.45 目标带（两方向爆冷 + 1 draw miss）；另 Sporting-LASK 0.75 为高概率带 miss（超目标带，记 lessons #4 语境）；Lille 归因=match_variance（away 路径 contrary_case 已列）
- 2026-10-23：目标带零新增——本批 5 错最低 0.53（Lech-Sunderland），miss 重心整体上移至 0.5-0.7 中高带
- **2026-10-24 证据**：Ipswich-Forest pick away 0.42 ❌（1-1 draw）——目标带 +1（<0.50 且 draw miss）；另 Stuttgart-Gladbach 0.73 为高概率带 miss（超目标带，记 lessons #4 语境；归因=execution_of_known_risk，contrary_case 已列伤停+欧战拥塞）
- **2026-10-25 证据**：Köln-Schalke pick home 0.47 ❌（0-0 draw）——目标带 +1（<0.50 且 draw miss，归因=execution_of_known_risk：Dallinga 伤缺+Schalke 攻击乏力赛前已知，draw 0.28 定价不足）；另 Chelsea-Tottenham 0.51 为中带 miss（贴边，match_variance）
- **2026-10-26 证据（周日批回补）**：Hull-Brentford miss（决策维度）、Atalanta-Frosinone 0.65+ 中带 miss、Monaco-Lille miss、Hoffenheim-Leverkusen miss、Barcelona-Real Madrid 高带 miss（El Clásico ❌）——本批 5 错无 <0.50 目标带 miss（概率带明细以 10/26 日报为准）
- 2026-10-27：无新增（单市场批 Sevilla-Osasuna ✅ 命中）
- **2026-10-28 反向注记**：Sassuolo-Lazio pick away 0.47 ✅ 命中——目标带概率同样可以兑现，低带风险属组合条件问题（与 10/21 Bournemouth 0.43 ✅ 同类反例）
- **2026-10-29 证据**：Genoa-Juventus pick away 0.54 ❌（2-0 home 爆冷）——0.54 属中带贴边（≥0.50）非严格目标带，但与 #2"中低带+组合条件"画像连续（归因待 Hindsight drain 后补充）；Milan-Bologna ❌ pick 概率以 Hindsight artifact 为准（待 drain）

### #8 五五开比赛应跳过 — 每日证据
- 10/15 ManCity-PSG 0.49 ❌ 再 +1；10/18 Lille-Brest 0.48 ❌ 贴边；10/21 Stuttgart-Atlético 0.48 ❌ + Fenerbahçe-Slavia 0.46 ❌ 贴边
- 2026-10-22 证据：Bayern-Arsenal 0.44 ❌（<0.50 且 draw miss）贴边再 +1；Lille-Galatasaray 0.44 ❌、Levante-Athletic 0.45 ❌ 同批贴边（<0.50 非 draw miss）
- 2026-10-23：无新增（本批无 <0.50 miss）
- **2026-10-24 证据**：Ipswich-Forest 0.42 ❌（<0.50 且 draw miss）+1
- **2026-10-25 证据**：Köln-Schalke 0.47 ❌（<0.50 且 draw miss）+1；Chelsea-Tottenham 0.51 ❌ 贴边（≥0.50，非目标带）
- 2026-10-26：无新增（本批无 <0.50 miss）
- 2026-10-27：无新增（单市场批全中）
- 2026-10-28：无新增（意甲批全中；Sassuolo-Lazio 0.47 ✅ 为目标带反向注记，非 miss）
- **2026-10-29 证据**：Genoa-Juventus 0.54 ❌（≥0.50 贴边，非 draw miss，home 爆冷）——贴边注记（非严格 <0.50 目标带）；Milan-Bologna pick 概率待 Hindsight drain 后核对

### #12 周末大批量结算的平局集中风险 — 每日证据
- 10/18 周六批 6 错中 4 draw miss（#12 第六次强复现）；10/21 欧冠周二批 3 错中 2 draw miss
- 2026-10-22 注记：欧战 MD3 周三批 4 错中仅 1 draw miss，其余 3 个为方向性爆冷——周中欧战批 miss 结构从 draw 主导转向爆冷主导；#12 定性维持周末联赛批为主
- 2026-10-23 注记：周四欧战批 5 错中 3 draw miss（0.53/0.65/0.69）+ 2 客胜爆冷（0.56/0.65）——draw+爆冷混合结构连续第二日；draw miss 全部落在中高概率带（pick ≥0.53）
- 2026-10-24 注记：周五联赛批 2 错 = 1 draw miss（Ipswich 0.42，目标带）+ 1 客胜爆冷（Stuttgart 0.73，高带）——混合结构延续
- **2026-10-25 注记**：周六联赛批 7 市场 2 错 = 1 draw miss（Köln 0.47，目标带）+ 1 客胜爆冷（Chelsea 0.51，中带）——爆冷与 draw 各一，#12 集中现象未复现（决策维度 71.4% 强反弹）；bun 熔断到期（10-25）后首场 bun 结算（Köln ❌）为熔断期间既有决策，不计入到期后观察
- **2026-10-26 注记（回补）**：周日联赛批 11 市场 5 错 = 3 draw miss + 2 爆冷方向 miss（含 El Clásico Barcelona-Real Madrid ❌）——#12 第七次复现（周末批 3+ draw miss）
- 2026-10-27：无新增（单市场批全中，周中空窗）
- 2026-10-28：无新增（意甲中周补赛批 3/3 全中，周中非大批量结算窗口）
- 2026-10-29 注记：意甲周中批 2 错均为方向爆冷（Milan 主场 2-4 / Genoa 2-0 胜尤文），无 draw miss——周中批爆冷主导结构延续，#12 定性维持周末联赛批为主
