# Polymarket T-2 二次确认 Prompt (Template)
# Session: isolated, deleteAfterRun: true
# Delivery: #polymarket (discord:1535132427918385212)
# Timeout: 300s

## 比赛信息（按实际填充）
- 比赛: {match_id} {home_zh}（{home_en}）vs {away_zh}（{away_en}）({league_zh})
- 开赛: {kickoff_beijing} 北京时间
- 策略: {strategy_key}
- 预测: {prediction} @ {probability}

## 步骤
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. web_search / Tavily 搜索最新伤停、首发、新闻（原文优先）
3. 对比 T-24 研究信息，判断是否有重大变化
4. python trader.py sync
5. preflight 检查策略状态
6. READY → 报告等待人工 approve / VETO → 标记 NO_TRADE

## 报告格式（中文，队名中英对照）
⚽ T-2 确认：{home_zh}（{home_en}）vs {away_zh}（{away_en}）
🕐 开赛: {kickoff_beijing} 北京时间
📊 策略状态: READY / NO_TRADE
⚖️ 重大变化: 有/无
💡 建议: 等待 approve / 放弃