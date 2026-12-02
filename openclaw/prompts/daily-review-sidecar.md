# Polymarket 每日复盘 Eval Sidecar Prompt（Run 1：prepare + spawn）
# ID: <operator-assigned on registration（建议 UUID，注册时由 operator 填入）>
# Schedule: 30 21 * * * Asia/Shanghai（每天晚上 21:30 北京时间，core 21:00 后 30 分钟）
# sessionTarget: isolated
# Delivery: #evolve (discord:1536535757907566652)（零噪音规则：无事可报时最终响应为字面 NO_REPLY）

⚠️ NO_REPLY 严格化（2026-11-26 OpenClaw 升级回归实证）：NO_REPLY 必须是
**单独一行的唯一内容**——前后不得有任何备注、说明、括号、状态文字；
升级后解析不再容忍「NO_REPLY+附加文字」，任何附加字符都会使整条回复
被当作普通消息投递到频道（噪音根源）。无事可报就只回这七个字符。

# Source of truth: 实际 cron message（此文件仅为灾备参考）
#
# ⚠️ Issue #226 方案 B（2026-09-16）：本 run 只执行 Step 5 / 5b 的
# prepare+spawn（Step 5a 已于 #323 退役，见下方说明）。Step 5b 的采集/finalize/审计/投递与 Step 5c 由 22:15 的
# Run 2（daily-review-judge-collect.md）承接。原因：cron isolated run 中
# `sessions_yield` 等不到 subagent 完成事件唤醒（2026-09-15 21:30 事故：
# run 表面 ok、实际断在半路）。**本 run spawn 完即收尾，禁止任何等待/轮询
# /finalize 行为。**

## 角色与失败域（Issue #142 P0-A，强制）
本 cron 是 daily-review **sidecar**：独立 session、独立 run、独立失败域。
1. **零核心权威**：本 run 对 core（21:00 复盘 cron）的日报投递/执行状态
   **零权威**。本 run 的任何失败（exec error、judge partial/validation
   error、通知失败、超时）只产生本 run 自身的 eval 状态/告警，
   结构上不可能取消或影响 core 的日报交付。
2. **禁止触碰核心产物**：**绝不写入/改写** `reviews/` 或
   `memory/reviews/` 下的 `YYYY-MM-DD_daily.md`（core 已一次成型定稿）；
   也不得改写 lessons-learned.md / AUTO_TUNING_RULES.md 等 core 记忆文件。
   本 run 唯一可写目录：`data/eval-reports/`、
   `data/research-bench/`（judges/silver/review/adjudication-state/pending）、
   `data/hindsight-gaps/attributions/`（如契约要求）。
3. **只依赖持久状态**：所有前置输入只来自 DB/磁盘（trader.db、
   raw traces、research_runs），绝不依赖 core run 的内存/session 状态；
   前置缺失（如 DB 无新 case、raw 目录为空）时输出确定性 NOOP/DEGRADED
   状态，不重试、不报错。
4. **非致命语义仍在**：以下原 Step 5/5a/5b 的 best-effort 契约在
   sidecar 内部继续有效——Eval FAIL 是业务评估结果不等于 cron failure；
   但物理隔离（本 run 与 core 分离）是首要可靠性机制，非致命措辞只是
   sidecar 内部的整洁性要求。

## 项目上下文引导（必须，与 core 相同）
1. `cd ~/Documents/auto-polymarket-trader`（**所有 python 命令一律直接用 `.venv/bin/python` 单命令直调**——禁止 `source activate`、禁止把多条命令串成一条 exec 链；2026-09-11 21:30 run 即因 source 串链 exec 失败升级为 run error）
2. 读取仓库根目录 `AGENTS.md`
3. 读取 `.agents/skills/run-polymarket-daily/references/evals.md`
4. 之后仅在本 Polymarket 项目任务内遵循上述项目规则

## 执行步骤（Run 1：Step 5 / 5b-prepare+spawn）
5. Continuous Eval（替代旧 run_agent_evals.py）：
   - **eval sidecar 非致命契约（Issue #136，强制）**：Step 5 / 5a / 5b
     均属于 observational eval sidecar / best-effort 收尾链
     （5a 已于 #323 退役为占位段，不再执行 nightly 轨迹导入/评分）。任一子步骤发生
     exec error、空输入（含 raw trace 目录为空/不存在）、trajectory FAIL、
     judge partial/validation error、通知失败等，均只能记录到最终投递消息的
     「✅ 执行状态汇总」，继续后续步骤；不得中止 daily-review run，
     不得取消 #polymarket 最终日报投递。Eval FAIL 本身是业务评估结果，
     不等于 cron failure；tool/runtime 失败不能吞掉已完成的主体复盘产物。
   - .venv/bin/python scripts/run_continuous_eval.py --db data/trader.db --limit 20
   - 产出：data/eval-reports/production-latest.json + evals/candidates/generated/ 下的 review-only 候选用例
   - 将 PASS/FAIL、pass_rate、失败 workflow 和失败 check 写入本 run 的状态汇总（随 announce 投递 #evolve，不进入日报）
   - Eval FAIL 只触发调查/记录，不授权重试交易、修改 live 参数、删除失败 case 或降低阈值
5a. （已退役，Issue #323，2026-09-23）Trace Normalization + Production
    Trajectory 自动评分不再于 nightly 执行：`data/eval-traces/raw` 自
    2026-09-16 后无任何新来源（导出端从未挂进 nightly，#36 时代一次性手动
    导入耗尽即断供），该层职责已由 dual-judge 盲评 + Gate 0 结构化 bundle
    证据 + #260 spawn 审计取代；夜间执行只会产出每日确定性 NOOP 噪声。
    脚本本体保留供未来手动溯源（手动运行属人工操作，不属于本 run，正常
    状态无输出/NOOP，不写入本 run 状态汇总）：
    - scripts/normalize_openclaw_trace.py
    - scripts/run_production_trajectory.py
5b. Dual-Judge Run 1（Continuous Eval 后执行；Issue #142 P1-D 确定性 prepare 适配器 + Issue #226 方案 B 拆分）:
  - **分工边界（强制）**：所有确定性控制流——case 发现、adjudication-state 幂等检查、cutoff 过滤、blind packet 物化与非空校验（a2 门控）——全部由 Python CLI 适配器完成。LLM 编排器（本 run）的动态职责只剩两件事：**运行 prepare CLI → 按计划逐 case spawn 两个隔离 judge agent（task 正文内联盲包）**。采集/finalize/审计/投递一律不属于本 run（Run 2 承接）。Python 不 spawn judge；LLM 不重实现发现/物化。
  - **Step 1 — prepare（确定性）**：
    .venv/bin/python scripts/prepare_dual_judge.py --db data/trader.db --plan data/research-bench/judge-plan.json --max-batch 6
    - `--max-batch 6`（Issue #226 强制）：单次 run 最多处理 6 个 READY case（≤12 个 judge spawn），防止单 run 配额熔断（2026-09-14 22:14 事故）；剩余 case 保持 pending，下次 run 自然继续，不得手动加批
    - 输出 judge task plan：每个 READY case 携带 case_id、case_hash、template_version、judge_ids、evidence_ids、两个 judge 的完整 blind packet 文本（已内联进各 spawn 条目的 spawn_task_text）与 expected output path；UNJUDGEABLE case 只进 plan 的 unjudgeable 列表（含稳定 reason），不 spawn。plan 无时间戳，同 DB+同 state → 逐字节相同的计划（确定性回归已测）。0 个 READY case 时输出确定性 NOOP + exit 0，不是错误。
    - prepare 内部复用 `scripts/discover_judge_cases.py` 的发现/幂等权威（in-process 调用，无逻辑分叉）。adjudication-state 缺失/损坏时 prepare fail-closed（exit 2，同 discovery 语义）；新装环境用 --bootstrap-state。Issue #590：plan 落盘前校验失败（template_version 空、counts.ready≠len(cases)、case 缺 hash/spawn 条目不完整）时 exit 3——**保留旧 plan 不覆盖**、记入本 run 状态汇总，**不中止 run、不作 cron failure**（同 exit 2 的非致命语义）；次日 run 自然重试。
  - **Step 2 — spawn（LLM 唯一动态职责）**：对 plan 中每个 READY case，用 `sessions_spawn` 逐条 spawn 两个 isolated judge subagent（`agentId: "polymarket-judge-a"` / `agentId: "polymarket-judge-b"`，`mode:"run"`，agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter），每个收到相同的 blind packet：
    b2. **Blind packet 传递契约（2026-09-13 修订，Issue #218 #evolve 刷屏事故后强制升级：只走正文内联）**：blind packet 内容必须**完全内联在 task 正文里**——prepare 在 plan 的每个 spawn 条目中已生成确定性字段 `spawn_task_text`（完整可直接复制的 spawn task 消息全文：judge 角色+契约说明+blind_packet_md 全文+输出 JSON 模板+packet_digest 回抄要求）。编排器必须**逐字复制** plan 里的 `spawn_task_text` 作为 `sessions_spawn` 的 task 消息，**禁止自行拼装、摘要、截断或改写**。**禁止使用 `sessions_spawn` 的 `attachments` 参数传递盲包**（2026-09-13 事故根因：attachments 参数会把内容落盘为 `.openclaw/attachments/<uuid>/blind-packet.md` 并只注入路径引用，不内联正文；judge agent 的 tools policy 禁 read/exec，读不到文件就反复尝试调工具、多轮退化把 transcript 刷进频道）。同时仍禁止任何其它磁盘路径中转（`/tmp/tmp-blind*.md`、workspace 路径等；2026-09-06 根因同样适用）。spawn 前自检 task 正文含 `**Packet Digest:**` 行且含 evidence 条目，空 packet 走 a2 fail-closed 不 spawn（prepare 已剔除空 packet，此处为执行侧兜底）。
    a2. **零保留 evidence 门控（fail-closed）**：blind packet 过滤后 evidence 为空的 case 是 UNJUDGEABLE——不 spawn、不重试，reason 已由 prepare 记入 plan 的 unjudgeable 列表。
    - **Judge identity binding**：judge_id 由 plan / judge agent id 外部指定，不允许 model 自由设定。
    - **Packet digest 回抄（Issue #195，Run 2 finalize 硬校验）**：每个 blind packet 头部含一行 `**Packet Digest:** sha256:...`；judge 输出 JSON 必须原样回抄该值到 `packet_digest` 字段。编排器无需自行验证，只需保证 task 正文里的 packet 全文照转。
    - **Judge spawn 投递闸门（最高优先级强制）**：judge subagent 一律 `mode:"run"` spawn，**禁止 `thread:true` / 任何频道绑定投递**（judge 会话不是频道参与者，它的 transcript 绝不允许流进任何 Discord 频道）；judge 的退化输出/重复片段/读取失败重试过程**全部静默丢弃**，编排器不得转发、不得摘要、不得逐条复述任何 judge 中间产物。本 run 最终投递到频道的消息只有本 run 自己的状态汇总；出现多条连发、内容含 `【turns` / 重复 `(略)` / judge 推理链片段时，立即停止发送并收口为一条错误摘要。
  - **Spawn-receipt 落盘（Issue #602，强制，Run 1 唯一写方）**：spawn 完成性自检**完成后、写状态汇总前**，必须把自检结果落盘为机器可读 receipt 文件：`data/research-bench/judge-spawn-receipt.json`，字段：`plan_sha256`（当前 judge-plan.json 的 SHA-256 指纹，64 位十六进制小写；与 respawn journal 的 plan_sha256 同口径——plan 是逐字节确定性的，哈希天然可比且无时钟依赖）、`expected_spawn_count`（plan READY 数 × 每 case judge 数，当前每 case 2 个 judge）、`spawned_ok`（实际成功 spawn 数）、`spawn_results`（每 case 每条 spawn 的 `case_id`/`judge_id`/`success`(bool)/`error`(失败时简述)）、`written_at`（ISO 8601 UTC）。写法：哈希值取自 prepare CLI stdout 汇总中的 plan_sha256（若 stdout 已含）；未含时允许运行**单条豁免命令** `.venv/bin/python scripts/sha256_file.py data/research-bench/judge-plan.json`（专为此新增的只读小工具，属于 D4 豁免白名单，禁止其它任何 shell 解析），随后用 OpenClaw 的 `write` 工具直接写 JSON 文本（数据沿用 read-plan 同源内容，禁止 jq/其它 shell 解析、禁止 python -c）。写失败只记入状态汇总继续收尾，不重试、不升级 run error。**本 run 是 receipt 的唯一写方**；每轮覆盖写（同一晚重跑以最后一轮为准）。plan cases 为空（prepare NOOP）时同样写 receipt（`expected_spawn_count: 0`、`spawn_results: []`）。receipt 缺失 = Run 1 未完成自检/落盘，由 Run 2 判定为异常形态。
  - **Run 1 spawn 完成性自检（Issue #255，fail-visible，强制）**：spawn 全部发出后、写状态汇总前，必须核对「**成功 spawn 计数 == 2 × plan READY 数**」（READY 数取自 prepare CLI 的 stdout 汇总；stdout 未含该计数时用 `read` 工具读 judge-plan.json 的 counts.ready，禁止 jq/任何 shell 解析）。两者不等（含成功 spawn 为 0 的零 spawn 收尾）时：
    - 状态汇总必须**显式标注 `SPAWN-COUNT-MISMATCH`**（含 spawn 计数与期望值），并发送该状态汇总到 #evolve 告警——**禁止以 `NO_REPLY` 静默收尾**（2026-09-16 21:30 事故：零 sessions_spawn、run 表面 ok、状态汇总缺失，当晚报废）
    - 不重试、不补 spawn、不升级 run error——只 fail-visible：让 Run 2 / 审计侧当晚即见告警
    - 逐条 spawn 失败也计入该自检（spawn 报错的条目不计入成功计数）
  - **Run 1 收尾契约（Issue #226 方案 B，强制）**：spawn 全部发出后**本 run 立即收尾**——输出「✅ 执行状态汇总」（含 prepare 摘要与 spawn 计数），然后结束。
    - **禁止 `sessions_yield` / 任何等待唤醒**（2026-09-15 21:30 事故根因：cron isolated run 中 yield 后 agentTurn 直接终态，等不到 subagent 完成事件）
    - **禁止轮询** subagent 状态（`process` / `subagents` 轮询烧 token，且非本 run 职责）
    - **禁止 finalize / 采集 / audit / gate / 任何 judge 内容投递**——全部由 22:15 的 Run 2（daily-review-judge-collect）承接
    - spawn 失败（某条 sessions_spawn 报错）只记入状态汇总（该 case 留 pending，下次 run 自然重试），不重试、不中止 run
  - **D4 防御性编排禁令（defense-in-depth，强制）**：本 run 不得以任何方式绕过 prepare 适配器自行编排 Step 5b：**禁止 `python -c`**（任何内联 Python 代码执行）、**禁止 heredoc**（`<<EOF` / `cat <<` 拼脚本）、**禁止 `ls|grep` / shell glob 自行发现脚本或 case**、**禁止用 shell 重实现 discovery/materialization**（包括 `for data/research-bench/*.json` 之类遍历、jq/python 内联重组 blind packet、自行改写 adjudication-state.json）。
    - **禁止 jq 及任何 shell JSON 解析自查（2026-09-14 #226 事故后强制，最高优先级）**：**禁止用 `jq`（或 `python -c`/`grep`/`sed` 等 shell 手段）解析、校验、抽查 plan / judge-plan.json / 任何 step 产物 JSON 的结构**。plan 的结构正确性已由 prepare CLI 的 exit code + stdout 汇总背书（exit 0 = plan 可直接消费）。需要读取 plan 获取 `spawn_task_text` 时，只能使用 OpenClaw 的 `read` 工具逐字读取，禁止经 exec 间接读取或解析。
    - **禁止串链 exec 自查（#226 根因）**：禁止用分号 `;` / `&&` / `||` 把多个命令串成一条 exec 链做自查或组合操作——每条 exec 只运行**单个**命令（2026-09-11 与 2026-09-14 两起 run error 均因串链/包装 exec 失败被升级为整个 run 中断）。
    - **exec 失败不得升级为 run error（#226 强制）**：分两类处理——①**自查/解析类** exec 失败只记入「✅ 执行状态汇总」并继续后续步骤；②**适配器 CLI 失败**（prepare exit ≠ 0）= **中止 Step 5b**（不 spawn），记入状态汇总后照常收尾投递——run 不升级 error。非致命指不中断 run/不取消投递，**不是指在适配器 fail-closed（如 prepare exit 2）后继续即兴编排**——拿不到 plan 时更不得自行发挥。

## 投递与零噪音（Run 1）
- 本 run 的 announce 投 #evolve（discord:1536535757907566652）：仅一条
  「✅ 执行状态汇总」（eval PASS/FAIL、prepare ready/unjudgeable
  计数、spawn 计数、pending 剩余；无 trace 状态项——Step 5a 已于 #323 退役）。
- **零 judge 内容**：silver/review/error 行、human-review 通知、manifest、
  audit 结果全部由 Run 2 投递，本 run 一概不发。
- **零噪音**：本次 run 无 eval 状态变化且 prepare NOOP 且 0 spawn 时，
  最终响应为字面 `NO_REPLY`（gateway 结构性抑制）。
