# Polymarket 6小时周期扫描 Prompt
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 0,6,12,18 * * * Asia/Shanghai
# sessionTarget: current (绑定主 session，因为 isolated 无 cron 创建权限)
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

⚠️ sessionTarget 必须用 "current"，不能用 "isolated"。
原因：isolated session 没有 cron add 权限（2026-08-09 实测确认，wake 和 add 都失败）。
扫描需要能直接创建 T-2 one-shot 任务，所以必须跑在有完整权限的主 session 上。

## 大标题（必须）
报告开头必须有：# 🔍 每日扫描报告 | YYYY-MM-DD HH:00（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）
- 比赛开赛时间、T-2 触发时间、报告时间戳全部标注北京时间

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
8. 决策日志 + 记忆备份 + 汇总报告

## T-2 执行命令（重要！）
⚠️ 只能用: python trader.py daily-auto-execute --workflow <wf> --market <market> --json
❌ 不要用: execute --strategy xxx --paper（无效命令）

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve
