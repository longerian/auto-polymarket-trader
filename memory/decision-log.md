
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
