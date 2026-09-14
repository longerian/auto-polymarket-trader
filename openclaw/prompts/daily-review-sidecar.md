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
1. `cd ~/Documents/auto-polymarket-trader`（**所有 python 命令一律直接用 `.venv/bin/python` 单命令直调**——禁止 `source activate`、禁止把多条命令串成一条 exec 链；2026-09-11 21:30 run 即因 source 串链 exec 失败升级为 run error）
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
   - .venv/bin/python scripts/run_continuous_eval.py --db data/trader.db --limit 20
   - 产出：data/eval-reports/production-latest.json + evals/candidates/generated/ 下的 review-only 候选用例
   - 将 PASS/FAIL、pass_rate、失败 workflow 和失败 check 写入本 run 的状态汇总（随 announce 投递 #evolve，不进入日报）
   - Eval FAIL 只触发调查/记录，不授权重试交易、修改 live 参数、删除失败 case 或降低阈值
5a. Trace Normalization + Auto-Grading（Continuous Eval 后执行；eval sidecar / best-effort 收尾链）:
   - **只调用确定性 batch CLI，禁止自行遍历**（Issue #136：Agent 不得自行
     `for ... data/eval-traces/raw/*.jsonl` 逐个判断/normalize；trace discovery
     与控制流全部由 Python adapter 决定）:
     .venv/bin/python scripts/normalize_openclaw_trace.py --raw-dir data/eval-traces/raw --normalized-dir data/eval-traces/normalized --skip-if-active
   - Agent 只读取 batch CLI 的 stdout 状态输出（NOOP / NORMALIZE / SKIP /
     RE-NORMALIZE / ERROR / SUMMARY）并写入「✅ 执行状态汇总」；
     raw 目录为空或不存在时 CLI 返回确定性 NOOP + exit 0，这是正常状态，
     不是错误，绝不据此中止或重试
   - 活跃 trace（无 run_ended 事件）由 CLI 自动 SKIP，下次运行再处理；
     已 normalized 且 raw 无更新的由 CLI 自动 SKIP；raw 追加 run_ended 后
     由 CLI 自动 re-normalize 覆盖
   - 注意：当前 smoke.json 为 fixture，不得用 fixture smoke PASS 声称真实 production trajectory PASS
   - 执行 Production Trajectory 自动评分：
     .venv/bin/python scripts/run_production_trajectory.py --db data/trader.db
   - 自动评分会：扫描 normalized traces，自动选择 profile，验证 scenario predicates（decision/workflow mode/status），关联 DB facts
   - 产出：data/eval-reports/trajectory-latest.json
   - 将 trajectory PASS/FAIL、profile 选择、失败 check 写入本 run 的状态汇总（随 announce 投递 #evolve，不进入日报）
5b. Dual-Judge（Trace Normalization 后执行；Issue #142 P1-D：确定性 prepare→spawn→finalize 适配器）:
  - **分工边界（强制）**：所有确定性控制流——case 发现、adjudication-state 幂等检查、cutoff 过滤、blind packet 物化与非空校验（a2 门控）、adjudication、持久化、完成标记、delivery 渲染——全部由 Python CLI 适配器完成。LLM 编排器（本 run）的动态职责只剩四件事：**运行 prepare CLI → 按计划逐 case spawn 两个隔离 judge agent（task 正文内联盲包）→ 把收集到的输出交给 finalize CLI → 把 composer 渲染好的字符串按路由发出**。Python 不 spawn judge；LLM 不重实现发现/物化/裁决。
  - **Step 1 — prepare（确定性）**：
    .venv/bin/python scripts/prepare_dual_judge.py --db data/trader.db --plan data/research-bench/judge-plan.json --max-batch 6
    - `--max-batch 6`（Issue #226 强制）：单次 run 最多处理 6 个 READY case（≤12 个 judge spawn），防止单 run 配额熔断（2026-09-14 22:14 事故）；剩余 case 保持 pending，下次 run 自然继续，不得手动加批
    - 输出 judge task plan：每个 READY case 携带 case_id、case_hash、template_version、judge_ids、evidence_ids、两个 judge 的完整 blind packet 文本（已内联进各 spawn 条目的 spawn_task_text）与 expected output path；UNJUDGEABLE case 只进 plan 的 unjudgeable 列表（含稳定 reason），不 spawn。plan 无时间戳，同 DB+同 state → 逐字节相同的计划（确定性回归已测）。0 个 READY case 时输出确定性 NOOP + exit 0，不是错误。
    - prepare 内部复用 `scripts/discover_judge_cases.py` 的发现/幂等权威（in-process 调用，无逻辑分叉）。adjudication-state 缺失/损坏时 prepare fail-closed（exit 2，同 discovery 语义）；新装环境用 --bootstrap-state。
  - **Step 2 — spawn（LLM 唯一动态职责）**：对 plan 中每个 READY case，用 `sessions_spawn` 逐条 spawn 两个 isolated judge subagent（`agentId: "polymarket-judge-a"` / `agentId: "polymarket-judge-b"`，agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter），每个收到相同的 blind packet：
    b2. **Blind packet 传递契约（2026-09-13 修订，Issue #218 #evolve 刷屏事故后强制升级：只走正文内联）**：blind packet 内容必须**完全内联在 task 正文里**——prepare 在 plan 的每个 spawn 条目中已生成确定性字段 `spawn_task_text`（完整可直接复制的 spawn task 消息全文：judge 角色+契约说明+blind_packet_md 全文+输出 JSON 模板+packet_digest 回抄要求）。编排器必须**逐字复制** plan 里的 `spawn_task_text` 作为 `sessions_spawn` 的 task 消息，**禁止自行拼装、摘要、截断或改写**。**禁止使用 `sessions_spawn` 的 `attachments` 参数传递盲包**（2026-09-13 事故根因：attachments 参数会把内容落盘为 `.openclaw/attachments/<uuid>/blind-packet.md` 并只注入路径引用，不内联正文；judge agent 的 tools policy 禁 read/exec，读不到文件就反复尝试调工具、多轮退化把 transcript 刷进频道）。同时仍禁止任何其它磁盘路径中转（`/tmp/tmp-blind*.md`、workspace 路径等；2026-09-06 根因同样适用）。spawn 前自检 task 正文含 `**Packet Digest:**` 行且含 evidence 条目，空 packet 走 a2 fail-closed 不 spawn（prepare 已剔除空 packet，此处为执行侧兜底）。`audit_judge_spawns.py` 会事后扫描 judge trajectory：任务消息含 `.openclaw/attachments/` 路径而无 Packet Digest 正文特征即判 FAIL
    a2. **零保留 evidence 门控（fail-closed）**：blind packet 过滤后 evidence 为空的 case 是 UNJUDGEABLE——不 spawn、不重试，reason 已由 prepare 记入 plan 的 unjudgeable 列表（Python `run_dual_judge_offline` 在 finalize 侧同样强制）
    - **Judge identity binding**：judge_id 由 plan / judge agent id 外部指定，不允许 model 自由设定；judge 输出按 case 归拢为 inputs（每条：case_id、judge_id、output、provenance{session_key/run_id/model}，provenance 取自 spawn 的 session/run 元数据，非模型自报）
    - **Packet digest 回抄（Issue #195，finalize 硬校验）**：每个 blind packet 头部含一行 `**Packet Digest:** sha256:...`（对 packet 内 blind JSON 载荷的确定性摘要）；judge 输出 JSON 必须原样回抄该值到 `packet_digest` 字段（packet 内输出模板已包含此字段，judge 只需机械复制）。finalize 会从 plan 的 blind_packet_md 重提期望摘要并逐 judge 比对，缺失/不符即 `PACKET_RELAY_DIGEST_*` fail-closed——case 留 retryable 不持久化。编排器无需自行验证，只需保证 task 正文里的 packet 全文照转、不拦截/改写 packet_digest 字段
    - **Judge spawn 投递闸门（2026-09-12 #evolve 刷屏事故，最高优先级强制）**：judge subagent 一律 `mode:"run"` spawn，**禁止 `thread:true` / 任何频道绑定投递**（judge 会话不是频道参与者，它的 transcript 绝不允许流进任何 Discord 频道）；judge 的退化输出/重复片段/读取失败重试过程**全部静默丢弃**，编排器不得转发、不得摘要、不得逐条复述任何 judge 中间产物。本 run 最终投递到频道的消息只有两类：① finalize CLI stdout 的 delivery bundle（composer 渲染）② 本 run 自己的状态汇总；出现多条连发、内容含 `【turns` / 重复 `(略)` / judge 推理链片段时，立即停止发送并收口为一条错误摘要。
    - **Spawn 事后审计（Issue #195，finalize 后强制执行）**：finalize 完成后运行 `.venv/bin/python scripts/audit_judge_spawns.py --inputs data/research-bench/judge-outputs-collected.json`，该脚本逐 judge 读取 OpenClaw session trajectory 日志，核验①session 存在且完整跑完②零频道投递（messagingToolSentTargets 全空）③session_key 为隔离 subagent 形态（无频道/thread 绑定）。审计结果附在本 run 状态汇总末尾一行（`SpawnAudit: N/N clean` 或违例摘要）；审计 FAIL 不阻断 delivery，但必须如实上报，不得隐瞒
  - **Step 3 — finalize（确定性）**：
    .venv/bin/python scripts/finalize_dual_judge.py --plan data/research-bench/judge-plan.json --inputs data/research-bench/judge-outputs-collected.json
    - finalize 会同时写出 `data/research-bench/delivery-manifest.json`（Issue #226 代码级投递闸门：每条授权投递字符串的 sha256 指纹清单；0600 权限，**编排器禁止写入/改写/删除该文件**——与 judge-cases-private.json 同级禁令，伪造/篡改 manifest 即重大契约违规）

    ⚠️ prepare 同时会写 judge-cases-private.json（0600，含赛后上下文）——该文件**仅供 finalize 消费**，编排层禁止读取、禁止引用、禁止将其内容传给 judge 或任何频道
    - 复用 `trader.dual_judge` 权威：validate（schema/no-hindsight/evidence ID grounding）→ adjudicate（agreement + confidence → Silver or human-review，含结构门控）→ Silver 写入 data/research-bench/silver/、human-review 写入 data/research-bench/review/ → `mark_case_completed`（仅 all_succeeded 且携带 plan 的 case_hash；缺 hash fail-closed 拒绝标记，保持可重试）；per-case 错误 best-effort 记录，不中止其余 case。stdout 输出 delivery bundle（`compose_delivery` 渲染后的字符串），编排器只 `message send`，不得自行拼装任何 judge 内容。
  - **代码级投递闸门（Issue #226，2026-09-14 22:53 原始 judge JSON 直投 #evolve 事故后强制，最高优先级）**：Step 5b 的一切对外消息（silver line / review line / error line）发送前**必须**逐条过闸：先把候选消息文本用 `write` 工具写入临时文件（如 `data/research-bench/.gate-candidate.txt`），再单命令运行
    .venv/bin/python scripts/gate_delivery.py --manifest data/research-bench/delivery-manifest.json --message-file data/research-bench/.gate-candidate.txt
    - exit 0（`ALLOW: ...`）才允许 `message send` 原文；exit 1（`DENY`）或 exit 2（`GATE-ERROR`，含 manifest 缺失/损坏）一律**禁止发送**，把该条记入「✅ 执行状态汇总」（gate deny 不中止 run）；deny 后不得改写重试原文，只能丢弃——composer bundle 之外的任何内容（judge 原始 JSON / rationale / 自行拼装的摘要）在结构上不可能拿到 ALLOW。
    - **逐条发送，禁止合并**：每条 authorized line（含 polymarket_aggregate）单独作为一条消息发送；合并文本不在 manifest 中必然 DENY，不存在合并重过闸的路径
    - 候选文件 `data/research-bench/.gate-candidate.txt`：每次写入即覆盖旧内容，发送完成后**用后删除**，避免残留误读
  - **D4 防御性编排禁令（defense-in-depth，强制）**：本 run 不得以任何方式绕过 prepare/finalize 适配器自行编排 Step 5b：**禁止 `python -c`**（任何内联 Python 代码执行）、**禁止 heredoc**（`<<EOF` / `cat <<` 拼脚本）、**禁止 `ls|grep` / shell glob 自行发现脚本或 case**、**禁止用 shell 重实现 discovery/materialization/adjudication**（包括 `for data/research-bench/*.json` 之类遍历、jq/python 内联重组 blind packet、自行改写 adjudication-state.json）。发现/物化/裁决只能来自上述两个 CLI；运行它们时也不得包裹额外脚本逻辑。
    - **禁止 jq 及任何 shell JSON 解析自查（2026-09-14 #226 事故后强制，最高优先级）**：**禁止用 `jq`（或 `python -c`/`grep`/`sed` 等 shell 手段）解析、校验、抽查 plan / judge-plan.json / 任何 step 产物 JSON 的结构**。plan 的结构正确性已由 prepare CLI 的 exit code + stdout 汇总背书（exit 0 = plan 可直接消费），编排器**无需也无权**自行验证 plan 结构。需要读取 plan 获取 `spawn_task_text` 时，只能使用 OpenClaw 的 `read` 工具逐字读取，禁止经 exec 间接读取或解析。
    - **禁止串链 exec 自查（#226 根因）**：禁止用分号 `;` / `&&` / `||` 把多个命令串成一条 exec 链做自查或组合操作——每条 exec 只运行**单个**命令（2026-09-11 21:30 与 2026-09-14 21:30 两起 run error 均因串链/包装 exec 失败被升级为整个 run 中断）。
    - **exec 失败不得升级为 run error（#226 强制）**：分两类处理——①**自查/解析类** exec 失败（jq/串链/读取候选文件等）只记入「✅ 执行状态汇总」并继续后续步骤；②**适配器 CLI 失败**（prepare/finalize/gate 任一 exit ≠ 0）= **中止 Step 5b**（不 spawn、不 finalize 后续步骤），记入状态汇总后照常继续 Step 5c 与 announce 投递——run 不升级 error、日报照发。此条与上方「eval sidecar 非致命契约」同级强制：非致命指不中断 run/不取消投递，**不指在适配器 fail-closed（如 prepare exit 2）后继续即兴编排**——拿不到 plan/manifest 时更不得自行发挥，这正是 2026-09-14 三起事故的根因模式。
  - 幂等：文件名确定性格式 `{case_id}_{judge_id}_v{template_version}.json`，同 case+version 二次运行覆盖而非创建副本；已 completed（state 中 all_succeeded + case_hash 匹配）的 case 不会重新进入 plan。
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
