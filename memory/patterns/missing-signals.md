# Missing Signals Register（研究缺口登记表）

> 闭环契约：复盘 3a 步（daily-review.md）从赛后专业分析反向挖掘研究时漏掉的公开信号，写入本表；
> 扫描第 4 步（scan-6h.md）+ T-2 dispatcher（t2-dispatch.md）研究前读取本表，同联赛/同场景命中时作为必查项注入/刷新 source ladder。
> 权威副本：`~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md`（仓库副本由 backup_memory.sh 同步，绝不直接编辑）。
> 分类：`未查`（检索遗漏，下次必查）| `被淹没`（查了但支持性偏差盖过反面证据）| `源质量`（垃圾/伪装源污染）| `观察`（公开时间不可证明，仅记录，不进必查）
> 防泄漏（fail closed）：`未查` 类条目必须有 pre_match_source_url 且 published_at <= decision_cutoff_at（决策所采用 research artifact 的生成/冻结时间，T-2 覆盖 T-24 时取 T-2 artifact 时间；不是 kickoff——决策后开赛前才公开的消息只能记观察）；decision_cutoff_at 缺失时整条 fail closed 记为观察。列结构契约：repo 内 docs/missing-signals-schema.md（schema v2）。
> 创建：2026-08-20（源自 dual-judge 人工裁决 3 case 的 hindsight 分析）；列结构升级：PR #74 review。

## 登记表

| first_seen_at | last_seen_at | occurrence_count | 日期 | 联赛/场景 | missing_signal | pre_match_source_url | published_at | decision_cutoff_at | 赛后证据源 | 分类 |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-08-13 | 2026-08-13 | 1 | 2026-08-13 | UEL 次回合（首回合大比分领先） | 强队次回合轮换/控场动机：Benfica 首回合 6-1 领先后轮换（Pavlidis 轮休、Duran 首发），1-1 平局；研究高置信排 away 第一未覆盖 | https://www.sportsmole.co.uk/football/hearts/europa-league/preview/hearts-vs-benfica-prediction-team-news-lineups_602801.html （另有 https://www.mightytips.com/football-predictions/hearts-vs-benfica-prediction-13-08-2026 ） | 2026-08-12（赛前 preview，页面未显精确时间戳，早于开球 8/13） | 2026-08-12/13（T-2 artifact 冻结时刻） | Sports Mole 赛后复盘 + Polymarket resolution | 未查 |
| 2026-08-12 | 2026-08-12 | 1 | 2026-08-12 | 研究 source ladder 通用 | 伪装源污染：mshale.com 伪装为 "Cloverdale Rodeo Preview" 的 SEO 垃圾站点进入 evidence，且证据陈旧（8/5 研究 8/13 比赛，evidence_freshness=false） | n/a（源质量类，非比赛信号） | n/a | n/a | dual-judge 结构检查（case m011） | 源质量 |
| 2026-08-20 | 2026-08-27 | 1 | 2026-08-20 | UEL 首回合（欧战夹击下的国内联赛状态） | 国内联赛降温信号被欧洲战线叙事淹没：决策前两轮联赛 0-1 负 FC Argeș(8/9)、1-1 平 Oțelul(8/16) 均未进 evidence[]；研究仅引欧战战绩（Vitebsk 5-1/KuPS 3-2）判 "competitive form"，叠加 66% 模型+聚合预览给 home 中置信，1-1 平局。主力中卫 Adrian Rus ACL 受伤发生于 8/23 Voluntari 一役（decision cutoff 8/18 之后）→ post_decision，仅观察 | https://www.transfermarkt.ro/universitatea-craiova/spielplan/verein/40812 | 2026-08-16（第5轮 Oțelul 1-1 赛果公开） | 2026-08-18T22:30Z（T-24 artifact researched_at） | Mediafax 首回合直播战报 + Sports Mole 次回合预览(Rus ACL) + LPF/Transfermarkt 赛程 | 未查（2026-08-27 补跑验证升级） |
| 2026-09-15 | 2026-09-15 | 1 | 2026-09-15 | EPL：低迷主队近况信号被淹没（Aston Villa 0-2 Forest 案例） | 维拉联赛 4 轮不胜（0胜1平3负、1分、净胜球-6、xG 联赛第19、联赛 0 进球）在预览近况表中公开存在，但排序仍把 home 排第一，支持性偏差盖过反面证据 | https://www.cbssports.com/soccer/news/villa-seek-first-premier-league-（预览，近况公开） | 2026-09-11T23:59:00Z | 2026-09-12T12:24:00Z（T-2 artifact researched_at） | k3 specialist 归因 data/hindsight-gaps/attributions/3989310.json（官方+专业媒体交叉） | 被淹没 |
| 2026-09-15 | 2026-09-15 | 1 | 2026-09-15 | EPL/欧战夹击：周中欧冠客战体能负荷未进排序折扣（同教训#7 场景） | 维拉 9/8 欧冠客场 3-2 Club Brugge 体能负荷大，末段伤减员被 88' 绝杀；预览通常提及但未作为体能/轮换折扣进入 ranking | https://www.espn.com/soccer/story/_/id/49872374/unai-emery-hails-big-（9/8 赛后） | 2026-09-08T23:59:00Z | 2026-09-12T12:24:00Z | 同上 attribution artifact | 被淹没 |
| 2026-09-15 | 2026-09-15 | 1 | 2026-09-15 | EPL：教练 H2H 未查 | Forest 主帅 Glasner 执教 Palace 期间对 Emery 球队 P5 W3 D2 不败，决策 evidence[] 完全未覆盖该交锋信号 | https://www.cbssports.com/soccer/news/villa-seek-first-premier-league- | 2026-09-11T23:59:00Z | 2026-09-12T12:24:00Z | 同上 attribution artifact | 未查 |
| 2026-10-02 | 2026-10-02 | 1 | 2026-09-20 | Ligue 1：换帅后首胜动机/赛前发布会信号未查（Nice 案例） | 深陷降级区换帅队（Nice，Pantaloni 上任）赛前发布会公开表态强度/侵略性回勇动机（「le comportement, l'intensité d'engagement, l'agressivité」），research evidence[] 未覆盖该反弹信号；结果 Nice 2-1 Lille（赛季首胜） | https://lepetitlillois.com/2026/09/19/pantaloni-ogcnice-losc-equipe-dangereuse-verticalite/ | 2026-09-19T10:00:00Z | 2026-09-20T12:14:44Z（T-24 artifact researched_at） | k3 specialist 归因 data/hindsight-gaps/attributions/4319487.json（OGC Nice 官方发布会 + Get French Football News 交叉） | 未查 |
| 2026-10-06 | 2026-10-06 | 1 | 2026-09-20 | La Liga：赛前球队病毒/ illness 阵容风险未查（Deportivo 案例） | Depor 主帅 Antonio Hidalgo 9/19 赛前发布会公开披露队内病毒传播（Aubameyang 赛前已受影响、Amatucci 落选名单），西语媒体（Eldesmarque 9/19、Marca 9/20 早间赛前预览）均报道且早于 cutoff；research evidence[7] 仍引用 Aubameyang 5 场 5 球状态作为主队攻击力支撑，未捕捉 illness/轮换风险 | https://www.eldesmarque.com/futbol/liga-1a-division/20260919/antonio-hidalgo-desvela-virus-deportivo-betis-explica-yeremay-david-mella-adama-traore_18_020214652.html （另有 https://www.marca.com/futbol/primera-division/2026/09/20/deportivo-betis-verdiblancos-virus-inquietan-riazor-previa-analisis-pronostico-prediccion.html ） | 2026-09-19T18:00:00Z | 2026-09-20T12:13:54Z（T-24 artifact researched_at） | k3 specialist 归因 data/hindsight-gaps/attributions/4323357.json（Marca 战报 + Sofascore 数据 + EFE 交叉；⚠️ 候选方向逻辑存疑待人工复核：Aubameyang 缺阵削弱的是主队攻击力，与 draw 被低估的因果方向需人工确认） | 未查 |
| 2026-10-07 | 2026-10-07 | 1 | 2026-09-20 | La Liga 德比：关键防守者纪律模式+针对性打击信号未连接（Atlético-Real 案例） | Real 中卫 Huijsen 52 场 3 次直红（全为 last-man 犯规，含 2025-09 vs Real Sociedad 同款）+ 2025-09 同场地德比 Atlético 5-2 已针对性打击 Huijsen + Mourinho 赛前自认防守控制担忧（Al Jazeera 9/19 预览）；research evidence 引用 5-2 比分与预测首发（含 Huijsen）但未连接成风险信号。结果 2-1 主胜（52' 红牌→点球） | https://www.aljazeera.com/sports/2026/9/19/atletico-madrid-vs-real-madrid-la-liga-preview-team-news （另有 https://www.nytimes.com/athletic/6644377/2025/09/20/real-madrid-dean-huijsen-red-card-explained/ 、https://www.espn.com/soccer/report/_/gameId/748210 ） | 2026-09-19T00:00:00Z | 2026-09-20T12:03:58Z（T-24 artifact researched_at） | k3 specialist 归因 data/hindsight-gaps/attributions/4323343.json（ESPN 官方赛报 + The Athletic + Goal.com 战术分析；⚠️ 红牌事件高固有方差，「可预知纪律模式 vs 不可预知时点」边界建议人工复核） | 未查/被淹没 |

## 使用规则

1. 复盘 3a 步（bounded batch ≤3 场/run，checkpoint 在 data/hindsight-gaps/state.json）每场错误比赛至少评估一次；无新缺口时在当日报告注明「无新增 missing signal」
2. 条目按场景去重：同场景重复出现时更新 last_seen_at 并递增 occurrence_count，不重复建行
3. `未查` 类条目在 T-24 扫描研究时必须注入对应检索，T-2 阶梯必须重新刷新（轮换/首发类信号临近开赛才公开）；未覆盖时不得给 high confidence
4. `源质量` 类条目应加入 source 排除意识（非权威域名的赛前面板类站点降权）
5. `观察` 类条目待补验 pre_match_source_url + published_at <= decision_cutoff_at 后才可升级为 `未查`（必查）；无法证明的永久停留观察级
6. occurrence_count ≥2 建议升级进 AUTO_TUNING_RULES 观察项（仍走 shadow/eval/人工审批，不直接进 live）
