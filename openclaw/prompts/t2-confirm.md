# Polymarket T-2 二次确认 Prompt (Template)
# Session: isolated, deleteAfterRun: true
# Delivery: #polymarket (discord:1535132427918385212)
# Timeout: 300s

## 交易模式策略
- 纸盘模式（paper_trading=true）：全自动执行，无需人工 approve
- 实盘模式：保留人工 approve（未来可通过 config 切换为全自动）

## 比赛信息（按实际填充）
- 比赛: {match_id} {home_zh}（{home_en}）vs {away_zh}（{away_en}）({league_zh})
- 开赛: {kickoff_beijing} 北京时间
- 策略: {strategy_key}

## 步骤
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. web_search / Tavily 搜索最新伤停、首发、新闻（原文优先）
3. 对比 T-24 研究信息，判断是否有重大变化
4. python trader.py sync
5. preflight 检查策略状态
6. 如果 READY 且纸盘模式：
   - python trader.py execute --strategy {strategy_key} --paper
   - 报告执行结果：下单股数、价格、金额
7. 如果 VETO/NO_TRADE：报告原因，不执行

## 报告格式（中文，队名中英对照）
⚽ T-2 确认：{home_zh}（{home_en}）vs {away_zh}（{away_en}）
🕐 开赛: {kickoff_beijing} 北京时间
📊 策略状态: READY 已执行 / NO_TRADE
💰 纸盘执行: ✅ 下单 X股 @ $X.XX / ❌ 未执行（原因）
⚖️ 重大变化: 有/无
