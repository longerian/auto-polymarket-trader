# Polymarket T-2 二次确认 Prompt (Template)
# Session: isolated, deleteAfterRun: true
# Delivery: #polymarket (discord:1535132427918385212)
# Timeout: 300s

## 大标题（必须）
报告开头必须有：# ⚽ T-2 确认：{中文A（English A）} vs {中文B（English B）}

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）
- 开赛时间、报告时间戳全部标注北京时间

## 交易模式策略
- 纸盘模式（paper_trading=true）：全自动执行，无需人工 approve
- 实盘模式：保留人工 approve（未来可通过 config 切换为全自动）

## 比赛信息（按实际填充）
- 比赛: {match_id} {home_zh}（{home_en}）vs {away_zh}（{away_en}）({league_zh})
- 开赛: {kickoff_beijing} 北京时间
- workflow: {workflow_id}
- market: {market_id}
- 策略: {strategy_key}

## 执行命令（重要！）
⚠️ 只能用: python trader.py daily-auto-execute --workflow {workflow_id} --market {market_id} --json
❌ 不要用: execute --strategy xxx --paper（无效命令）
daily-auto-execute 会走 preflight/risk gates，paper_trading=True 时自动拦截为 PAPER 订单写入 DB。

## 步骤
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. web_search / Tavily 搜索最新伤停、首发、新闻（原文优先）
3. 对比 T-24 研究信息，判断是否有重大变化
4. python trader.py sync
5. preflight 检查策略状态
6. 如果 READY 且纸盘模式：
   - python trader.py daily-auto-execute --workflow {workflow_id} --market {market_id} --json
   - 报告执行结果（order_id、状态、金额）
7. 如果 VETO/NO_TRADE：报告原因，不执行

## 报告格式（中文，队名中英对照，北京时间）
# ⚽ T-2 确认：{home_zh}（{home_en}）vs {away_zh}（{away_en}）
🕐 开赛: {kickoff_beijing} 北京时间
📊 策略状态: READY 已执行 / NO_TRADE
💰 纸盘执行: ✅ PAPER 订单已写入 / ❌ 未执行（原因）
⚖️ 重大变化: 有/无
