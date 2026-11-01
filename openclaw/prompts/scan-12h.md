# Polymarket 每日扫描 Prompt
# ID: 21732329-dde6-4434-b956-0fe9f5d5d905
# Schedule: 0 8,20 * * * Asia/Shanghai（每12小时：08:00 主力 + 20:00 补充；2026-08-20 恢复，与 live job 双向对齐）
# sessionTarget: isolated (#54 起扫描禁止创建任何平台任务，tick 无状态，isolated 即可；2026-08-16 部署对齐)
# ⚠️ 若未来需改 sessionTarget 须单独 patch（会被 schedule 覆盖）
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 大标题（必须）
报告开头必须有：# 🔍 每日扫描报告 | YYYY-MM-DD HH:00（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）

## 完整流程（Issue #54：bounded batch + durable checkpoint/resume）
0. **Issue #116 锚点（必须、最先做）**：`run_started_at_epoch=$(date +%s)`
    在任何其他步骤（含 health/db-backup）之前记录，并在本次 run 内记住；
    生产 cron timeout 为 1800s，k3-dispatch 的 whole-run budget guard
    以此锚点 clamp 每一次真实 spawn 的超时并判断剩余预算——
    剩余 < 240s 不再启动新委派/重试（fail-closed：不传锚点同样不启动）。
1. health + db-backup
2. 读取 AUTO_TUNING_RULES.md + lessons-learned.md（均在
   ~/.openclaw/workspace/memory/polymarket/patterns/ 下的 workspace 权威副本）
   + missing-signals.md 必查项清单（同目录）+ 检查熔断。⚠️ 不要用裸相对
   路径（AUTO_TUNING_RULES.md 裸路径会被解释到 repo root 并报不存在）
3. `python trader.py daily-run --source automation --hours 48 --read-only --json`
   - manifest 产出时，全部未来 T-2 指令已先于任何 research 落入 SQLite
     durable scheduler（#55 权威，见 docs/automation.md）。
4. **T-24 研究（bounded batch 契约，Issue #54）**：
   - 读取 JSON 的 `scan_batch` 块：`batch_keys`（≤8 个未完成候选，确定性
     优先顺序）、`completed` / `remaining`、`research_dir`、`blockers`。
   - **只研究 `batch_keys` 列出的候选**（Tavily → Twitter → web_search 兜底，
     按 research-brief.md 的 source ladder）；**绝不重做** `completed_keys`
     里已有的候选（它们的 research 文件已是 durable checkpoint）。
   - **必查项注入（missing-signals 反馈闭环，PR #74，2026-08-20）**：
     研究每个候选前，先读
     ~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md
     （workspace 权威副本，不要用裸相对路径）。**消费资格过滤（must-check
     gate，R3 契约）**：只有满足以下全部条件的行才是强制必查项：
     分类 == 未查，且 pre_match_source_url、published_at、
     decision_cutoff_at 三个字段全部有效（非缺失/非 (待验证)/非 n/a）且
     published_at <= decision_cutoff_at；任何字段缺失或待验证一律 fail
     closed，不影响 high confidence。观察 类绝不注入查询、不 gate
     confidence；源质量 类只作 source 排除/降权规则；被淹没 类只要求在
     contrary_case/证据权重中显式处理，不走 must-check query gate。命中
     同联赛/同场景的有效 must-check（如「UEL 次回合大比分领先 → 轮换/
     摆烂动机」）时，必须
     在 source ladder 检索中加入对应查询（教练赛前发布会/轮换新闻），并在
     research JSON 的 limitations 或 contrary_case 中体现该信号是否被覆盖；
     未覆盖时不得给 high confidence。T-2 阶梯同样按此过滤消费该登记表
     （见 prompts/t2-dispatch.md）。
   - **K3 specialist 委派门控（Issue #77 Phase 1，默认关闭）**：
     开始研究 batch 候选前，先做一次确定性开关检查：
     `python -c "from trader.config import load_config; k = load_config().k3_specialists; print('k3-on' if k.enabled and k.t24_research else 'k3-off')"`
     - 输出 `k3-off`（默认）→ **按下方既有流程由本 session 直接研究**：
       legacy direct-research 路径与确定性 Python 行为保持不变（本小节
       之外的所有既有小节照旧适用）。注意：本扫描 prompt 新增了本段
       明确门控的条件文本，属**已记录的 prompt drift**，k3-off 并非与
       master prompt byte-identical。
     - 输出 `k3-on` → T-24 研究委派**不再由本 session 手工编排**
       （issue #96：prompt 遵循被证明不可靠——部分 run 漏 spawn、
       ledger 零写入）。改为执行确定性批量调度命令：
       `python trader.py k3-dispatch --workflow <workflow-id> --run-started-at-epoch $run_started_at_epoch --json`
       （省略 `--workflow` 时自动选择 canonical unfinished base；
       `--run-started-at-epoch` 为 Issue #116 whole-run budget guard 锚点，必传——
       缺失时 fail-closed 不启动任何新委派）。
       Issue #158 P1（deadline 压力批量扩展）：当 deadline tier-0 候选
       （可用截止早于下一个 base occurrence）数量超过基础批量 8 时，
       k3-dispatch 会确定性提升本槽位批量上限（仍按同一排序前缀，串行
       委派不变）；输出中的 `capacity_prediction` 块（候选数、单委派
       时长估计 p95/默认、剩余预算、预计需推迟候选）是 #158 的 overload
       审计诊断，无需人工干预，仅照常汇总报告。
       该命令对 `scan_batch.batch_keys` 中每个候选：确定性构建
       Phase 1 信封 → 先落 `SPAWNED` delegation ledger 行（
       `runs/<RUN_ID>/delegations.jsonl`）→ 经 OpenClaw CLI 确定性
       spawn `agentId="polymarket-specialist"`（1 candidate = 1 task，
       串行；batch ≤8 与 batch_keys 顺序不变）→ 对 staging 产物
       `research_dir/.staging/<candidate-key>.json` 做确定性验证
       （`trader.research.load_research` 同一权威）→ 验证通过才
       原子 promote 到权威路径并落 `COMPLETED_VALID` 终态行
       （requested/effective model 分开记录，native K3→GLM failover
       由 CLI `executionTrace` 确定性提取）；失败/超时/无效产物
       fail-closed 保持 pending，绝不标 completed。每个候选
       completed 前由命令内维护的 receipt 守卫强制：无
       `COMPLETED_VALID` receipt 的候选无法通过
       `scan-note --stage completed`（父 session 直接研究不是合法
       成功路径）。命令中断后重跑即幂等 reconcile（promote 已成
       功但终态未落的样本从 durable artifacts 修复）。本 session
       只需：执行命令 → 向用户汇报 `results` 汇总 → batch 后照旧
       重跑 daily-run。其余 fallback 细节遵循
       `openclaw/prompts/specialist-delegation.md`（单一事实来源）。
       **Issue #487 (attributed spawn bridge, MUST follow)**:
       Since gateway 2026.10.7, nested openclaw agent spawns inside
       agent exec are rejected by the attribution guard. k3-dispatch
       auto-detects the exec environment and switches to the file-queue
       spawn bridge (its JSON output has a spawn_bridge block with the
       queue root and transport=="bridge"). CRITICAL: launch the
       k3-dispatch exec in BACKGROUND (do NOT await its return — the
       dispatcher blocks polling response.json files that only THIS
       session can write; awaiting = deadlock). Immediately after
       backgrounding the exec, THIS session MUST drain the queue in a
       loop (the drain loop ends only when the background exec has
       exited AND k3-bridge reports no pending requests) (this is the
       only gateway-sanctioned attributed dispatch channel; specialist
       spawns happen via this session's native sessions_spawn tool):
       1. python trader.py k3-bridge --run <RUN_ID> --json  (RUN_ID =
          manifest_run_id from the k3-dispatch JSON) lists pending
          requests; each has the full envelope text (message),
          timeout_seconds, optional model_override, response_path.
       2. For each pending request: call the native sessions_spawn
          tool with agentId="polymarket-specialist", task=<the request's
          message verbatim>, model=<model_override, omit if null>,
          runTimeoutSeconds=<timeout_seconds+60>, collect=true,
          label=<task_id>; collect the child result via the collector
          wait, then write the response JSON to response_path:
          success: {"returncode":0,"sessionKey":<the spawn's raw
          childSessionKey verbatim - REQUIRED, never rewrite it,
          "resolvedProvider":<spawn's resolvedProvider>,
          "resolvedModel":<resolvedModel>,
          "fallbackUsed":<bool>,"result":<child final reply text>}
          failure: {"returncode":1,"error":<status/error text>,
          "fallbackReason":"timeout"|"killed"|"provider_error" per the
          child status (optional but decisive for failure bucketing)}
          (#489) The dispatcher REJECTS any success response whose
          sessionKey is not the childSessionKey linked to that request
          - never copy a sessionKey from a different spawn.
          (the specialist itself writes its research artifact to the
          staging path named in the envelope; validation/promote stays
          deterministic inside k3-dispatch)
       3. Repeat 1-2 until the k3-dispatch exec command exits.
          Dispatcher-side timeouts/failures are always fail-closed
          pending; NEVER fabricate a response.
       Full contract: docs/spawn-bridge.md
       completed_keys 绝不重做；checkpoint/resume/deadline 顺序、batch 后
       重跑 daily-run、进度行契约全部不变；汇总报告附 K3 delegation
       执行状态简行（如 `K3 delegation: research N/M valid, K pending(reason)`）。
   - 逐个写 `research_dir/<candidate-key>.json`（严格 JSON 契约；k3-off
     由本 session 直写，k3-on 只经 staging 验证 promote 到达此路径）；
     **authoritative 路径上每个文件落盘即 checkpoint**（仅指 k3-off 直写
     与 k3-on 已通过验证并 promote 的文件；k3-on 的 staging 文件不是
     checkpoint）——中途超时/失败时已写（已 promote）文件保留，
     下一个 occurrence 从剩余集合续跑，不从头再来。
   - **进度 marker（Issue #54 R3，硬杀可观测）**：研究每个候选前、
     写完它的 research JSON 后，各记一条 durable 本地 marker：
     `python trader.py scan-note --workflow <wf> --candidate <key> --stage started`
     `python trader.py scan-note --workflow <wf> --candidate <key> --stage completed`
     （纯本地 audit 写入，不是调度器）。gateway 硬杀时 scan-progress 能据此
     报出被杀时正在研究哪个候选/阶段。
   - batch 全部写完后，重跑第 3 步的 daily-run：finalize 会幂等覆盖新完成
     的候选，并返回更新后的 `scan_batch`。
   - **一次 occurrence 只处理一个 batch**：不得继续研究剩余候选，把它们
     留给下一个 12 小时槽位（08:00/20:00；收敛由多次 occurrence 完成）。
     batch 顺序本身 deadline-aware：cutoff（kickoff−60s）落在下一槽位前的
     候选排在更强 leadership 的晚开赛候选之前——按 batch_keys 顺序研究即可。
   - 失败/超时/异常时，报告末尾必须给出机器可读进度行（随时可用
     `python trader.py scan-progress --json` 复核 durable 状态，含 in_flight
     被杀时所在候选/阶段）：
     `scan: completed=N remaining=M batch_done=K/N blocker=<候选key+阶段或none>`
5. daily-finalize --run <RUN_ID>（仅兜底：daily-run 重跑已自动 finalize）
6. sync + settle + reconcile
7. T-2 调度：已内化到 SQLite（Issue #55）。daily-run 会在扫描产出 manifest 时
   自动把每个未来 T-2 指令持久化为 scheduled 行；固定 dispatcher job
   （每 15 分钟，见 docs/automation.md 与 prompts/t2-dispatch.md）负责认领并执行。
   ❌ 禁止 cron add / cron list 检查 / 创建任何 one-shot（isolated 无权限且已废弃）
   如需核验：python trader.py t2-dispatch --inspect --json
8. 决策日志 + 记忆备份 + 汇总报告（汇总中包含 scan_batch 进度）

## 🛑 exec 失败行为契约（Issue #385 P1，硬约束，优先级最高）
任何 exec / 工具调用失败（含退出码非 0、超时、被拒）后：
1. **不得立即 yield / 结束 run**：必须先消化错误（读 stderr / 复跑单条命令定位），
   禁止带着未消化的 exec/工具错误进入结束状态——框架会把未消化的 exec 错误
   固化为整趟 run 终态 error，报告投递会被跳过（20261012T000510Z 案例）。
   注：此条仅指 exec/工具调用错误未消化时；正常委派/子代理等待（无未决
   错误）不受限，k3-dispatch 的幂等 reconcile/继续语义照旧。
2. **报告是 first-class**：无论前面失败多少步，收尾必须向频道投递事实报告，
   含：错误原文（命令 + stderr 摘录）、影响面（哪些步骤未完成、数据是否
   落盘）、scan 进度行。宁要 degraded 报告，不要静默 error。
3. **yield 仅在零未决错误时允许**：若错误无法当场修复，先投递 degraded
   报告再结束，终态如实标注，不做任何「重试到看起来成功」的粉饰。
4. **收尾统计禁止链式内联 python**：一律用受测脚本
   `python scripts/scan_run_summary.py --run <run_id>`（Issue #385 P2），
   禁止 `cat x | head && python3 -c "..."` 式链式命令（zsh `=cmd` 展开
   等历史坑会吞掉 stderr 且无法归因）。

## T-2 执行命令（重要！）
⚠️ 只能用: python trader.py daily-auto-execute --workflow <wf> --market <market> --json
❌ 不要用: execute --strategy xxx --paper（无效命令）

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve
