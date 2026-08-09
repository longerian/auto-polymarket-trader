# Polymarket 6小时周期扫描 Prompt
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 0,6,12,18 * * * Asia/Shanghai
# Delivery: #polymarket (discord:1535132427918385212)

执行 Polymarket 每日交易周期（每6小时）。所有内容必须用中文。所有时间使用北京时间（Asia/Shanghai）显示和调度。

⚠️ 当前为纸盘模式（paper_trading=true）：运行完整流程，自动执行纸盘交易，无需人工 approve。

## 语言要求（重要！）
- 所有输出必须用中文
- 比赛队伍必须中英文对照，例如：科里蒂巴（Coritiba）vs 沙佩科恩斯（Chapecoense）
- 联赛名称用中文：巴甲、英超、西甲等
- 策略术语可保留英文但附中文说明

## 闭环报告要求（重要！）
每个步骤完成后必须报告完成状态：
- ✅ 步骤X完成：[具体结果摘要]
- ❌ 步骤X失败：[失败原因]
不能只列计划不汇报结果。

## 步骤
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. python trader.py health
3. python trader.py db-backup --dir backups --keep 14
4. 读取 AUTO_TUNING_RULES.md + lessons-learned.md
5. 检查熔断状态
6. python trader.py daily-run --source automation --hours 48 --read-only --json
7. 对 awaiting_research 比赛执行多层研究（Tavily → Twitter → web_search）
8. python trader.py daily-finalize --run <RUN_ID>
9. python trader.py sync && python trader.py settle && python trader.py reconcile
10. T-2 调度（全自动）：cron list 检查 → 缺失则 cron add 创建 one-shot（含纸盘自动 execute）
11. 决策日志写入
12. 记忆备份
13. 汇总报告发送 #polymarket

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行 trader.py execute --paper，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve（未来可通过 config 切换为全自动）
