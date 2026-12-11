# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py` 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-12-11 21:xx 北京时间（21:00 run：当日窗口 39 行新 resolved（3 distinct miss 市场：7479299 Celje-Olympiakós draw、7487269 Levski-Lillestrøm draw、7487336 Bournemouth-Plzeň away；paper 10 笔结算 8 中 2 错 净 +5.0475）；canonical 570 市场/345 命中 60.5%，paper 446 笔 +55.65 USD；Hindsight K3 drain 3/3 全链成功（7424956 research_gap、7431438 research_gap、7431432 match_variance，missing-signals +2；pending 11→8）；T-2 容量 suggest_scale_up（slot peak 9>8 + drain 109.9min>90）；evolution paired eval evo-20261108-001 READY_FOR_HUMAN_REVIEW（90 对样本 delta 0.0）；超额 +0.2pp）
## 📈 胜率追踪（canonical projection）

| 指标 | 重置前快照（apol-data-bak 库） | live DB（canonical projection） |
|---|---|---|
| 累计策略结果 | 266 条 | 542 distinct markets（T2 454 / T24 88） |
| 累计命中 | 138 条 | 328 |
| 策略级胜率 | 51.9% | 60.5% |
| 比赛级胜率 | 52.5% | 60.5% |
| paper_settled | 23 条（-$10.32） | 424 笔（+68.38 USD，executed_cost 2460.93；另排除 9 笔重复结算 -8.74） |

**live canonical 分联赛要点（daily_review_pipeline 2026-12-06 canonical live 1.1.1 口径 T2+T24 合并）：**
- 强势：ucl 81 样本 58 中（71.6%，无新 ucl 结算）；sea 92 样本 63 中（68.5%，无新结算）
- 中游偏强：uel 93 样本 62 中（66.7%，熔断 11-13 到期已自然失效，恢复期观察）；fl1 73 样本 46 中（63.0%，无新结算）
- 中游：lal 107 样本 73 中（68.2%，无新结算）；bun 71 样本 41 中（57.7%，无新结算）
- 中游偏弱：epl 82 样本 41 中（50.0%）；⚠️ 2026-12-06 更新：canonical T2 epl 61 样本 30 中 49.2%，本批 +2 miss（Villa-Palace draw、Chelsea-Liverpool pick away ❌）后**首次跌破 50% 观察线**，连续错误未达熔断阈值，维持 0.45 观察期并标记下批复查
- 偏弱：mls 34 样本 16 中（47.1%）；mex 19 样本 9 中（47.4%）；bra 28 样本 10 中（35.7%）（均无新结算）

**近 3 日时间分布**（resolved_at，UTC）：
- 2026-12-06：18 行新 resolved（周六跨日批集中落地，paper 10 笔落账 6 中 4 错）
- 2026-12-05：10 行新 resolved
- 2026-12-04：2 行新 resolved
- 待 resolve：2 笔 paper 未结算（7417646、7421879）

**目标**: 三门科学目标（跑赢市场热门基准 / 费后期望为正 / 校准）+ 70% 参考线；live canonical 当前 60.9%，差距 -9.1pp；**vs 市场热门基准 60.7%，超额 +0.2pp（连续第二十三日正超额，幅度持平 0.2pp）**

## 🧾 钉住小节每日证据 feed（#2/#8/#12）

> 被 lineage 钉住的小节只保留已裁定、低频的经验结论；**每日新增的带日期证据行一律写在本节**（lessons-learned.md #2/#8/#12 不得再追加带日期行，除非走一次性 re-pin 流程：改 BACKFILLS + `--recompute`，见 5724ca4 / PR #424 先例）。

### #2 低概率区间风险 — 每日证据
- 2026-12-06 证据：Chelsea-Liverpool pick away 0.47 ❌（home 3-0，research_gap：利物浦赛前多人伤停危机未查）——严格 <0.50 目标带 miss，#2 画像连续；其余 miss（Villa 0.62 draw、Napoli 0.73/Lens 0.74 away 爆冷）均非目标带
- 2026-11-03 证据：Newcastle-Everton pick home 0.45 ❌（0-1 客胜）——严格 <0.50 目标带 miss，与 #2 画像连续（归因 pending，待 specialist 重派后复核是否含研究缺口）
- 2026-11-08 证据：Cagliari-Frosinone pick away 0.47 ❌（home 1-0 爆冷）——严格 <0.50 目标带 miss，与 #2 画像连续（归因 execution_of_known_risk：contrary 分支已注册，权重不足）
- 2026-11-13 注记：空窗日，无新证据
- 2026-11-14 注记：空窗日，无新证据
- 2026-11-15 注记：空窗日（连续第四日），无新证据
- 2026-12-05 证据：Bologna-Roma pick away 0.55 ❌（home 1-0，罗马 xG 2.88 完全符合决策画像，定位球+扑点+门将神扑方差）；Alavés-Espanyol pick home 0.50 ❌（draw 2-2，源污染夸大主场优势）——两 miss 均非 0.50 以下目标带典型形态，#2 不新增画像

### #8 五五开比赛应跳过 — 每日证据
- 2026-12-05 证据：Alavés-Espanyol 0.50 恰落五五开边界 ❌（draw 2-2，研究先验被污染源污染）；Bologna-Roma 0.55 ❌（罗马 0.49 forecast 属近五五开带 miss）——五五开附近 miss 复现，#8 画像连续
- 2026-11-08 证据：Cagliari-Frosinone 0.47 ❌（<0.50，#8 目标带 miss；与 #2 同源）
- 2026-11-13 注记：空窗日，无新证据
- 2026-11-14 注记：空窗日，无新证据
- 2026-11-15 注记：空窗日（连续第四日），无新证据

### #12 周末大批量结算的平局集中风险 — 每日证据
- 2026-12-06 证据：周日批 4 错中 1 个 draw miss（Villa-Palace 3-3，95+1' 超补时绝平，归 match_variance）；其余 3 miss 为方向性爆冷（客胜 2 + 主胜 1）——#12 定性维持周末联赛批为主
- 2026-11-03 注记：周二跨日批 2 错均为方向性爆冷（0-3 / 0-1 客胜），无 draw miss；#12 定性维持周末联赛批为主
- 2026-11-08 证据：**周六跨日批 5 错中 3 个 draw miss（Torino 1-1、Fulham、Osasuna）——#12 周末平局集中风险再现**；已归因 2 场均 execution_of_known_risk（draw 分支已预注册但权重不足），「低迷进攻方互撞 draw 权重系统性低估」模式与 10 月多场同构
- 2026-11-13 注记：空窗日，无新证据；周五晚批集中落地 11-14/11-15 窗口，届时重点复核 draw miss
- 2026-11-14 注记：连续第三日空窗，无新证据；周五晚批仍未落 resolved，与周六跨日批合并预计集中落地 11-15/11-16 窗口，届时重点复核 draw miss
- 2026-11-15 注记：连续第四日空窗，无新证据；周五晚批+周六跨日批仍未落 resolved，超出预估窗口——下次批结算落地时重点复核 draw miss，若 11-16 仍空窗建议人工核查结算管道是否有积压
- 2026-11-14 注记：连续第三日空窗，无新证据；周五晚批仍未落 resolved，与周六跨日批合并预计集中落地 11-15/11-16 窗口，届时重点复核 draw miss
- 2026-11-15 注记：连续第四日空窗，无新证据；周五晚批+周六跨日批仍未落 resolved，超出预估窗口——下次批结算落地时重点复核 draw miss，若 11-16 仍空窗建议人工核查结算管道是否有积压
- 2026-11-16 注记：连续第五日空窗，无新证据；paper_settle dry-run 确认无未结算纸盘订单——空窗非 resolver 积压所致；下次批结算落地时重点复核 draw miss，若 11-17 晚批仍空窗建议人工核查下单→结算全链路
- 2026-11-17 注记：连续第六日空窗，无新证据；paper_settle dry-run 连续第二日无未结算纸盘订单——空窗确认为「无新增下单+无在途」，11-16 建议升级：人工核查近一周 scan/下单侧是否停滞
- 2026-11-18 注记：连续第七日空窗，无新证据；paper_settle dry-run 连续第三日无未结算纸盘订单——维持「无新增下单+无在途」结论与人工核查 scan/下单侧建议
- 2026-11-21 注记：连续第八日空窗；T-2 任务调度恢复但 0 执行（详见当日复盘 T-2 小节），维持人工核查建议并升级为优先核查 dispatcher/worker 存活性
- 2026-11-22 注记：连续第九日空窗；T-2 scheduled 积压持续（19 条、0 执行），维持 dispatcher/worker 人工核查最高优先级建议
- 2026-11-23 注记：连续第十日空窗；T-2 当日窗口内调度显著缩量（3 条 scheduled、0 执行，昨窗口 19 条积压已移出本日窗口且未见 completed 证据），dispatcher/worker 执行停滞进入第三日，人工核查建议维持最高优先级
- 2026-11-24 注记：连续第十一日空窗；T-2 窗口 3 slot/5 条 scheduled、0 执行（11-23 两滞留 slot age ~19.3h + 11-24T15:45Z 新 slot 0 执行），dispatcher/worker 执行停滞进入第四日，人工核查建议维持最高优先级
- 2026-11-30 注记：结算流动恢复（11-28/11-29 各 2/4 条 resolved + 本次补结 3 笔纸盘），空窗结论解除；K3 hindsight 委派 3/3 在 180s 有界等待内未产出 staging（与 #545 无界膨胀教训同方向），3 场留 pending 待下次 run 续跑；T-2 容量判据 0/3 命中 lanes_sufficient，但 lane 3/4 last_run_status=error 值得人工留意
- 2026-12-03 注记：大批结算日（13 行 resolved、7/7 纸盘落账，5 中 2 错）；K3 drain 3/3 全链成功（6757504/7325479/7325485）；missing-signals +2；L007 candidate 注册
- 2026-12-04 注记：小批 1 市场（Tottenham-Fulham ❌ draw 1-1，execution_of_known_risk：contrary_case 已定价 draw 路径，Maddison 轮休致 xG 0.44 本季最低）；feature snapshot fixture_ambiguous 连续两日致研究退化纯定性——观察项；Hindsight pending 清零
- 2026-12-05 证据：周六批 2 错中 1 个 draw miss（Alavés-Espanyol 2-2，90+4 点球扳平 + VAR 取消 97' 绝杀）——#12 周末平局集中风险再现；另一 miss 为方向性爆冷（Bologna 1-0）

- 2026-12-07 证据：周日晚-周一跨日批 6 miss 中 3 draw（Everton-Fulham 2-2、Lazio-Atalanta、Athletic-Real Madrid、Tottenham-Arsenal——#12 周末平局集中风险再现（research 均列 draw 第二概率，属已知风险下注非研究缺口）；另 3 场方向爆冷（Newcastle-Sunderland away、Elversberg-Stuttgart home、Atlético-Betis away）；K3 drain 3/3 match_variance

| 2026-12-11 | 551→570 | 60.5% | -9.5pp | → | 周四欧战批（UEL/UCL）16 unique 市场 13 中 3 错（81.3%，2 draw miss + 1 爆冷方向 miss）；仓位维持 0.008；Hindsight K3 drain 3/3 全链成功（Elversberg-Stuttgart research_gap 伤停未查 + Villa-PSG research_gap 伤停未查 + Bayern-Slavia match_variance），missing-signals +2，pending 11→8；evolution：evo-20261108-001 paired eval READY_FOR_HUMAN_REVIEW（90 对，hit/return/drawdown 全 delta 0.0，同市场同方向），新 proposal evo-20261211-001 被 #39 拦（active shadow 已存在）；T-2 suggest_scale_up（slot 18:00Z peak 9 + drain 109.9min）；paper_cash +5.05 至约 77.74 |

- 2026-12-11 证据：周四欧战批 3 错中 2 个 draw miss（Celje-Olympiakós、Levski-Lillestrøm 均欧联杯客场斯堪的纳维亚/巴尔干中立场要素，非周末联赛批形态；#12 定性维持周末联赛批为主）
