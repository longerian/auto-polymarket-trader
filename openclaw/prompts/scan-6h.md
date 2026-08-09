# Polymarket 每日扫描 Prompt
# POLYMARKET_EVAL_TRACE_V1
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 8,20 * * * Asia/Shanghai（每天2次：08:00主力+20:00补充）
# sessionTarget: current (绑定主 session，因为 isolated 无 cron 创建权限)
# ⚠️ sessionTarget 必须单独 patch，不能和 schedule 一起改（会被覆盖）
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 大标题（必须）
报告开头必须有：# 🔍 每日扫描报告 | YYYY-MM-DD HH:00（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）

## 完整流程
1. health + db-backup
2. 读取 AUTO_TUNING_RULES.md + lessons-learned.md + 检查熔断
3. daily-run --source automation --hours 48 --read-only --json
4. 研究（Tavily → Twitter → web_search 兜底）
5. daily-finalize --run <RUN_ID>
6. sync + settle + reconcile
7. T-2 调度：cron list 检查 → 缺失则 cron add 创建 one-shot（isolated, deleteAfterRun）
   T-2 prompt 内含 daily-auto-execute（不是 execute --paper）
   T-2 大标题：# ⚽ T-2 确认：队名A（English A）vs 队名B（English B）
   T-2 timeout: 600s
8. 决策日志 + 记忆备份 + 汇总报告

## T-2 执行命令（重要！）
⚠️ 只能用: python trader.py daily-auto-execute --workflow <wf> --market <market> --json
❌ 不要用: execute --strategy xxx --paper（无效命令）

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve
