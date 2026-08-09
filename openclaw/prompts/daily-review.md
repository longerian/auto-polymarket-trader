# Polymarket 每日赛后复盘 Prompt
# ID: dec9d961-20b6-496c-881d-d39ebe05606e
# Schedule: 0 17 * * * Asia/Shanghai
# Delivery: #polymarket (discord:1535132427918385212)

执行 Polymarket 每日赛后复盘。用中文。北京时间。

## 流程
1. 读取 lessons-learned.md + AUTO_TUNING_RULES.md + 最近3天 reviews/
2. 纸盘结算：查找未结算纸盘订单 → 搜索比赛结果 → 计算输赢 → 写 strategy_results
3. 归因复盘：赛后分析（xG、控球、关键事件）→ 归因（技能 vs 运气）→ 写复盘报告
4. 量化统计更新：更新 lessons-learned.md
5. 策略自动调优：执行5条调优规则，每次调优更新 AUTO_TUNING_RULES.md
6. 生成 memory/reviews/YYYY-MM-DD_daily.md
7. 记忆备份

## 报告格式
📊 每日复盘 YYYY-MM-DD（📝纸盘模式）
### ✅ 执行状态汇总
### 今日结算（队名中英对照）
### 归因分析
### 🎚️ 策略调优
### 📈 胜率追踪
### 经验教训