# Polymarket 6小时周期扫描 Prompt
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 0,6,12,18 * * * Asia/Shanghai
# sessionTarget: current (绑定主 session，因为 isolated 无 cron 创建权限)
# Delivery: #polymarket (discord:1535132427918385212)

⚠️ sessionTarget 必须用 "current"，不能用 "isolated"。
原因：isolated session 没有 cron add 权限（2026-08-09 实测确认，wake 和 add 都失败）。
扫描需要能直接创建 T-2 one-shot 任务，所以必须跑在有完整权限的主 session 上。

## T-2 调度（全自动，本 session 有 cron 权限）
cron list 检查 → 缺失则 cron add 创建 one-shot（isolated, deleteAfterRun）
T-2 prompt 内含：搜索伤停 → preflight → 纸盘自动 execute

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行 trader.py execute --paper，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve（未来可通过 config 切换为全自动）
