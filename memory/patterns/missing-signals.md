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
| 2026-08-20 | 2026-08-20 | 1 | 2026-08-20 | UEL 首回合（次级联赛冠军 vs 罗马尼亚冠军级） | 研究高估主胜（Craiova 0.66）：Ararat-Armenia 客场韧性被低估，1-1 平局（Malis 先进球）；8/22 复盘曾判 research_gap 但报告未落盘（网络故障期），此为 2026-08-27 补录，待下次 3a 重跑确认缺口细节 | (待补验：首回合赛前预览) | (待验证) | (待验证) | TheStatsZone/SportsMole 首回合赛前预览 + resolution | 观察（补录，待重跑升级） |

## 使用规则

1. 复盘 3a 步（bounded batch ≤3 场/run，checkpoint 在 data/hindsight-gaps/state.json）每场错误比赛至少评估一次；无新缺口时在当日报告注明「无新增 missing signal」
2. 条目按场景去重：同场景重复出现时更新 last_seen_at 并递增 occurrence_count，不重复建行
3. `未查` 类条目在 T-24 扫描研究时必须注入对应检索，T-2 阶梯必须重新刷新（轮换/首发类信号临近开赛才公开）；未覆盖时不得给 high confidence
4. `源质量` 类条目应加入 source 排除意识（非权威域名的赛前面板类站点降权）
5. `观察` 类条目待补验 pre_match_source_url + published_at <= decision_cutoff_at 后才可升级为 `未查`（必查）；无法证明的永久停留观察级
6. occurrence_count ≥2 建议升级进 AUTO_TUNING_RULES 观察项（仍走 shadow/eval/人工审批，不直接进 live）
