# T-24 研究报告 | 2026-08-10

## 候选比赛：10场（全部为欧冠/欧联资格赛第二轮）

### 概率筛选结果

| 比赛 | 联赛 | top_prob | gap | 筛选 | 研究判定 |
|---|---|---|---|---|---|
| m001 Qairat vs Levski Sofia | UCL | 0.38 | - | ❌ 概率不足 | NO_TRADE |
| m002 Bodø/Glimt vs USG | UCL | 0.60 (主) | 0.39 | ✅ | **READY** |
| m003 Sabah vs Aarhus | UCL | 0.49 (主) | 0.22 | ✅ | NO_TRADE（首回合1-2落后，淘汰赛动态） |
| m004 Iberia 1999 vs Larne | UEL | 0.59 (主) | 0.34 | ✅ | **READY** |
| m005 Kauno vs Dinamo Zagreb | UCL | 0.69 (客) | 0.50 | ✅ | NO_TRADE（首回合0-5，萨格勒布无动力） |
| m006 NEC vs Olympiakós | UCL | 0.38 | - | ❌ 概率不足 | NO_TRADE |
| m007 Crvena zvezda vs Hapoel BS | UCL | 0.76 (主) | 0.60 | ✅ | **READY** (strong) |
| m008 Slovan vs Mjällby | UCL | 0.54 (主) | 0.28 | ✅ | NO_TRADE（首回合0-1落后） |
| m009 Sturm Graz vs Fenerbahçe | UCL | 0.53 (客) | 0.29 | ✅ | NO_TRADE（费内2-0领先，无需赢球） |
| m010 Lyon vs Sparta Praha | UCL | 0.66 (主) | 0.45 | ✅ | **READY** |

---

## 详细研究

### m002: Bodø/Glimt（博德闪耀）vs Union Saint-Gilloise（圣吉罗斯联合）
- **联赛**: 欧冠资格赛第3轮（次回合）
- **首回合**: 3-3（客场）
- **市场**: 主胜 0.60 | 平 0.20 | 客胜 0.21
- **关键发现**:
  - 博德闪耀主场 Aspmyra 战绩出色，11场不败，联赛榜首
  - 多个信息源支持主胜（Yahoo、GoalIQAI、SportsMole）
  - GoalIQAI 模型给出 64% 主胜概率（高于市场 59%）
  - 次回合主场优势明显
- **判定**: **READY** — 高置信度，主场强劲，市场定价合理
- **方向**: 主胜（home）
- **置信度**: high

### m004: SK Iberia 1999（伊比利亚1999）vs Larne FC（拉恩）
- **联赛**: 欧联资格赛第3轮（次回合）
- **首回合**: 0-0（客场）
- **市场**: 主胜 0.59 | 平 0.25 | 客胜 0.18
- **关键发现**:
  - 首回合0-0平，伊比利亚回到第比利斯主场
  - 格鲁吉亚球队 vs 北爱尔兰球队，整体实力有差距
  - 伊比利亚只需一球即可晋级
  - 欧联比赛，数据较少，但主场优势明显
- **判定**: **READY** — 中等置信度
- **方向**: 主胜（home）
- **置信度**: medium

### m007: Crvena zvezda（红星贝尔格莱德）vs Hapoel Be'er Sheva（贝尔谢巴夏普尔）
- **联赛**: 欧冠资格赛第3轮（次回合）
- **首回合**: 0-1（客场负）
- **市场**: 主胜 0.76 | 平 0.16 | 客胜 0.10
- **关键发现**:
  - 红星主场 Stadion Rajko Mitić 传统魔鬼主场
  - 首回合0-1落后，必须进攻
  - Paddy Power 推荐 红星(-1)
  - 市场极度看好主胜（0.76）
  - 红星实力明显高于对手
- **判定**: **READY** (strong) — 高置信度
- **方向**: 主胜（home）
- **置信度**: high

### m010: Olympique Lyonnais（里昂）vs AC Sparta Praha（布拉格斯巴达）
- **联赛**: 欧冠资格赛第3轮（次回合）
- **首回合**: 1-2（客场负）
- **市场**: 主胜 0.66 | 平 0.21 | 客胜 0.16
- **关键发现**:
  - 里昂首回合1-2落后，回到主场
  - ⚠️ 里昂历史上6次从未在欧战翻盘
  - 但市场仍给出0.66主胜概率（90分钟内）
  - 里昂主场 Groupama Stadium 实力保证
  - 布拉格斯巴达客场可打反击
- **判定**: **READY** — 里昂90分钟内赢球概率较高，但历史翻盘记录差
- **方向**: 主胜（home）
- **置信度**: medium

---

## NO_TRADE 原因汇总

| 比赛 | 原因 |
|---|---|
| m001 Qairat vs Levski | top_prob 0.38 < 0.42 |
| m003 Sabah vs Aarhus | 首回合1-2落后，淘汰赛动态不确定 |
| m005 Kauno vs Zagreb | 首回合0-5惨败，萨格勒布已晋级在望，可能轮换 |
| m006 NEC vs Olympiakós | top_prob 0.38 < 0.42 |
| m008 Slovan vs Mjällby | 首回合0-1落后，翻盘不确定性高 |
| m009 Sturm Graz vs Fenerbahçe | 费内巴切2-0领先，无需赢球，可能保守 |
