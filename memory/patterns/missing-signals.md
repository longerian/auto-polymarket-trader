# Missing Signals Register（研究缺口登记表）

> 闭环契约：复盘 3a 步（daily-review.md）从赛后专业分析反向挖掘研究时漏掉的公开信号，写入本表；
> 扫描第 4 步（scan-6h.md）研究候选前读取本表，同联赛/同场景命中时作为必查项注入 source ladder。
> 权威副本：`~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md`（仓库副本由 backup_memory.sh 同步，绝不直接编辑）。
> 分类：`未查`（检索遗漏，下次必查）| `被淹没`（查了但支持性偏差盖过反面证据）| `源质量`（垃圾/伪装源污染）
> 创建：2026-08-20（源自 dual-judge 人工裁决 3 case 的 hindsight 分析）

## 登记表

| 日期 | 联赛/场景 | missing_signal | 赛后证据源 | 分类 |
|---|---|---|---|---|
| 2026-08-13 | UEL 次回合（首回合 6-1 大比分领先） | 强队次回合轮换/控场动机：Benfica 首回合 6-1 领先后教练明确轮换，1-1 平局；研究高置信排 away 第一未覆盖 | Polymarket resolution context + 赛后报告 | 未查 |
| 2026-08-12 | 研究 source ladder 通用 | 伪装源污染：mshale.com 伪装为 "Cloverdale Rodeo Preview" 的 SEO 垃圾站点进入 evidence，且证据陈旧（8/5 研究 8/13 比赛，evidence_freshness=false） | dual-judge 结构检查（case m011） | 源质量 |

## 使用规则

1. 复盘 3a 步每场错误比赛至少评估一次；无新缺口时在当日报告注明「无新增 missing signal」
2. 条目按场景去重：同场景重复出现时更新日期并计数（复发 ≥2 次建议升级进 AUTO_TUNING_RULES 观察项）
3. 「未查」类条目在扫描研究时必须注入对应检索；「源质量」类条目应加入 source 排除意识（非权威域名的赛前面板类站点降权）
