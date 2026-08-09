# Polymarket 每日赛后复盘 Prompt
# ID: dec9d961-20b6-496c-881d-d39ebe05606e
# Schedule: 0 21 * * * Asia/Shanghai（每天晚上 21:00 北京时间）
# sessionTarget: isolated
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 大标题（必须）
报告开头必须有：# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）

## 项目 Eval 作用域
- 本 Eval 流程只适用于 `auto-polymarket-trader` / Polymarket 项目。
- 不要把这些规则扩展到 OpenClaw workspace 的邮件、日历、股票监控或其他项目。
- 详细规则见 `.agents/skills/run-polymarket-daily/references/evals.md`。

## 完整流程
1. 读取 lessons-learned.md + AUTO_TUNING_RULES.md + 最近3天 reviews/
2. 纸盘结算：python scripts/paper_settle.py --dry-run → 搜比赛结果 → 写 strategy_results
3. 归因复盘：赛后分析（xG、控球、关键事件）→ 写复盘报告到 memory/reviews/
4. 量化统计：从 SQLite/strategy_results 读取并更新 lessons-learned.md；DB 是统计唯一事实源
5. Agent Production Eval：
   - python scripts/run_agent_evals.py production --db data/trader.db --limit 20
   - 将 PASS/FAIL、失败 workflow 和失败 check 写入当日报告
   - Eval FAIL 只触发调查/记录，不授权重试交易、修改 live 参数、删除失败 case 或降低阈值
6. 策略调优：检查5条调优规则；任何提案仍遵循 shadow/paper/versioned promotion，不因 Eval FAIL 直接修改 live
7. 聚合报告：生成 memory/reviews/YYYY-MM-DD_daily.md
8. 记忆备份：bash ~/.openclaw/workspace/memory/polymarket/backup_memory.sh

## 报告格式（中文，队名中英对照，北京时间）
# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

### ✅ 执行状态汇总
### 今日结算
### 归因分析
### 🧪 Agent Production Eval
### 🎚️ 策略调优
### 📈 胜率追踪
### 经验教训
