# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py`
> 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），
> 每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-10-31 21:2x 北京时间（21:00 run：1 unique 市场 0 命中——Villarreal-Espanyol pick home 0.71 ❌ 实际 away 0-1 高带爆冷，paper 本批 -5.9569 至 69.24）；canonical 445 市场/267 命中 60.0%（-0.1pp，跌破 60% 线第四日）；Hindsight 5797216 K3 委派 a1 promote+消费完成（execution_of_known_risk，pending 0）；specialist 沙盒网络全阻断（赛后 source ladder 不可用）；#2/#8/#12 feed 更新（无目标带 miss）；T-2 suggest_scale_up 连续第二日）

## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 445 distinct markets（T2 357 / T24 88） |
| 累计命中 | 138 条 | 267 |
| 策略级胜率 | 51.9% | 60.0% |
| 比赛级胜率 | 52.5% | 60.0% |
| paper_settled | 23 条（-$10.32） | 369 笔（+69.24 USD，executed_cost 2195.26；另排除 9 笔重复结算 -8.74；本 run 步骤 2 追加结算 1 笔 -5.9569） |

**live canonical 分联赛要点（performance-summary 2026-10-31 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：kor 4/3（小样本）；sea 85 样本 59 中（69.4%，无新 sea 结算，⚠️ 观察期 2 连错距熔断仅 1 场）
- 中游偏强：ucl 68 样本 47 中（69.1%，无新 ucl 结算）；lal 102 样本 69 中（67.6%，本批 -1 -0 自 68.3% 回落）
- 中游：uel 80 样本 53 中（66.3%，无新 uel 结算）；fl1 69 样本 42 中（60.9%，无新 fl1 结算）
- 中游偏弱：bun 64 样本 35 中（54.7%，无新 bun 结算）；epl 77 样本 39 中（50.6%，无新 epl 结算）
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-10-29：意甲批 3 unique 市场 1 中 2 错（33.3%）：Venezia-Inter ✅（away，+2.3128）、Milan-Bologna ❌（away 2-4 主场惨败）、Genoa-Juventus ❌（pick away 0.54，home 2-0 爆冷，-2.9538）——paper 本批 -0.6410；sea 观察期 2 连错；Hindsight specialist 2/2 超时 pending 2
- 2026-10-30：无新结算（周六空窗日）；Hindsight #436 批量迁移 8 场 pending→analyzed
- 2026-10-31：西甲单市场批 1 unique 0 中（0%）：Villarreal-Espanyol ❌（pick home 0.71，实际 away 0-1 高带爆冷，paper -5.9569）——paper_cash 75.20→69.24；Hindsight 5797216 K3 a1 spawn→staging→promote→消费全链完成（execution_of_known_risk：contrary_case 已列 Gueye 停赛+主场疲软+1-0 客胜路径，home 0.62/away 0.16 权重低估），pending 0
- 待 resolve：0 笔 paper 未结算

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.0%，差距 -10.0pp；**vs 市场热门基准 59.8%，超额 +0.2pp（连续第十四日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行
> 一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走
> 一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-10-28 反向注记：Sassuolo-Lazio pick away 0.47 ✅ 命中——目标带概率同样可以兑现（与 10/21 Bournemouth 0.43 ✅ 同类反例）
- 2026-10-29 证据：Genoa-Juventus pick away 0.54 ❌（2-0 home 爆冷）——0.54 属中带贴边非严格目标带，与 #2"中低带+组合条件"画像连续
- 2026-10-31：无新增（本批唯一 miss 为 0.71 高带，记 lessons #4 语境）

### #8 五五开比赛应跳过 — 每日证据
- 2026-10-29 证据：Genoa-Juventus 0.54 ❌（≥0.50 贴边，非严格 <0.50 目标带）
- 2026-10-31：无新增（本批无 <0.50 miss）

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-10-29 注记：意甲周中批 2 错均为方向爆冷，无 draw miss——周中批爆冷主导结构延续
- 2026-10-31 注记：周六单市场批 miss 为高带方向爆冷（Villarreal 0.71 ❌ 0-1），无 draw miss，#12 定性维持周末联赛批为主
