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
   （默认 batch-size 1：一次 tick 只认领最早到期的一个候选）
3. 若 claimed 非空，处理这一个任务直到终态：
   - 使用任务返回的 prompt 与 command（只读的 candidate-scoped daily-run 循环）
   - 完成 T-2 research source ladder，写 research JSON，rerun 同一命令直到
     approve_trade / 终态 no_trade / blocker
   - 仅当（a）该任务 prompt 明确为 auto-enabled 变体，且（b）已到达精确的
     approve_trade snapshot 时，才允许运行它给出的唯一命令：
     python trader.py daily-auto-execute --workflow <wf> --market <market> --json
   - ❌ 绝不使用 execute / daily-approve / 任何其他提交路径
   - ❌ 绝不 submit/cancel/replace/close/reprice 真实订单
4. 该任务到达终态（completed / failed / missed / blocker）后，再次运行
   python trader.py t2-dispatch --now --json 认领下一个到期候选；
   只要返回的 claimed 非空且本 session 时间预算还够，就重复
   「claim 1 → 完成 → 重新调用」这个循环（loop-until-empty）
5. 无 claimed（空数组）→ 本次 tick 静默结束，不发报告
6. 有 missed → 报告 missed run_id 与诊断（t2_recheck_missing），提醒人工补查

## 一次只认领一个的原因（生产契约，不得回退）
- Agent 是串行 worker，没有 per-job start/ack 机制；租约只能保护
  真正已开始的工作，不能预占后面顺序处理的多个任务
- 若 Agent 在处理第 1 个任务时死掉，未被碰过的到期兄弟行仍是
  scheduled，下一个 15 分钟 tick 可立即认领，不会被空置的租约拖到
  kickoff−60s 截止而 missed
- ❌ 不得用 --batch-size > 1 预认领多个顺序任务（那是诊断/人工专用）

## 安全边界（违反即停止并报告）
- 远程写仅允许 daily-auto-execute 且必须全部 gates 通过
- 不创建/修改/删除任何 cron 或 one-shot 任务
- 任务 claim 有 60 分钟租约：超时未完成的任务会被后续 tick 有界接管
  （最多 3 次 claim），随后 fail-closed 为 missed + blocker
- 生产语义一次只认领一个任务；租约只保护已开始的工作
