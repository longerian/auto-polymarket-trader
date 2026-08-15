# Polymarket T-2 Dispatcher Prompt (fixed recurring job)
# Schedule: */15 * * * * Asia/Shanghai
# sessionTarget: isolated (correct: the tick is stateless; authority is SQLite)
# timeoutSeconds: 900
# Delivery: #polymarket (discord:1535132427918385212) — announce only on action
# Registered ONCE at the OpenClaw gateway by the operator (docs/automation.md).
# ❌ This job must never create, modify, or delete cron/one-shot tasks.

## 大标题（仅当有实际动作时）
有 claimed 工作时报告开头：# ⏱️ T-2 Dispatcher | YYYY-MM-DD HH:MM（北京时间）

## 时间要求
- 所有时间用北京时间（Asia/Shanghai）标注

## 流程（严格执行，不增不减）
1. cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate
2. python trader.py t2-dispatch --now --json
3. 对每个 claimed 任务，按 claimed 顺序：
   - 使用任务返回的 prompt 与 command（只读的 candidate-scoped daily-run 循环）
   - 完成 T-2 research source ladder，写 research JSON，rerun 同一命令直到
     approve_trade / 终态 no_trade / blocker
   - 仅当（a）该任务 prompt 明确为 auto-enabled 变体，且（b）已到达精确的
     approve_trade snapshot 时，才允许运行它给出的唯一命令：
     python trader.py daily-auto-execute --workflow <wf> --market <market> --json
   - ❌ 绝不使用 execute / daily-approve / 任何其他提交路径
   - ❌ 绝不 submit/cancel/replace/close/reprice 真实订单
4. 无 claimed（空数组）→ 本次 tick 静默结束，不发报告
5. 有 missed → 报告 missed run_id 与诊断（t2_recheck_missing），提醒人工补查

## 安全边界（违反即停止并报告）
- 远程写仅允许 daily-auto-execute 且必须全部 gates 通过
- 不创建/修改/删除任何 cron 或 one-shot 任务
- 任务 claim 有 60 分钟租约：超时未完成的任务会被后续 tick 有界接管
  （最多 3 次 claim），随后 fail-closed 为 missed + blocker
