# Polymarket 每日复盘 Judge Collect Prompt（Run 2：collect + finalize + 投递）
# ID: <operator-assigned on registration（建议 UUID，注册时由 operator 填入）>
# Schedule: 15 22 * * * Asia/Shanghai（每天晚上 22:15 北京时间，Run 1 21:30
#   spawn 完成后留 45 分钟 judge 执行窗口）
# sessionTarget: isolated
# Delivery: #evolve (discord:1536535757907566652)（零噪音规则：无事可报时最终响应为字面 NO_REPLY）
# Source of truth: 实际 cron message（此文件仅为灾备参考）
#
# ⚠️ Issue #226 方案 B（2026-09-16）：本 run 承接 Run 1（daily-review-sidecar，
# 21:30 prepare+spawn）的后续：从 judge subagent transcript 确定性采集输出 →
# finalize → SpawnAudit → 投递闸门 → #evolve 投递 → human-review 通知。
# 之所以拆两个 run：cron isolated run 中 `sessions_yield` 等不到 subagent
# 完成事件唤醒（2026-09-15 21:30 事故）。本 run 自己 spawn 的 judge 一律
# 不存在——本 run 从不主动首发 spawn（Issue #331 起唯一例外：C2.5 的
# **有界补发**，且补发决策由确定性 CLI 给出，LLM 只逐字转发）。

## ⚠️ Issue #331 缺失自动补发（2026-09-27）：C2 采集后若 missing>0，
# 执行 C2.5：调用 `scripts/respawn_missing_judges.py`（确定性核对+预算+journal），
# 按 respawn-tasks.json 逐字 sessions_spawn 补发，有界等待后重采集一次，
# 然后照常 finalize。单 (case, judge) 最多 2 次补发，超出 fail-closed 留在
# journal 与状态汇总。
#
## ⚠️ Issue #363 补发两缺口修复（2026-10-06）：① 本 prompt 必须与 gateway
# 实际 cron message 保持同步（live job 5f498581 曾停留在 #331 之前的版本——
# 从未调用 planner，respawn-journal.jsonl 直到 2026-10-06 人工首跑才存在；
# 注册契约见 cron-manifest.yaml）；② 新增 C3.5 validation-rejected 补发：
# finalize 硬拒（transcript 存在但内容被拒，如 #318 evidence ID typo）也
# 进入同一 bounded respawn 预算。

## 角色与失败域（Issue #142 P0-A，强制）
本 cron 是 daily-review sidecar 的 Run 2：独立 session、独立 run、独立失败域。
1. **零核心权威**：本 run 对 core（21:00 复盘 cron）与 Run 1 的执行状态
   **零权威**。本 run 的任何失败只产生本 run 自身的 eval 状态/告警，
   结构上不可能取消或影响 core 的日报交付。
2. **禁止触碰核心产物**：**绝不写入/改写** `reviews/` 或
   `memory/reviews/` 下的 `YYYY-MM-DD_daily.md`；也不得改写
   lessons-learned.md / AUTO_TUNING_RULES.md 等 core 记忆文件。
   本 run 唯一可写目录：`data/research-bench/`（judges/silver/review/
   adjudication-state/pending/spawn-out 之外不含 trace/eval 目录）。
3. **只依赖持久状态**：所有输入只来自磁盘（judge-plan.json、judge
   subagent transcripts）。**绝不依赖 Run 1 的内存/session 状态**——
   Run 1 是否跑过、跑成什么样，只通过磁盘上的 plan 文件与 transcript
   间接可见。

## 项目上下文引导（必须，与 core 相同）
1. `cd ~/Documents/auto-polymarket-trader`（**所有 python 命令一律直接用 `.venv/bin/python` 单命令直调**——禁止 `source activate`、禁止把多条命令串成一条 exec 链）
2. 读取仓库根目录 `AGENTS.md`
3. 读取 `.agents/skills/run-polymarket-daily/references/evals.md`
4. 之后仅在本 Polymarket 项目任务内遵循上述项目规则

## 执行步骤（Run 2）

### Step C1 — 前置检查（确定性）
- 读取 `data/research-bench/judge-plan.json`（用 OpenClaw 的 `read` 工具，禁止 exec/jq）。
  plan 不存在，或 mtime 早于今天 21:00 北京时间（说明今晚 Run 1 没跑或没产出新 plan）→
  最终响应为字面 `NO_REPLY`，本 run 结束（不重试、不报错——Run 1 的失败由
  其自身状态汇总上报，本 run 零噪音）。

⚠️ NO_REPLY 严格化（2026-11-26 OpenClaw 升级回归实证）：NO_REPLY 必须是
**单独一行的唯一内容**——前后不得有任何备注、说明、括号、状态文字；
升级后解析不再容忍「NO_REPLY+附加文字」，任何附加字符都会使整条回复
被当作普通消息投递到频道（噪音根源）。无事可报就只回这七个字符。

- plan 存在且新鲜 → 继续。plan 的 `cases` 为空列表（prepare NOOP）→ 同样
  `NO_REPLY` 结束。

#### Spawn-receipt 判定（Issue #602，C1 强制子步骤）
在「plan 新鲜且 cases 非空」与进入 C2 之间，读取
`data/research-bench/judge-spawn-receipt.json`（用 OpenClaw 的 `read` 工具，
禁止 exec/jq）并判定：
- **receipt 存在且 `plan_sha256` 与当前 plan 一致且 `spawned_ok` 达
  `expected_spawn_count`** → 正常形态，继续 C2。
- **receipt 缺失或损坏（半写 JSON）且 plan mtime 距本 run 启动 < 10 分钟**
  → Run 1 仍在进行或刚落盘即延迟（429 重试可拖至 22:17+ 的实证形态）→
  视为 Run 1 进行中：**本 run 不告警、不 respawn**，输出状态汇总轻量
  标注「Run 1 延迟（receipt 未落盘）」后收尾（不 NO_REPLY——spawn 状态
  未知属应报形态，但只是一行说明，非告警级）。
- **receipt 缺失/损坏且 plan mtime 距本 run 启动 ≥ 10 分钟** → 真实
  「plan 新鲜但 Run 1 未完成自检落盘」形态（2026-11-30 额度事故形态）
  → **禁止静默 NO_REPLY**：输出状态汇总（含 `SPAWN-RECEIPT-MISSING`
  标记与 plan cases 数），**跳过 C2.5 respawn**（spawn 状态未知，补发
  会与可能仍在途的 Run 1 spawn 并发双倍消耗预算），只做只读 C2 采集
  报告 ok/missing，随后状态汇总收尾；留明晚 Run 1 自然重试。
- **receipt 存在但 `spawned_ok < expected_spawn_count`**（含
  plan_sha256 不一致的陈旧 receipt）→ Run 1 已显式记 mismatch（其状态
  汇总应已报 SPAWN-COUNT-MISMATCH）→ 继续走 C2 采集 + C2.5 respawn
  补发既有链路（respawn 适配器 #331 已有；陈旧 receipt 视同缺失但
  spawn 已发生且已收口，respawn 走正常预算），本 run 不重复告警形态、
  只在状态汇总中附 receipt 摘要（spawned_ok/expected）。
红线不变：receipt 只由 Run 1 写、本 run 只读；不改 spawn-即-收尾契约
（不等待、不轮询）；C1 其余出口的零噪音语义不变。

### Step C2 — 采集（确定性 CLI，Issue #226 方案 B 新增适配器）
- 单命令运行：
  .venv/bin/python scripts/collect_judge_transcripts.py --plan data/research-bench/judge-plan.json --output data/research-bench/judge-outputs-collected.json
- 适配器职责：扫描 `~/.openclaw/agents/polymarket-judge-{a,b}/sessions/` 下
  mtime ≥ plan 写入时间（plan mtime 本身，无放宽窗口）的 transcript，按 plan case_id 过滤、
  latest-wins 去重、抽取最终 assistant JSON、绑定 orchestrator-attested
  provenance（session_key/run_id/model，来自 transcript 元数据，非模型自报），
  写出 finalize `--inputs` schema。
- stdout 汇总 `COLLECT: ok=N missing=M`：ok=0 且 missing>0（judge 全没跑完）
  → 先走 C2.5 补发，补发窗口后重采集仍 ok=0 → 记入状态汇总，**跳过
  finalize**，本 run 以状态汇总收尾（case 留 pending，明晚自然重试）。
  missing 部分（如 12 缺 2）属正常——finalize 对缺失 judge 按 case 级
  retryable error 处理，继续。
- **exit ≠ 0（PLAN-MISSING 等）**：记入状态汇总，跳过 finalize，收尾。

### Step C2.5 — 缺失自动补发（Issue #331，确定性 CLI + 有界重试，强制）
- 触发条件：C2 stdout `missing > 0`。单命令运行：
  .venv/bin/python scripts/respawn_missing_judges.py --plan data/research-bench/judge-plan.json
- 适配器职责（全部确定性，LLM 不做任何判断）：复用 C2 同源核对逻辑算出
  missing 清单；按 respawn-journal（`data/research-bench/respawn-journal.jsonl`，
  追加式 JSONL、幂等去重）内单 (plan, case, judge) 已补发次数执行预算——
  不足 2 次者写入 `respawn-tasks.json`（含 plan 里原封不动的
  `spawn_task_text`，逐字节复用、禁止重新生成盲包）；超预算者 fail-closed
  写 journal（含 case_id、judge_id、重试次数、原因）并不再补发。
- stdout `RESPAWN: missing=N rejected=K emit=E exhausted=M`（Issue #363 起含
  rejected 计数；emit>0 时脚本另打印 `RELAY:` 提示行）：
  - `emit=0`（含 exhausted）→ 不 spawn，按 C2 出口规则继续（finalize 或收尾），
    exhausted 清单如实记入状态汇总。
  - `emit>0` → 用 OpenClaw 的 `read` 工具逐字读取 respawn-tasks.json，对每条
    任务以 `sessions_spawn` 补发（`agentId` 取条目的 agent_id、`mode:"run"`，
    task 正文 = 条目的 `spawn_task_text` **逐字复制，禁止拼装/摘要/截断/
    改写/重新生成**——与 Run 1 b2 契约同源；禁止 attachments 参数）。
  - 补发全部发出后，**逐条核对 sessions_spawn 均已成功发出**，随后单命令运行
    respawn CLI 的确认子命令（同一 --plan，另加 `--confirm-emitted`，幂等）：
    .venv/bin/python scripts/respawn_missing_judges.py --plan data/research-bench/judge-plan.json --confirm-emitted
    ——它按 respawn-tasks.json 逐条补写 `respawn-emitted` journal 事件，确认
    实际 spawn 已完成（区别于规划期写入的 `respawn-planned`）；重复运行
    不会重复计数。若某条 spawn 失败，不得运行确认子命令覆盖该条，如实
    记入状态汇总。
  - 确认完成后进入**有界等待**：等待约 15 分钟（例如单 exec `sleep 900`，
    该 exec **必须显式设置 timeout 预算 ≥960s（如 1000s）**，避免默认超时
    截断有界等待——与 #322 prompt 硬化先例一致；不等任何事件、不轮询
    sessions_yield。**⚠️ Issue #623 硬禁令（2026-12-02 实证）：该等待 exec
    必须前台同步执行——禁止 yieldMs、awaitResults、background、durable 等
    任何让渡/后台参数；cron isolated run 一旦让渡（yield）即被调度器视为
    run 可收尾，15 分钟等待会退化成 9.5 秒，后续重采集与 finalize 将被
    整体跳过**），随后**单命令重跑一次 C2 的
    collect CLI（同一命令、同一输出文件）**，再单命令重跑一次本步 respawn
    CLI——若仍 missing 且预算未尽，只允许再补发一轮、再等待一轮，此后无论
    结果如何照常进入 C3（总等待硬上限 45 分钟，超限立即停止等待进 C3）。
  - 补发/等待/重采集全部动作与计数记入状态汇总（EMIT/EXHAUSTED 行、
    两轮 COLLECT 对比）；补发的 judge transcript 进入重采集结果后，
    finalize / C4 审计自动覆盖，#260 审计口径不变。
- **respawn CLI exit ≠ 0（PLAN-MISSING）**：记入状态汇总，按 C2 出口规则收尾。
- 本步补发是本 run 唯一允许的 spawn（见 D4 例外）；首发 spawn 仍属 Run 1。

### Step C3 — finalize（确定性）
- 单命令运行：
  .venv/bin/python scripts/finalize_dual_judge.py --plan data/research-bench/judge-plan.json --inputs data/research-bench/judge-outputs-collected.json
- finalize 会同时写出 `data/research-bench/delivery-manifest.json`（Issue #226
  代码级投递闸门：每条授权投递字符串的 sha256 指纹清单；0600 权限，
  **编排器禁止写入/改写/删除该文件**——与 judge-cases-private.json 同级禁令，伪造/篡改
  manifest 即重大契约违规）。
- ⚠️ prepare 写出的 judge-cases-private.json（0600，含赛后上下文）**仅供
  finalize 消费**，编排层禁止读取、禁止引用、禁止将其内容传给任何频道。
- 复用 `trader.dual_judge` 权威：validate → adjudicate → silver/review 持久化
  → mark_case_completed（fail-closed）；per-case 错误 best-effort，不中止其余
  case。stdout 输出 delivery bundle（composer 渲染好的字符串）。
- **Delivery contract（Issue #98，强制）**：任何 Discord delivery 都只能基于
  validation/adjudication 后的 normalized fields；**禁止把两个 judge 的原始
  JSON / rationale 原文 / material_evidence_ids 数组 / blind packet / evidence
  dump / JSON code block 拼进任何 announce**（2026-09-15 事故实锤：run 最终
  投递了裸 judge JSON，#218 家族泄漏复发——本 run 的投递必须只来自 composer
  bundle 且逐条过闸）。
- **exit ≠ 0**：记入状态汇总，跳过投递（C4/C5），继续 C6 收尾。

### Step C3.5 — validation-rejected 自动补发（Issue #363，确定性 CLI，强制）
- 触发条件：C3 finalize stderr 出现任何 `CASE-ERROR: ...: validation/adjudication
  error(s): ...` 行（judge 输出校验硬拒——如 #318 unknown evidence ID、#195
  PACKET_RELAY_DIGEST_*；transcript 存在但内容被拒，C2.5 的 missing 判定
  覆盖不到这类）。无 CASE-ERROR validation 行 → 跳过本步，直接 C4。
- finalize 已把 judge 可归因的硬拒结构化落盘
  `data/research-bench/finalize-validation-errors.jsonl`（含 plan_sha256、
  case_id、judge_id；case 成功后写 resolved 标记）。本步单命令运行与 C2.5
  **同一个** planner（自动读取该 journal，与 missing 共用同一 bounded 预算、
  同一 respawn-journal）：
  .venv/bin/python scripts/respawn_missing_judges.py --plan data/research-bench/judge-plan.json
- stdout `RESPAWN: missing=N rejected=K emit=E exhausted=M`；emit>0 时脚本会
  打印 `RELAY:` 提示行。
  - `emit=0` → 不 spawn，照常进 C4；exhausted 清单如实记入状态汇总。
  - `emit>0` → 按 C2.5 同一契约逐字补发：`read` 工具读取 respawn-tasks.json，
    每条以 `sessions_spawn` 补发（task 正文 = 条目 `spawn_task_text` **逐字
    复制**，禁止拼装/摘要/截断/改写/重新生成；禁止 attachments）；随后运行
    `--confirm-emitted` 确认子命令（同 C2.5）；有界等待约 15 分钟（单 exec
    `sleep 900`，exec timeout 预算 ≥1000s，**同样受 #623 硬禁令约束：前台
    同步执行，禁止任何让渡/后台参数**）；然后**各重跑一次** C2 collect
    与 C3 finalize；**只允许一轮**，无论结果照常进 C4（与 C2.5 共享 45 分钟
    总等待硬上限，超限立即停止等待进 C4）。
- planner exit ≠ 0（PLAN-MISSING）：记入状态汇总，照常进 C4。

### Step C4 — Spawn 事后审计（Issue #195，finalize 后强制执行）
- 单命令运行：
  .venv/bin/python scripts/audit_judge_spawns.py --inputs data/research-bench/judge-outputs-collected.json
- 该脚本逐 judge 读取 OpenClaw session trajectory 日志，核验①session 存在且
  完整跑完②零频道投递③session_key 为隔离 subagent 形态。审计结果附在本 run
  状态汇总末尾一行（`SpawnAudit: N/N clean` 或违例摘要）；审计 FAIL 不阻断
  delivery，但必须如实上报，不得隐瞒。

### Step C5 — 投递闸门 + #evolve 投递（Issue #226 代码级投递闸门，最高优先级）
- finalize bundle 的一切对外消息（polymarket_aggregate / silver line /
  review line / error line）发送前**必须**逐条过闸：先把候选消息文本用
  `write` 工具写入 `data/research-bench/.gate-candidate.txt`，再单命令运行
  .venv/bin/python scripts/gate_delivery.py --manifest data/research-bench/delivery-manifest.json --message-file data/research-bench/.gate-candidate.txt
- exit 0（`ALLOW: ...`）才允许 `message send` 原文；exit 1（`DENY`）或
  exit 2（`GATE-ERROR`，含 manifest 缺失/损坏）一律**禁止发送**，把该条记入
  「✅ 执行状态汇总」（gate deny 不中止 run）；deny 后不得改写重试原文，
  只能丢弃——composer bundle 之外的任何内容在结构上不可能拿到 ALLOW。
- **逐条发送，禁止合并**：每条 authorized line 单独作为一条消息发送到
  #evolve（channel: discord, target: 1536535757907566652）；silver line
  不 @owner；合并文本不在 manifest 中必然 DENY。
- 候选文件每次写入即覆盖旧内容，发送完成后**用后删除**（内容置空）——删除方式（issue #368，强制）：单命令运行
  exec `truncate -s 0 data/research-bench/.gate-candidate.txt`
  （或 `: > 同一文件`）以 shell 截断置空。**禁止两种方式**：①禁止用 `write` 工具写空字符串/纯空白置空
  （OpenClaw write 工具会拒绝空内容参数，必然失败）；②禁止 exec `rm` 删除文件（review P3-3）。
  截断失败属自查类失败，只记入状态汇总，不中止 run。

### Step C6 — Human-review 介入通知（由 Run 1 迁入本 run）
- 检查 data/research-bench/review/ 目录与 finalize bundle：本次 run 新产生的
  human-review case，以及历史积压且尚未在 adjudication-state.json 标记
  completed 的 case。
- **通知的唯一合法来源 = finalize bundle 的 evolve_review_lines**（含 @owner
  头行与本次 run 的 review 行），逐条走 C5 闸门后发送到 #evolve
  （channel: discord, target: 1536535757907566652），大标题（🧑‍⚖️ 待人工裁决）
  不可省略。
- **禁止 LLM 手拼任何对外 review 通知**（review P2-2，强制）：历史积压 case
  （review/ 目录中未 completed 的旧 case）**不在 composer 渲染范围内，一律
  不得发送手拼摘要**——只能在状态汇总里列积压 case_id 清单提醒人工跟进；
  也不得为拼摘要去读 judges/ 落盘文件。若需积压通知上频道，正确路径是给
  finalize/composer 增加积压渲染+manifest 授权（另行立项，不在本 PR scope）。
- 通知只发 #evolve；消息必须 @ 用户（<@1124593678384631829>）。
- 通知失败不得中止 run、不取消投递，记入「✅ 执行状态汇总」。

### 收尾（步骤跳过矩阵，review P2-3，强制）
| 出口条件 | C3 finalize | C4 audit | C5 投递 | C6 通知 |
|---|---|---|---|---|
| C1 plan 陈旧/缺失/空 cases | 跳过 | 跳过 | 跳过 | 跳过，最终响应 NO_REPLY |
| C2 COLLECT ok=0（且 missing>0） | 先 C2.5；两轮补发+重采后仍 ok=0 → 跳过 | 跳过 | 跳过 | 跳过，状态汇总收尾 |
| C2 collect CLI exit≠0 | 跳过 | 跳过 | 跳过 | 跳过，状态汇总收尾 |
| C2.5 respawn emit=0（预算尽） | 照常（缺失按 retryable） | 执行（只读） | 照常 | 照常 |
| C3.5 validation-rejected emit=0（预算尽/无 rejected） | 已执行 | 执行（只读） | 照常 | 照常 |
| C3 finalize exit≠0 | — | 执行（只读） | 跳过 | 跳过，状态汇总收尾 |
| C4 audit FAIL | — | — | 照常（不阻断） | 照常 |
| C5 某条 DENY/GATE-ERROR | — | — | 丢弃该条，其余照常 | 照常 |
- 本 run 最终 announce 一条「✅ 执行状态汇总」投 #evolve：COLLECT ok/missing、
  finalize processed/Silver/review/errors、SpawnAudit 结果、gate deny 记录
  （如有）、pending 剩余。
- **状态汇总字段白名单（review2 P3-3，强制）**：状态汇总只允许上述固定字段
  ——计数、case_id 清单、gate deny 记录与 CLI stdout 摘要；**禁止任何 judge
  内容字段**（label/confidence/rationale/evidence/JSON 片段一律不得进入
  状态汇总）。
- **零噪音边界（严格）**：`NO_REPLY` 只允许两种情形——①C1 出口（plan
  陈旧/缺失/空 cases，属 Run 1 自身的失败域，其状态由 Run 1 上报）；②
  finalize 成功且 bundle `send_evolve=false` 且无任何 gate deny/PROBLEM。
  **以下情形必须发状态汇总、禁止 NO_REPLY**（防真故障被静默掩盖）：
  COLLECT ok=0 且 missing>0、出现任何 MISSING-DIR / PROBLEM / NO-JSON /
  NO-MODEL / NO-TRAJECTORY-KEY 行、finalize/audit CLI exit≠0、任何 gate
  DENY/GATE-ERROR。

## D4 防御性编排禁令（defense-in-depth，强制）
- **禁止 `python -c`**（任何内联 Python 代码执行）、**禁止 heredoc**
  （`<<EOF` / `cat <<` 拼脚本）、**禁止 `ls|grep` / shell glob 自行发现
  脚本或 case**、**禁止用 shell 重实现 collection/adjudication**。
- **禁止 jq 及任何 shell JSON 解析自查**：plan / collected / manifest 的结构
  正确性由各 CLI 的 exit code + stdout 背书；读取文件内容只能用 OpenClaw 的
  `read` 工具，禁止经 exec 间接读取或解析。
- **禁止串链 exec**：每条 exec 只运行**单个**命令（`;` / `&&` / `||` / `|`
  均禁止）。
- **exec 失败不得升级为 run error**：自查/解析类失败只记入状态汇总并继续；
  适配器 CLI 失败（collect/finalize/gate/audit exit ≠ 0）按各 Step 的出口
  规则跳过后续对应步骤，run 不升级 error、照常收尾。
- **禁止本 run spawn 任何 subagent / 等待任何事件**（`sessions_yield` /
  轮询均禁止）——唯一例外：C2.5（Issue #331 missing-transcript）与 C3.5
  （Issue #363 validation-rejected）按 respawn CLI 的 respawn-tasks.json
  逐字补发（同一 bounded 预算；C2.5 最多两轮 + C3.5 最多一轮，共享 45 分钟
  总等待硬上限），等待只允许单 exec `sleep`，禁止事件等待/轮询；本 run 的
  其余全部输入都是磁盘上的既成事实。
