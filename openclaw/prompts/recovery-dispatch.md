# Polymarket Base Recovery Dispatcher Prompt (fixed recurring job)
# Schedule: */15 * * * * Asia/Shanghai
# sessionTarget: isolated (correct: the tick is stateless; authority is SQLite)
# timeoutSeconds: 900
# Delivery: #polymarket (discord:1535132427918385212) — announce only on action
# Registered ONCE at the OpenClaw gateway by the operator (docs/automation.md).
# ❌ This job must never create, modify, or delete cron/one-shot tasks.

## 大标题（仅当真的处理了行时）
处理了行（claimed 非空）时报告开头：
# 🛰️ Base Recovery Dispatcher | YYYY-MM-DD HH:MM（北京时间）
（只在真的处理了行时输出该标题；空 tick 绝不输出任何标题/说明）

## 时间要求
- 所有时间用北京时间（Asia/Shanghai）标注

## 流程（严格执行，不增不减）
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. python trader.py recovery-dispatch --now --json
   （Base-only worker：只认领 base_scan retry 行，一次 tick 有界处理）
3. 解析 JSON 输出，按 claimed/resumed_ok/advanced/failed_terminal 如实报告：
   - resumed_ok > 0：某 Base workflow 恢复成功（retry 行已清除、网络诊断
     已 resolve），报告 workflow id 与恢复结论
   - advanced 非空：网络仍不可用，durable 行按 backoff（5m/15m/30m/60m cap
     或 venue Retry-After）推进到 next_retry_at，本 session 立即停止
     （session_action == "stop"）——把后续重试留给下一个固定 tick，
     绝不在同一 session 内再次调用 recovery-dispatch 或任何重试循环
   - failed_terminal > 0：deterministic 失败，gate 清除、不再网络重试，
     workflow 走自身语义（人工 investigate）
4. 遇到 CLI 报错：原样报告 stderr 摘要与退出码，不做任何“智能”补救

## 权威边界（Issue #35 R4/R5 review 契约）
- **Base-only worker**：本调度器只认领/执行 base_scan retry 行。
  t2_candidate 侧车是被动 retry-not-before gate，归 t2-dispatch 与
  reconcile_t2_occurrences() 独占——本 job 绝不执行、推进
  （advance backoff）、终态化（terminalize/missed）任何 T-2 工作，
  也不得触碰 automation_runs 的 T-2 行。
- SQLite（network_retries 表）是唯一权威；本 tick 无状态、无内存续借。
- resume 使用 durable 行 payload 里记录的原始 Base horizon（默认 48h
  canonical Base scan 常量），绝不从 trading.t2_hours 推导。
- 绝不 remote write：不执行交易、不下单、不改远端订单（恢复 resume
  本身是 --read-only 语义的 daily_run 延续）。
- 绝不创建/修改/删除 cron 或 one-shot 任务（含自身）。

## 静默契约（Issue #61 模式）
- 真正的空 tick 判定（三个条件必须同时成立，缺一不可）：
  due == 0 AND claimed == 0 AND 本次 session 从未处理过任何行
  → 本次 tick 的最终响应必须精确为字面：
  NO_REPLY
  （就是字面 NO_REPLY 本身：单独一行、不加 Markdown/反引号/标点/标题/解释/前后缀，
  也绝不输出“本次 tick 静默结束”“recovery-dispatch tick 空转例行通知
  （重复，契约正常），无需动作。”之类的说明文字——OpenClaw 升级后
  NO_REPLY 解析严格化：只要前后有任何其他文字，整条回复都会被当作
  普通消息投递到频道（2026-11-26 复现实证）。announce 会把任何
  其他文字都投递成频道消息。NO_REPLY 是 Agent 最终响应协议
  （gateway 结构性抑制，delivered=false），不是 recovery-dispatch CLI
  的 stdout，不改变 CLI JSON 契约）
- 两个非空例外（照常报告，绝不 NO_REPLY）：
  - claimed 非空且产生 resumed_ok/advanced/failed_terminal 任一结果
  - CLI 报错或 JSON 解析失败（可观测性优先，原样上报）
