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
   - Issue #63 P2-1 预算自检（代码契约，不由 Agent 心算）：每次候选级
     daily-run 输出携带 tick_elapsed_seconds / tick_budget_remaining_seconds
     （由持久行 claimed_at 推导的真实信度）；当下一步是重研究
     （research_t24 / research_t2）且剩余预算 < 840s（HEAVY_RESEARCH_MIN_SECONDS 720 + FINALIZE_RESERVE 120，含 finalize/checkpoint 尾部余量）
     时，daily-run 输出 session_action=stop / session_reason=budget_deferred，
     该候选已 durable requeue（租约释放、claim_count 保留、checkpoint 完好），
     直接结束本次 session，归下一个 15 分钟 tick 认领续跑
   - 绝不在看到 session_reason=budget_deferred 后自行继续研究或重跑循环
   - 预算自检仅适用于 research 分支；auto-execute 终态仍按 session_action stop 契约执行
   - 使用任务返回的 prompt 与 command（只读的 candidate-scoped daily-run 循环；
     command 自带 --claim-token，逐字使用，绝不自行截断/改写/省略该参数）
   - **T-24 追补分支（Issue #54 R3；#121 起改走 sanctioned producer）**：
     若某次输出 required_action == research_t24，说明该候选的 T-24
     研究缺失（被有界 base batch 延迟，T-2 窗口先于下一个 base
     槽位开启）：**绝不自行把 T-24 研究直接写入
     research/<candidate>.json**（直接 authoritative 写入会被
     #112/#114 routing validator quarantine 到 .routing-violations/）。
     唯一合法通道是单候选 sanctioned producer：
     `python trader.py k3-dispatch --workflow <workflow-id> --candidate-key <key> --run-started-at-epoch $(date +%s) --json`
     (Issue #487 spawn bridge: inside agent exec, k3-dispatch auto-switches
     to the file-queue spawn bridge. CRITICAL: launch the k3-dispatch
     exec in BACKGROUND (do NOT await its return - the dispatcher blocks
     polling response.json files that only THIS session can write;
     awaiting = deadlock). Immediately after backgrounding it, THIS
     session must loop: python trader.py k3-bridge --run <RUN_ID> --json (RUN_ID =
     its manifest_run_id output) for pending requests; for each, spawn the
     specialist via the native sessions_spawn tool (agentId=
     "polymarket-specialist", task=the request message verbatim,
     model=model_override (omit if null), runTimeoutSeconds=
     timeout_seconds+60, collect=true, label=task_id), collect the child
     result via collector wait, then write the response JSON to
     response_path (success: {"returncode":0,"sessionKey":<the
     spawn's raw childSessionKey verbatim - REQUIRED, never rewritten>,
     "resolvedProvider":...,"resolvedModel":...,"fallbackUsed":...,
     "result":...}; failure: {"returncode":1,"error":...,
     "fallbackReason":"timeout"|"killed"|"provider_error" per child
     status}) until the k3-dispatch command exits. (#489) The
     dispatcher rejects success responses whose sessionKey is not the
     childSessionKey linked to that request.
     Contract: docs/spawn-bridge.md)
     （#292：追补委派的预算窗口锚定在本次 k3-dispatch 发起时刻，每追补一次
     独立 1800s；传当前时间即可，绝传 workflow 创建时刻的陈旧 epoch）
     （envelope → specialist staging → schema/provenance 校验 →
     原子 promote，与 batch dispatch 同一 delegate_t24_candidate
     生命周期）。promote 成功后重跑本 directive 原始的 candidate-scoped
     daily-run 命令（不是 k3-dispatch）让 finalize_t24
     覆盖其 digest，然后继续正常 T-2 阶梯。producer 失败 / 超时 /
     预算不足（含 budget_guard stopped）：保持候选 pending 留待下一
     occurrence 重试，报告 blocker，绝不伪造 research 成功，也绝不
     改走直接写文件。此时 durable 行为 running（非终态），同一
     session 内不得再次调用 t2-dispatch（producer 成功路径除外：
     promote 后继续同一 session 的 daily-run 循环）
   - 完成 T-2 research source ladder，写 research JSON，rerun 同一命令直到
     approve_trade / 终态 no_trade / blocker
   - **K3 selective escalation（issue #77 Phase 4 §7.2，default-off）**：
     T-2 默认始终由主 GLM（本 session）执行快速复核。只有当本 session
     在研究中遇到**明确的 material ambiguity**（且仅限以下六类 taxonomy：
     key_absence_lineup_conflict / major_late_injury_suspension /
     lineup_ambiguity / coach_rotation_intent_unclear /
     must_check_unconfirmable / ranking_veto_source_conflict）时，才允许
     考虑委派 `polymarket-specialist` 做该 ambiguity 的定向解决：
     1. 先执行确定性 gate（机器结果分支，不靠记忆；**cutoff 一律由
        durable/claimed T-2 job 的 kickoff 经 canonical
        `t2_usable_until()` 计算，绝不自填 datetime**；同时纳入当前
        tick 剩余预算）：
        `python -c "from trader.config import load_config; from trader.delegation import t2_escalation_gate; from datetime import datetime, timezone; k = load_config().k3_specialists; ok, reason, budget = t2_escalation_gate(enabled=k.enabled, t2_escalation=k.t2_escalation, kickoff=<claimed job kickoff>, now=datetime.now(timezone.utc), minimum_window_seconds=k.t2_k3_minimum_window_seconds, tick_budget_remaining_seconds=<本 tick 剩余秒数>); print('t2-k3-on budget=%d' % budget if ok else 't2-k3-off: ' + reason)"`
        - 输出 `t2-k3-off: ...`（默认）→ **不 spawn**，按既有 T-2
          fail-closed / no-trade 语义，主 GLM 基于现有 evidence + cutoff
          做决策
        - 输出 `t2-k3-on budget=N` → spawn `polymarket-specialist` 并把
          time budget N 传入信封（bounded，不拖垮本 tick）；agent profile
          已含 kimi/k3 → zai/glm-5.2 native fallback（经 smoke 验证），
          **K3 只解决该条 ambiguity**（明确的问题 + 期望的 resolution
          证据格式），不重做整场 T-2 research
     1a. **ambiguity identity（确定性）**：spawn 前用
         `trader.delegation.t2_ambiguity_id(market_id, ambiguity_class,
         question)` 生成 `ambiguity_id`（market+class+归一化具体问题的
         内容哈希）；request/artifact/validator/promoted path/ledger
         全链绑定同一 id——同 class 不同问题 id 不同，validator 拒绝
         same-class scope widening
     2. specialist 写 staging
        `data/t2-escalations/.staging/<market_id>/<ambiguity_id>.json`
        （market_id + ambiguity_id + ambiguity_class + resolved +
        resolution.summary + resolution.sources，
        **禁止任何 decision 字段（含嵌套）**：ranking/veto/order/
        confidence/decision/approve/trade/execute——validator 递归扫描，
        决策权始终在本 T-2 主流程）
     3. specialist 返回后、promote/consume **之前**重新检查 cutoff
        （`t2_consume_gate`：now >= canonical cutoff → resolution 不
        消费，fail closed）；随后
        `trader.delegation.validate_t2_resolution` 确定性验证（taxonomy
        + ambiguity_id 重derive 绑定 + 递归 decision-free + source
        tz-aware + **source published_at 不得晚于 canonical cutoff**）→
        `promote_t2_resolution` 原子 promote 到
        `data/t2-escalations/resolutions/<market_id>/<ambiguity_id>.json`
        （主流程只消费本次 promote 返回的 exact path，不按 market-only
        path 猜）
     4. 主流程读取 promoted resolution 作为 ambiguity 证据输入，继续
        既有 T-2 决策链（approve_trade / no_trade 仍由主流程做）
     5. escalation 失败/超时（§8.5）→ 返回主流程，按现有 evidence +
        cutoff 做 fail-closed decision，不允许无限 retry 越过 cutoff
     6. **ledger writer（确定性命令，绕过即违规）**：每次尝试经
        `python scripts/openclaw_delegation.py --t2-escalation --t2-market <market_id> --t2-ambiguity-id <ambiguity_id> --t2-workflow <所属 T-2 workflow id> --record-json '<JSON>'`
        写入 `data/t2-escalations/delegations.jsonl`（append-only
        attempt ledger：task_id=`<ambiguity_id>-a<attempt>`、
        phase=t2_escalation、subject_id=market_id、workflow_id=所属
        T-2 workflow；CLI 校验 phase/market/ambiguity 一致，不得手写
        JSONL 绕过）
     - **禁止**：为了 K3 修改 SQLite T-2 authority、全量 T-2 迁移 K3、
       双写 research artifact（K3 只写 t2-escalations/，research JSON
       唯一作者仍是主 GLM）
   - **必查项刷新（missing-signals 反馈闭环，PR #74，2026-08-20）**：T-2
     研究前必读
     ~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md
     （workspace 权威副本，不要用裸相对路径）。**消费资格过滤（must-check
     gate，R3 契约）**：只有满足以下全部条件的行才是强制必查项：
     分类 == 未查，且 pre_match_source_url、published_at、
     decision_cutoff_at 三个字段全部有效（非缺失/非 (待验证)/非 n/a）且
     published_at <= decision_cutoff_at；任何字段缺失或待验证一律 fail
     closed，不影响 high confidence。观察 类绝不注入查询、不 gate
     confidence（仅复盘记录）；源质量 类只作 source 排除/降权规则；
     被淹没 类只要求在 contrary_case/证据权重中显式处理，不走 must-check
     query gate。轮换/伤停/首发类信号往往
     接近开赛才公开，T-24 已覆盖的必查项在 T-2 阶梯必须重新检索刷新一遍；
     命中同联赛/同场景的有效 must-check 未被最新证据覆盖时，不得给
     high confidence（与 scan-12h.md 第 4 步同一契约）。
   - 仅当（a）该任务 prompt 明确为 auto-enabled 变体，且（b）已到达精确的
     approve_trade snapshot 时，才允许运行它给出的唯一命令：
     python trader.py daily-auto-execute --workflow <wf> --market <market> --json
   - ❌ 绝不使用 execute / daily-approve / 任何其他提交路径
   - ❌ 绝不 submit/cancel/replace/close/reprice 真实订单
4. 循环续停规则（R4 契约，机器可读、由 SQLite 持久状态驱动）：
   - 每一步处理输出都带 session_action / continue_dispatch 字段：
     daily-run（候选级）与 daily-auto-execute 的输出由持久
     automation_runs 行状态推导；t2-dispatch 的输出表示本 tick 是否
     认领到了工作
   - 候选处理仍在阶梯中（required_action == research_t2 或 research_t24，
     durable 行 running，session_action == "continue"）→ 继续 rerun 该候选
     自己的 command，此时不得调用 t2-dispatch
   - 该候选处理结束（approve_trade 已按规则处理 / 终态 no_trade /
     blocker / failed / missed / auto-execute 干净提交）后，看最后一次
     输出的 session_action：
     #63 契约：候选级终态一律 stop——包括干净提交成功
     （daily-auto-execute 成功后 session_action 也是 stop），
     为 "stop"；任何到期兄弟候选归下一个固定 15 分钟 tick 认领，
     同一 session 不得再调用 t2-dispatch
     「claim 1 → 完成到终态 → session 结束（stop）」
   - 只要输出 session_action == "stop"（干净提交成功 / retry-later 重回
     scheduled、确定性 failed、missed、investigate/blocker、manual_review
     等非阶梯中状态）→ 立即结束本次 dispatcher session，绝不再调用
     t2-dispatch；SQLite 权威状态留给下一个 15 分钟 tick 决定是否重领
   - 空 tick 判定（三个条件必须同时成立，缺一不可）：
     claimed == [] AND missed == [] AND 本次 session 从未认领/处理过任何候选
     → 本次 tick 的最终回复必须精确为：
     NO_REPLY
     （就是字面 NO_REPLY 本身：不加 Markdown/反引号/标点/标题/解释/前后缀，
     也绝不输出“本次 tick 静默结束”之类的说明文字——announce 会把任何
     其他文字都投递成频道消息，这正是 8/15 噪音回归的根因。NO_REPLY 是
     Agent 最终响应协议（gateway 结构性抑制，delivered=false），
     不是 t2-dispatch CLI 的 stdout，不改变 CLI JSON 契约）
     ⚠️ 谓词必须显式排除 missed：dispatch_due_t2_work() 的 session_action
     只由 claimed 推导，missed 不参与判定——missed-only tick 同样返回
     continue_dispatch == false，所以不能只看 continue_dispatch，
     必须逐项核对 claimed == [] AND missed == []
   - 两个非空例外（照常报告，绝不 NO_REPLY）：
     ① 本次 session 已认领/处理过候选，之后再次 t2-dispatch 发现队列为空
       ——这不是空 tick，照常报告已做的工作
     ② missed != [] / 需人工关注的诊断——永远正常 actionable 报告
5. 有 missed → 报告 missed run_id 与诊断（t2_recheck_missing），提醒人工补查，
   然后 session 结束（missed 属于 stop 信号，照常报告，绝不 NO_REPLY）

## 预算自检的原因（#63 P2-1，不得回退）
- 单次重研究（research_t24 / research_t2）典型耗时：
  - source ladder 检索约 6 分钟
  - 模型单次推理生成 research JSON 约 6 分钟
  - 最小安全余量：720 秒（HEAVY_RESEARCH_MIN_SECONDS，代码常量）
- tick 预算：900 秒（dispatcher cron timeoutSeconds）
- 判定由代码执行（daily-run 输出 budget_deferred），不由 Agent 心算
- 剩余预算不足 840s（720 研究 + 120 finalize/checkpoint 尾部余量）时不启动下一步重研究：durable requeue（租约释放、
  claim_count 保留），research/<candidate>.json checkpoint 已 durable（#54），
  下一个 tick 从 checkpoint 续跑，绝不从头重做

## 一次只认领一个的原因（生产契约，不得回退）
- Agent 是串行 worker，没有 per-job start/ack 机制；租约只能保护
  真正已开始的工作，不能预占后面顺序处理的多个任务
- 若 Agent 在处理第 1 个任务时死掉，未被碰过的到期兄弟行仍是
  scheduled，下一个 15 分钟 tick 可立即认领，不会被空置的租约拖到
  kickoff−60s 截止而 missed
- ❌ 不得用 --batch-size > 1 预认领多个顺序任务（那是诊断/人工专用）

## 非成功结果及终态必须停止本次 session 的原因（#63 契约，不得回退）
- retry-later（瞬时 PublicDataUnavailable 等 #49 路径）会把同一 durable 行
  放回 scheduled 并释放租约；若同一 session 立即再次 t2-dispatch，
  该行仍是「最早到期」而被反复重领，几分钟内烧光 3 次 claim 预算，
  违背「重试分散到后续 15 分钟 tick」的重试节奏
- 终态同样必须停止（#63 P1-2）：干净提交成功也是本候选的终态；
  同 session 链式认领兄弟会把 session 时长与兄弟数量耦合，
  曾把整个 900s tick 烧在重跑已终态候选上（2026-08-16 K联赛事故）
- 因此续停决策只看机器可读的 session_action（由持久行状态推导，
  绝不解析错误字符串）：仅阶梯中（running）才 continue，其余一律 stop
- stop 不丢工作：SQLite 是权威，下一个固定 tick 会重领 retryable 行、
  或跳过已 failed/missed 的行去认领下一个到期兄弟

## 安全边界（违反即停止并报告）
- 远程写仅允许 daily-auto-execute 且必须全部 gates 通过
- 不创建/修改/删除任何 cron 或 one-shot 任务
- 任务 claim 有 60 分钟租约：超时未完成的任务会被后续 tick 有界接管
  （最多 3 次 claim），随后 fail-closed 为 missed + blocker
- 生产语义一次只认领一个任务；租约只保护已开始的工作
- 非成功结果（retry-later / failed / missed / investigate）必须停止本次
  session，不得再调用 t2-dispatch；重试节奏归下一个 15 分钟 tick 所有
