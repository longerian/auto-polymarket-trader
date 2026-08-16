
## 2026-08-13 08:00（📝纸盘模式）6小时扫描

### 执行结果
- **Run ID**: wf-20260813T000019Z-8adbfc757708 / 20260813T000056Z
- **扫描范围**: 48h
- **候选比赛**: 0 场
- **READY**: 0
- **NO_TRADE**: 0
- **研究**: 跳过（无可研究比赛）
- **Finalize**: 跳过（无 run 需 finalize）
- **T-2 Wake**: 跳过（无 READY 比赛）

### Sync/Settle/Reconcile
- sync: 成功 open_orders=0 trades=42 positions=1 cash=$756.54 equity=$766.89
- settle: checked=3 resolved=0
- reconcile: checked=0 matched=0

### 备注
- Polymarket API 第一次超时，重试后成功
- sync 第一次也超时，重试后成功
- 健康状态: degraded（4 个开放诊断 + 1 个失败 workflow）
- AUTO_TUNING_RULES.md 文件不存在
- 无熔断触发

## 2026-08-14 20:00（📝纸盘模式）6小时扫描

### 执行结果
- **Run ID**: wf-20260814T120042Z-aeb29017669f / 20260814T120042Z
- **扫描范围**: 48h
- **候选比赛**: 23 场
- **READY**: 6（m001 KÍ vs 莱赫波兹南、m006 亚特兰特 vs 托卢卡、m012 圣保罗 vs 科里蒂巴、m015 蒙特雷 vs 华雷斯、m016 科罗拉多 vs 堪萨斯城竞技、m018 洛杉矶FC vs 圣地亚哥FC）
- **NO_TRADE**: 17（含 K联赛 3 场熔断拦截 m021-023；其余因研究缺失）
- **研究**: 6 场（优先批 m016/m006/m015 + 补充 m001/m012/m018）
- **Finalize**: 成功 recommendations=6
- **T-2 Wake**: ⚠️ cron/sessions 工具在 isolated session 受限（restricted），无法直接唤醒主 session；T-2 调度请求已随报告发送 #polymarket，需主 session 或人工创建 6 个 T-2 任务（最早一场 8/15 00:00 北京触发！）

### Sync/Settle/Reconcile
- sync: 成功 open_orders=0 trades=42 positions=1 cash=$756.54 equity=$764.98
- settle: checked=7 resolved=0 strategy_results=0
- reconcile: checked=0 matched=0

### 熔断检查
- K联赛：熔断中（至 2026-08-20），m021-m023 全部 NO_TRADE ✅
- 其他联赛正常

### 健康状态
- degraded（4 个开放诊断为 8/11 陈旧 T-2 遗留，比赛已结束，建议清理）

### 备注
- 6 场 READY 全部 strong 市场强度（领先概率 0.57-0.66，差距 0.31-0.46）
- 全部 medium 置信度，无 high（伤停/数据缺口所致）
- m001 开赛时间存在来源分歧（8/13 vs 8/14），以市场 kickoff_utc 2026-08-14T18:00Z 为准

## 2026-08-15 20:31（📝纸盘模式）6小时扫描

### 执行结果
- **Run ID**: wf-20260815T123207Z-19ca313230c5 / 20260815T123207Z（新扫描：0 新候选，48h 窗口已全覆盖）
- **生效计划**: wf-20260815T120041Z-8780377dc3fd / runs/20260815T120805Z（16 场：11 READY / 5 NO_TRADE）
- **昨日计划**: wf-20260814T120042Z-aeb29017669f（23 场：6 READY / 17 NO_TRADE，其中 m001 KÍ vs 莱赫波兹南已过期错过）

### 🔧 重要修复：T-2 durable 行缺口
- 发现昨日 workflow wf-20260814T120042Z 卡在 awaiting_t24_research，22 场今晚-明晨比赛的 T-2 durable 行从未持久化（dispatcher 无法消费）
- 手动执行 `daily-run --workflow wf-20260814T120042Z`（只读）→ 状态推进至 awaiting_t2_window → **22 条 T-2 durable 行成功落盘**
- 修复后 T-2 durable 总计 38 条（22 旧 + 16 新），最早今晚 23:30 北京触发

### READY 汇总（16 场待 T-2 纸盘执行）
- **今晚-明晨（旧计划 5 场）**: 亚特兰特vs托卢卡、圣保罗vs科里蒂巴、蒙特雷vs华雷斯、科罗拉多vs堪萨斯城、洛杉矶FCvs圣地亚哥FC
- **明晚-周一（新计划 11 场）**: 沙佩科恩斯vs巴伊亚、桑坦德竞技vs比利亚雷亚尔、西班牙人vs莱万特、普马斯vs克雷塔罗、瓦斯科vs桑托斯、米拉索尔vs弗拉门戈、芝加哥vs波特兰、科林蒂安vs克鲁塞罗、美洲队vs圣路易斯、桑托斯拉古纳vs瓜达拉哈拉、西雅图vs温哥华

### Sync/Settle/Reconcile
- sync: 前 2 次超时失败，重试成功 open_orders=0 trades=42 positions=1 cash=$756.54 equity=$763.12
- settle: checked=24 resolved=0
- reconcile: checked=0 全清

### 其他
- 熔断：K联赛至 8/20（明晚 3 场 K联赛会被自动 veto）
- 健康状态 degraded：3 个 open blocker 为 8/11 旧 workflow 遗留（比赛已结束，陈旧）
- 今日 API 网络不稳（SSL/超时 ×3 次），均重试成功

## 2026-08-17 00:00 槽位扫描（无新决策）
- manifest 20260816T164253Z：0 新候选（48h 窗口无新增；8/17-8/18 4 场已由 10:20Z run 覆盖并排程 T-2）
- 结算复盘（8/16 UTC 起 13 场去重 5✅8❌）：
  - ✅ 主胜 ×5：Monterrey、Charlotte、Nashville、Houston、Colorado（MLS 主队强势日）
  - ❌ 平局 ×6：Toluca、Incheon、Orlando、RSL、Paranaense、São Paulo；❌ 客胜 ×2：San Jose、LAFC
  - K联赛 3295080 再错（熔断至 8/20 维持）
- 观察：中游 MLS 对阵平局频率高，"平局率>30% 提高门槛"假设继续累积证据
- 存量问题不变：15 blocker（unknown_remote×9 + t2_recheck_missing×6）
