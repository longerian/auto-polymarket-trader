# Polymarket 6小时周期扫描 Prompt
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 0,6,12,18 * * * Asia/Shanghai
# Delivery: #polymarket (discord:1535132427918385212)

执行 Polymarket 每日交易周期（每6小时）。所有内容必须用中文。所有时间使用北京时间。

⚠️ 当前为纸盘模式（paper_trading=true）：运行完整流程，自动执行纸盘交易，无需人工 approve。

## T-2 调度机制（重要）
isolated session 没有 cron 创建权限。发现需要新建 T-2 时：
1. cron list 检查是否已有
2. 缺少 → cron wake 通知主 session 创建（含比赛信息、开赛时间、策略ID、建议触发时间）
3. 主 session 收到 wake 后用 cron add 创建 one-shot T-2 任务

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行 trader.py execute --paper，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve

## 核心步骤
1. health + db-backup
2. 读取 AUTO_TUNING_RULES.md + lessons-learned.md + 检查熔断
3. daily-run --read-only → 研究 → daily-finalize
4. sync + settle + reconcile
5. T-2 调度（wake 主 session）
6. 决策日志 + 记忆备份 + 汇总报告
