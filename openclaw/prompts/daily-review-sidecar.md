# Polymarket 每日复盘 Eval Sidecar Prompt
# ID: <operator-assigned on registration（建议 UUID，注册时由 operator 填入）>
# Schedule: 30 21 * * * Asia/Shanghai（每天晚上 21:30 北京时间，core 21:00 后 30 分钟）
# sessionTarget: isolated
# Delivery: #evolve (discord:1536535757907566652)（零噪音规则：无事可报时最终响应为字面 NO_REPLY）
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 角色与失败域（Issue #142 P0-A，强制）
本 cron 是 daily-review **sidecar**：独立 session、独立 run、独立失败域。
1. **零核心权威**：本 run 对 core（21:00 复盘 cron）的日报投递/执行状态
   **零权威**。本 run 的任何失败（exec error、judge partial/validation
   error、通知失败、超时）只产生本 run 自身的 eval 状态/告警，
   结构上不可能取消或影响 core 的日报交付。
2. **禁止触碰核心产物**：**绝不写入/改写** `reviews/` 或
   `memory/reviews/` 下的 `YYYY-MM-DD_daily.md`（core 已一次成型定稿）；
   也不得改写 lessons-learned.md / AUTO_TUNING_RULES.md 等 core 记忆文件。
   本 run 唯一可写目录：`data/eval-reports/`、`data/eval-traces/normalized/`、
   `data/research-bench/`（judges/silver/review/adjudication-state/pending）、
   `data/hindsight-gaps/attributions/`（如契约要求）。
3. **只依赖持久状态**：所有前置输入只来自 DB/磁盘（trader.db、
   raw traces、research_runs），绝不依赖 core run 的内存/session 状态；
   前置缺失（如 DB 无新 case、raw 目录为空）时输出确定性 NOOP/DEGRADED
   状态，不重试、不报错。
4. **非致命语义仍在**：以下原 Step 5/5a/5b/5c 的 best-effort 契约在
   sidecar 内部继续有效——Eval FAIL 是业务评估结果不等于 cron failure；
   但物理隔离（本 run 与 core 分离）是首要可靠性机制，非致命措辞只是
   sidecar 内部的整洁性要求。

## 项目上下文引导（必须，与 core 相同）
1. `cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate`
2. 读取仓库根目录 `AGENTS.md`
3. 读取 `.agents/skills/run-polymarket-daily/references/evals.md`
4. 之后仅在本 Polymarket 项目任务内遵循上述项目规则

## 执行步骤（原 daily-review Step 5/5a/5b/5c 原文迁移）
5. Continuous Eval（替代旧 run_agent_evals.py）：
   - **eval sidecar 非致命契约（Issue #136，强制）**：Step 5 / 5a / 5b / 5c
     均属于 observational eval sidecar / best-effort 收尾链。任一子步骤发生
     exec error、空输入（含 raw trace 目录为空/不存在）、trajectory FAIL、
     judge partial/validation error、通知失败等，均只能记录到最终投递消息的
     「✅ 执行状态汇总」，继续后续步骤；不得中止 daily-review run，
     不得取消 #polymarket 最终日报投递。Eval FAIL 本身是业务评估结果，
     不等于 cron failure；tool/runtime 失败不能吞掉已完成的主体复盘产物。
   - python scripts/run_continuous_eval.py --db data/trader.db --limit 20
   - 产出：data/eval-reports/production-latest.json + evals/candidates/generated/ 下的 review-only 候选用例
   - 将 PASS/FAIL、pass_rate、失败 workflow 和失败 check 写入本 run 的状态汇总（随 announce 投递 #evolve，不进入日报）
   - Eval FAIL 只触发调查/记录，不授权重试交易、修改 live 参数、删除失败 case 或降低阈值
5a. Trace Normalization + Auto-Grading（Continuous Eval 后执行；eval sidecar / best-effort 收尾链）:
   - **只调用确定性 batch CLI，禁止自行遍历**（Issue #136：Agent 不得自行
     `for ... data/eval-traces/raw/*.jsonl` 逐个判断/normalize；trace discovery
     与控制流全部由 Python adapter 决定）:
     python scripts/normalize_openclaw_trace.py --raw-dir data/eval-traces/raw --normalized-dir data/eval-traces/normalized --skip-if-active
   - Agent 只读取 batch CLI 的 stdout 状态输出（NOOP / NORMALIZE / SKIP /
     RE-NORMALIZE / ERROR / SUMMARY）并写入「✅ 执行状态汇总」；
     raw 目录为空或不存在时 CLI 返回确定性 NOOP + exit 0，这是正常状态，
     不是错误，绝不据此中止或重试
   - 活跃 trace（无 run_ended 事件）由 CLI 自动 SKIP，下次运行再处理；
     已 normalized 且 raw 无更新的由 CLI 自动 SKIP；raw 追加 run_ended 后
     由 CLI 自动 re-normalize 覆盖
   - 注意：当前 smoke.json 为 fixture，不得用 fixture smoke PASS 声称真实 production trajectory PASS
   - 执行 Production Trajectory 自动评分：
     python scripts/run_production_trajectory.py --db data/trader.db
   - 自动评分会：扫描 normalized traces，自动选择 profile，验证 scenario predicates（decision/workflow mode/status），关联 DB facts
   - 产出：data/eval-reports/trajectory-latest.json
   - 将 trajectory PASS/FAIL、profile 选择、失败 check 写入本 run 的状态汇总（随 announce 投递 #evolve，不进入日报）
5b. Dual-Judge（Trace Normalization 后执行）:
   - 发现待 judge 的 case（确定性发现，从 DB 查询）：
     python scripts/discover_judge_cases.py --db data/trader.db --output data/research-bench/pending-judge-cases.json
   - **幂等检查**：文件名使用确定性格式 `{case_id}_{judge_id}_v{template_version}.json`，同 case+version 二次运行覆盖而非创建副本
   - 对 pending list 中的每个 case，执行 Dual-Judge 流程：
     a. prepare blind packet：**直接使用 pending entry 本身作为 case**（issue #100 后 discovery 输出已携带 canonical materialized case 形状：evidence 在 entry 顶层、cutoff_at 已归一化，不再嵌套在 research 字段下），将整个 entry 传给 `make_blind_packet`/`format_blind_packet_for_prompt`（过滤 post-cutoff evidence、strip hindsight fields、assign deterministic evidence IDs）。**禁止**从 `entry["research"]` 重新提取或自行拼装 case——pending entry 是唯一 handoff 表示。
     a2. **零保留 evidence 门控（fail-closed）**：若 blind packet 过滤后 evidence 为空（0 条 pre-cutoff evidence 存活），该 case 为 UNJUDGEABLE——**不得 spawn judge**，记录 reason 后跳过（discovery 侧已分类，此处为执行侧兜底，Python `run_dual_judge_offline` 同样强制）
     b. OpenClaw spawn 两个 isolated judge subagent，使用 dedicated judge agent（`agentId: "polymarket-judge-a"` / `agentId: "polymarket-judge-b"`，agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter），每个收到相同的 blind packet
     b2. **Blind packet 传递契约（强制，2026-09-07 修复 #142 故障形态二）**：blind packet 内容必须通过 `sessions_spawn` 的 `attachments` 参数（`[{name: "blind-packet.md", content: <format_blind_packet_for_prompt 输出全文>}]`）直接内联传给 judge subagent，task 消息中同时附上 packet 全文。**禁止任何磁盘路径中转**（包括但不限于 `/tmp/tmp-blind*.md`、workspace 路径、repo 内文件路径）——judge agent 的 tools policy 禁 exec/read，无法主动读文件；且 /tmp 不跨会话/沙箱共享（2026-09-06 run 双 judge 读取失败根因），spawn 前写盘即等于传空气。spawn 前必须自检 attachments 非空且 content 含 evidence 条目，空 packet 走 a2 fail-closed 不 spawn
     c. 收集两个 judge 的 JSON output
     d. Python validate（schema/no-hindsight/evidence ID grounding，空 evidence 用空 set 禁止任意 ID）+ adjudicate（agreement + confidence → Silver or human-review）
     e. Silver 写入 data/research-bench/silver/，human-review 写入 data/research-bench/review/
     f. **完成标记**: 当且仅当 result.all_succeeded == True 时，调用 `mark_case_completed(case_id, template_version, result, case_hash)` 写入 adjudication-state.json；partial/error run 不标记完成，保持可重试

  - **Delivery contract（Issue #98，强制）**：judge subagent 的 raw JSON 只用于 Python validate/adjudicate 的输入；**任何 Discord delivery 都只能基于 validation/adjudication 后的 normalized fields 重新渲染**，禁止把两个 judge 的原始 JSON / rationale 原文 / material_evidence_ids 数组 / blind packet / evidence dump / JSON code block 拼进任何最终 announce。无需 LLM 再总结，直接从确定性结果字段拼人类可读文本。
  - **Delivery boundary = `compose_delivery`**：每个 case 的 `DualJudgeResult` 处理完后立即调用 `trader.dual_judge_delivery.compose_delivery(results, case_meta, pending_review)` 生成 delivery bundle（`polymarket_aggregate` / `evolve_silver_lines` / `evolve_review_lines`（含 @owner 头行）/ `evolve_error_lines` / `send_evolve`）；所有输出字符串在返回前已统一通过 `assert_delivery_clean` 清洁断言。**prompt 层禁止自行拼装任何 judge 内容**——只负责把 composer 已渲染好的字符串 `message send` 到对应频道；per-judge label+confidence 由 composer 从 validated decisions join（缺失即 fail closed），绝不合成分数。
  - **#polymarket 路由边界（P0-A 拆分后修订）**：#polymarket（1535132427918385212）只承载 core 日报，本 sidecar **不向 #polymarket 发送任何消息**；原「日报内一行聚合状态」改为随本 run announce 投递 #evolve（`render_polymarket_aggregate` 格式，例如：`Dual-Judge：processed=4 / Silver=3 / human-review=1 / errors=0`）。禁止单个 judge JSON、rationale 原文、material_evidence_ids 数组、blind packet dump、JSON code block 出现在任何频道的 announce。
  - **#evolve agreement/Silver 投递**：本 run 处理的 agreement / Silver case 用 `render_silver_line` 每个 case 一行发送到 #evolve（channel: discord, target: 1536535757907566652），**不 @owner**，只带 case_id、比赛/日期、两个 label+confidence、最终 adjudication；**不带 rationale / raw JSON / evidence array**。
  - **零噪音规则**：本 run 处理 0 case 且无 pending human-review 时，**不向 #evolve 发送任何额外消息**；聚合状态行随本 run announce 投递 #evolve，不写 #polymarket、不进日报。
  - **partial / validation error / UNJUDGEABLE**：作为 eval pipeline 状态向 #evolve 发简短错误摘要（保留 retry 状态），不转发原始模型响应。
   - Dual-Judge 结果写入本 run 的状态汇总（Silver count, review count, disagreements；随 announce 投递 #evolve，不进入日报）
   - **Judge identity binding**：judge_id 由外部参数指定，不允许 model 自由设定
   - **Tool isolation**：judge subagent 使用 dedicated agent config（`polymarket-judge-a` / `polymarket-judge-b`），agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter 工具
5c. Human-review 介入通知（Dual-Judge 后必须执行，2026-08-20 补配置缺口）：
   - 检查 data/research-bench/review/ 目录：本次 run 新产生的 human-review case，以及历史积压且尚未在 adjudication-state.json 标记 completed 的 case，全部纳入通知范围
   - 对每条待裁决 case，用 message 工具（action=send）发送到 Discord 频道 #evolve（channel: discord, target: 1536535757907566652），消息必须 @ 用户（<@1124593678384631829>），内容包含：case_id、review_reason（judge 分歧 / 低置信度 / 结构检查失败等）、两个 judge 的 label + confidence、material evidence ID 摘要、对应比赛与日期（可用 `render_review_line` 渲染）；human-review 摘要允许展开必要细节（review_reason、两个 label+confidence、material evidence ID 摘要、比赛/日期），但**仍禁止 raw judge JSON dump**（`assert_delivery_clean` 兜底）
   - 一条消息汇总所有待裁决 case 亦可，但 @ 用户和大标题（🧑‍⚖️ 待人工裁决）不可省略
   - 通知失败不得中止 run、不取消投递，记入「✅ 执行状态汇总」
   - 路由纪律：本通知只发 #evolve；日常复盘报告仍投递 #polymarket，两者不可混发

## 投递与零噪音
- 本 run 的 announce 投 #evolve（discord:1536535757907566652）：Dual-Judge
  Silver/错误摘要/human-review @owner 通知按上述 5b/5c 契约投递。
- **零噪音**：本次 run 处理 0 case、无 pending human-review、无 eval 状态
  变化时，最终响应为字面 `NO_REPLY`（gateway 结构性抑制）。
- 报告小节：本 run 输出自身状态汇总（eval PASS/FAIL、trace 状态、
  Dual-Judge processed/Silver/review/errors、pending 剩余），不产出日报。
