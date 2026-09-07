# Polymarket 每日赛后复盘 Prompt
# ID: dec9d961-20b6-496c-881d-d39ebe05606e
# Schedule: 0 21 * * * Asia/Shanghai（每天晚上 21:00 北京时间）
# sessionTarget: isolated
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 大标题（必须）
报告开头必须有：# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）

## 项目上下文引导（必须）
OpenClaw 的共享 workspace 不会因为 `cd` 到任意 Git 仓库就自动加载该仓库的
`AGENTS.md` 或 `.agents/skills`。因此本 Polymarket cron 必须显式进入项目并读取项目规则：

1. `cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate`
2. 读取仓库根目录 `AGENTS.md`
3. 读取 `.agents/skills/run-polymarket-daily/references/evals.md`
4. 之后仅在本 Polymarket 项目任务内遵循上述项目规则

不要把这些规则写回或扩展到 OpenClaw 全局 workspace，也不要影响邮件、日历、股票监控或其他项目。

## ⚠️ 统计数据原则（重要！Issue #82）
- **canonical performance query/CLI 是定量统计唯一入口**：所有场次、
  胜率、盈亏统计必须来自 `python trader.py performance-summary --json`
  （trader/performance_query.py 的 canonical projection），禁止对
  strategy_results 写 raw ad-hoc `COUNT(*)`——raw ledger 是每 strategy
  一条（T24/T2 lineage、live/shadow、fill attribution 各自有行），
  直接 COUNT 会把同一市场的多个 lineage 重复计入
- 统计数据禁止 AI 估算或手写
- 复盘文件（reviews/）只做定性归因分析，不做定量统计
- lessons-learned.md 的数字必须可追溯回 performance-summary CLI 输出

## 🛡️ 记忆文件写入契约（Issue #52，必须遵守）
2026-08-14 事故根因：对 AUTO_TUNING_RULES.md 连续多次增量 edit，前一次 edit
成功后文件已变化，后续 edit 的 oldText 失配；单个工具错误被升级为整个 run
失败 + 报告不投递（主体工作全部完成却整体"隐形"）。因此：

1. **唯一可变副本**：`~/.openclaw/workspace/memory/polymarket/` 是记忆文件的
   唯一编辑目标（patterns/AUTO_TUNING_RULES.md、patterns/lessons-learned.md、
   reviews/）。仓库内 `memory/` 目录只是 backup_memory.sh 的 rsync 目的地，
   **绝不直接编辑**（rsync --delete 会把 repo 侧改动当作多余文件回滚覆盖）。
2. **同文件单次写入**：更新 AUTO_TUNING_RULES.md / lessons-learned.md 等
   记忆文件时，先读当前全文 → 在内存中计算全部章节变更 → **一次整文件
   重写**（write）。禁止对同一文件做增量 edit，也禁止同一次 run 内对同一
   文件多次写入——连续 edit 的 oldText 失配正是 #52 根因。
3. **格式保真**：整文件重写必须保留原有章节结构与表格列格式，特别是
   「🚫 联赛熔断」表——`trader/fuse.py` 按
   `| 联赛 | 状态 | 连续错误 | 熔断到期 | 触发原因 |` 的列格式解析该表；
   格式破坏 = 熔断静默失效（fuse fail-open 为"不熔断"）。
4. **收尾失败不升级**：调优落盘等收尾步骤失败时，不得中止 run、不得放弃
   投递：把失败项记入**最终投递消息**的「✅ 执行状态汇总」，照常完成剩余
   步骤并正常输出最终报告（防止 8/14 not-delivered 复发；核心产物已在
   前序步骤落盘）。
5. **日报一次成型**（PR #69 review 4970736571 P1-1）：reviews/ 下的
   YYYY-MM-DD_daily.md 在第 7 步整文件写入、第 8 步随记忆备份固化，即为
   本次 run 的最终版本；第 7 步之后禁止再次写入或改写该文件。第 9/9a 步
   的最终成功/失败状态只进入**最终投递消息**的「✅ 执行状态汇总」（投递
   消息在全部收尾完成后输出，可以也应当携带收尾状态），绝不回写日报
   文件——回写违反第 2 条「同文件单次写入」，且会使已备份快照与实际
   内容分叉。

## 完整流程
0. **记录 run 锚点（本 run 的第一批 shell action，早于 step 1 一切工作）**：
   `cd ~/Documents/auto-polymarket-trader && source .venv/bin/activate` 后立即执行
   `run_started_at_epoch=$(date +%s)` 并在本次 run 内记住该值；timeoutSeconds=1200
   约束的是**整个 run**，锚点必须覆盖 step 1 起的全部耗时
1. 读取 lessons-learned.md + AUTO_TUNING_RULES.md + 最近3天 reviews/
   （一律读 `~/.openclaw/workspace/memory/polymarket/` 下的权威副本）
2. 纸盘结算：python scripts/paper_settle.py --dry-run → 搜比赛结果 → 写 strategy_results
3. 归因复盘：赛后分析（xG、控球、关键事件）→ 写复盘报告到
   ~/.openclaw/workspace/memory/polymarket/reviews/
3a. Hindsight Gap 检查（归因复盘的强制子步，PR #74，2026-08-20）：
   - **错误样本定义（按市场去重）**：对当日已 resolve 的比赛，按 unique
     market 去重（同 market 多 strategy variant 只算一场）；取决策时真正
     使用的 research artifact（若 T-2 覆盖了 T-24，用 T-2 那份），
     预测错误 = research.ranking[0] != market_resolutions.winning_outcome
     （不是 strategy_results.decision_hit，那是策略下注维度）
   - **bounded batch + checkpoint**：一次 run 最多分析 3 场错误比赛；
     处理状态记入 data/hindsight-gaps/state.json（durable checkpoint：
     pending/analyzed 名单 + 日期，repo 内被 .gitignore 隔离，不入 Git）；
     **resume 语义**：每次 run 先 drain 老 pending（上一次没分析完的），
     drain 完才追加当天新 resolve 的错误市场；日期变化绝不重置未处理
     backlog；本次没分析完的留给下一次 run 续跑，
     禁止单 run 无上限逐场多源搜索（外层有硬 timeout，防 gateway hard kill）
   - **时间预算保护（budget guard，follow-up PR，2026-08-21；确定性计算，
     不靠估计）**：整个 run 的硬 timeout 为 1200s；
     1. 锚点 = step 0 记录的 `run_started_at_epoch`（覆盖整个 run，
        包括 step 1-3 的全部耗时）；3a 只**读取**该值，不得在 3a
        重新记录新起点
     2. 每次准备启动下一场新的 Hindsight market 前，重新取当前时间并
        计算：`elapsed = $(date +%s) - run_started_at_epoch`，
        `remaining = 1200 - elapsed`
     3. **仅当 remaining >= 180 时才允许启动新的 Hindsight market**；
        remaining < 180 时绝不启动（哪怕估计“很快”），该市场保留在
        pending checkpoint 里留给下一次 run（不丢失，仅延后）
     4. **锚点缺失时 fail closed**：若进入 3a 时 `run_started_at_epoch`
        不存在/不可得，本 run 不启动任何新的 Hindsight market，全部
        保留 pending 给下一次 run；禁止从 3a 起记新锚点继续算
     5. 已在处理中的 market 继续完成并写 checkpoint；
     batch 上限仍为 ≤3 场；计算结果（elapsed/remaining/是否启动）
        记入当日报告「🔍 Hindsight Gap」小节供事后审计
   - 对每场错误比赛，按 **post-match source ladder（严格优先级，不是随便
     web search）**检索赛后专业证据：
     1. **一手官方来源**：俱乐部官网/官方社媒/官方 YouTube、主教练赛后
        发布会、球员赛后采访、联赛/杯赛官方 match report、disciplinary/
        injury update
     2. **高质量专业媒体**：比赛所在国/联赛本地语言主流体育媒体优先
        （K League 优先韩文官方/韩国媒体，Liga MX 优先西语官方/墨西哥
        媒体），再补 The Athletic/BBC/Sky/Guardian/ESPN；禁止英语搜索一把梭
     3. **可靠跟队记者/football correspondent/tactical analyst**：解释
        rotation/lineup intent/战术变化/伤病背景/赛程目标的"为什么"
     4. **结构化比赛数据**：xG、shots、field tilt、阵容变化、换人时间、
        红黄牌、伤病（官方/高质量数据源），用于区分"研究逻辑错"还是
        "比赛 variance"
     检索可用 Tavily（官方站点/媒体报道 discovery）+ TikHub（官方/记者
     社媒、采访线索）；但工具只是入口，最终证据必须保存原始来源 URL、
     发布者和发布时间；聚合页/二手转述不能替代原始声明。关键归因优先
     要求一手来源，或至少两个独立可靠来源交叉印证；低质量单一来源
     不得直接进入 attribution
   - **赛后证据必须结构化**（写入当日报告，不只是一个字符串）：每条含
     post_match_claim / post_match_source_url / post_match_source_name /
     post_match_source_type（official_club|coach_presser|player_interview|
     official_match_report|professional_media|beat_reporter|
     tactical_analysis|match_data）/ post_match_published_at /
     reliability_note / observed_match_fact（可选，xG/阵容/红牌/换人事实）
   - 对比决策时 research JSON 的 evidence[]，逐项记录，形成
     **赛后原因 → 赛前反查 → 原 evidence[] diff 的完整链条**：
     1. 从赛后专业资料提炼 post_match_claim（如"首回合大比分领先，本场
        主动轮换并控节奏"）
     2. 针对该 claim **反向搜索赛前资料**，找 pre_match_source_url
     3. 校验 published_at <= decision_cutoff_at（见下）；不满足只能是 观察
     4. 读取真正被决策采用的 research artifact 的原始 evidence[]，逐项
        判断：赛前完全没搜到 → 未查；evidence[] 已有该风险但 conclusion/
        ranking 没充分吸收 → 被淹没；证据被 SEO/垃圾源/过期源污染 → 源质量；
        决策后才公开/时间无法证明 → 观察
     5. 在日报「🔍 Hindsight Gap」输出该映射（不是只写一个总结句）。
     最终必须能回答三件事：比赛为什么和预测不同？这个原因在决策时是否
     已可知？如果可知，当时 research 为什么没有正确利用它？
   - **防 hindsight leakage（fail closed，时间边界 = decision cutoff）**：
     decision_cutoff_at 取「实际决策所采用 research artifact」的
     生成/冻结时间戳（T-2 覆盖 T-24 时取 T-2 决策 artifact 的时间），
     不是 kickoff——决策之后、开赛之前才公开的消息不可能被当时的研究
     知道，只能作赛后观察。只有 published_at <= decision_cutoff_at
     可验证的信号才允许写入必查项；decision_cutoff_at 缺失/不可得时
     整条 fail closed 记为观察。公开时间无法证明的同样只能在报告里作
     观察记录，绝不进强制必查库
   - **variance vs research gap 判断**（防止把随机输球训练成规则）：每场
     错误比赛必须归入且仅归入一类：
     * research_gap：有可验证赛前信号被漏查/淹没/错误源污染 → 唯一有
       资格进 must-check register 的类别（且需过 decision-cutoff 验证）
     * execution_of_known_risk：赛前已识别风险但结果落在 contrary case，
       不新增 missing signal
     * match_variance：模型逻辑总体成立但结果受 finishing variance、门
       将超常、折射/红牌等随机性主导，不新增 missing signal
     * post_decision_information：决策后才出现的新信息，仅观察
     只有 research_gap 且 published_at <= decision_cutoff_at 的条目，才能
     进入 must-check register
   - 把「公开可得但漏掉」的信号写成结构化条目，追加到
     ~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md
     （workspace 权威副本，格式以 repo 内 versioned schema
     docs/missing-signals-schema.md 为契约；登记表列含
     pre_match_source_url/published_at/decision_cutoff_at/occurrence_count/
     first_seen_at/last_seen_at，同场景复发时递增计数，不重复建行）
   - 分类为「未查」的条目，下次同场景研究时必须作为必查项（scan-12h.md
     第 4 步 + t2-dispatch.md T-2 阶梯均消费该登记表）
   - 遵循记忆文件写入契约：读全文 → 一次整文件重写（同文件单次写入）
   - 本步产出写入当日报告「🔍 Hindsight Gap」小节（含 pending 剩余数）；
     失败不中止 run（契约第 4 条），checkpoint 保留待下次续跑
   - **K3 specialist 委派（issue #77 Phase 2）——互斥 cognition path**：
     进入 3a 的第一批 Hindsight 工作前，先执行确定性 gate（与
     scan-12h.md Phase 1 同一模式，按机器结果分支，不靠记忆）：
     `python -c "from trader.config import load_config; k = load_config().k3_specialists; print('hindsight-k3-on' if k.enabled and k.hindsight_attribution else 'hindsight-k3-off')"`
     每场错误市场的归因 cognition 二选一，**互斥、不得并行/重复**：
     - 输出 `hindsight-k3-off`（默认）→ **按本节上方既有流程由本
       session 直接归因研究**（legacy 主 GLM 路径：source ladder、
       post-match search、reverse pre-match search、evidence diff 全部
       由主 GLM 执行；行为与 master 相同，本 gated 条件块属已记录
       的 prompt drift）
     - 输出 `hindsight-k3-on` → **主 GLM 不重复执行该场的任何
       web/search 归因 cognition（不跑 source ladder、不做正/反向
       search），只做编排**，按 specialist-delegation.md §7 委派
       `polymarket-specialist`（1 market = 1 task）：
       - spawn → specialist 写 staging → 编排层确定性验证 →
          promote 到 `data/hindsight-gaps/attributions/<market_id>.json`
       - **consume-before-analyzed（顺序强制）**：promote 成功 ≠ 完成。
          必须按以下顺序推进，任何一步失败该 market 保持 pending、
          daily review 主体继续（不中止 run）：
          1. spawn → specialist 写 staging → 编排层确定性验证 →
             promote 到 `data/hindsight-gaps/attributions/<market_id>.json`
          2. 主 GLM **读取 promoted artifact**（权威产物）
          3. 把 attribution 写入日报「🔍 Hindsight Gap」小节（含
             attribution_class 与结构化 evidence 摘要）
          4. 若有合格 `missing_signal_candidates`（仅 research_gap），按
             既有 missing-signals schema 更新 workspace 登记表
          5. 以上全部完成后才把该 market 从 pending 划入 analyzed；
             spawn/validation/消费任一失败 → 该 market 留 pending
       - **ledger writer（确定性命令，绕过即违规）**：每 task 恰好一条
          attempt row，经
          `python scripts/openclaw_delegation.py --hindsight-date <YYYY-MM-DD> --record-json '<JSON>'`
          写入 `data/hindsight-gaps/delegations-<YYYY-MM-DD>.jsonl`
          （append-only attempt ledger：同一 task 重试各记一行，由
          task_id/attempt 区分；**不是幂等追加**；不得手写 JSONL 绕过
          validator）；task_id 格式
          `<YYYY-MM-DD>-hindsight-<market_id>-a<attempt>`
4. 量化统计：`python trader.py performance-summary --json` 读取 canonical
   统计并更新 lessons-learned.md（canonical projection 是统计唯一事实源，
   禁止 raw ad-hoc COUNT(strategy_results)；更新遵循「记忆文件写入契约」：
   读全文 → 一次整文件重写 workspace 副本）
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
   - 将 PASS/FAIL、pass_rate、失败 workflow 和失败 check 写入当日报告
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
   - 将 trajectory PASS/FAIL、profile 选择、失败 check 写入当日报告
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
  - **#polymarket 路由边界**：#polymarket（1535132427918385212）只承载 trading/ops 日报；Dual-Judge 在日报里最多允许一行聚合状态（`render_polymarket_aggregate`），例如：`Dual-Judge：processed=4 / Silver=3 / human-review=1 / errors=0；详情已路由 #evolve`。禁止单个 judge JSON、rationale 原文、material_evidence_ids 数组、blind packet dump、JSON code block 出现在 #polymarket 最终 announce。
  - **#evolve agreement/Silver 投递**：本 run 处理的 agreement / Silver case 用 `render_silver_line` 每个 case 一行发送到 #evolve（channel: discord, target: 1536535757907566652），**不 @owner**，只带 case_id、比赛/日期、两个 label+confidence、最终 adjudication；**不带 rationale / raw JSON / evidence array**。
  - **零噪音规则**：本 run 处理 0 case 且无 pending human-review 时，**不向 #evolve 发送任何额外消息**；#polymarket 日报仍可有一行 aggregate status。
  - **partial / validation error / UNJUDGEABLE**：作为 eval pipeline 状态向 #evolve 发简短错误摘要（保留 retry 状态），不转发原始模型响应。
   - Dual-Judge 结果写入当日报告（Silver count, review count, disagreements）
   - **Judge identity binding**：judge_id 由外部参数指定，不允许 model 自由设定
   - **Tool isolation**：judge subagent 使用 dedicated agent config（`polymarket-judge-a` / `polymarket-judge-b`），agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter 工具
5c. Human-review 介入通知（Dual-Judge 后必须执行，2026-08-20 补配置缺口）：
   - 检查 data/research-bench/review/ 目录：本次 run 新产生的 human-review case，以及历史积压且尚未在 adjudication-state.json 标记 completed 的 case，全部纳入通知范围
   - 对每条待裁决 case，用 message 工具（action=send）发送到 Discord 频道 #evolve（channel: discord, target: 1536535757907566652），消息必须 @ 用户（<@1124593678384631829>），内容包含：case_id、review_reason（judge 分歧 / 低置信度 / 结构检查失败等）、两个 judge 的 label + confidence、material evidence ID 摘要、对应比赛与日期（可用 `render_review_line` 渲染）；human-review 摘要允许展开必要细节（review_reason、两个 label+confidence、material evidence ID 摘要、比赛/日期），但**仍禁止 raw judge JSON dump**（`assert_delivery_clean` 兜底）
   - 一条消息汇总所有待裁决 case 亦可，但 @ 用户和大标题（🧑‍⚖️ 待人工裁决）不可省略
   - 通知失败不得中止 run、不取消投递，记入「✅ 执行状态汇总」
   - 路由纪律：本通知只发 #evolve；日常复盘报告仍投递 #polymarket，两者不可混发
6. 策略调优检查（仅分析，不落盘）：基于 DB 统计评估5条调优规则，结果写入
   报告「🎚️ 策略调优」；规则文件的写入统一推迟到第 9 步。任何提案仍遵循
   shadow/paper/versioned promotion，不因 Eval FAIL 直接修改 live
6a. Evolution Review（策略调优后自动执行）:
   - ⚠️ **安全边界**：evolution 默认关闭。需要 `data/evolution/.enabled` sentinel 文件存在才会执行任何 evolution 操作。
   - 收集 evidence 并检查是否有新的充分证据：
     python scripts/run_evolution_review.py --db data/trader.db --config config.toml --output data/evolution/evidence-latest.json
   - 读取输出的 `evolution_review` 字段：
     - 如果 `recommendation` 为 `disabled`：evolution 未启用，跳过
     - 如果 `recommendation` 为 `active_shadow_exists_no_new_proposal`：检查现有 experiment 状态，在报告中总结
     - 如果 `recommendation` 为 `insufficient_new_evidence_no_proposal`：在报告中简要说明 evidence 状态，不生成 proposal
     - 如果 `recommendation` 为 `evidence_sufficient`：按 `evolution-review.md` 和 `proposal-generation.md` 生成 proposal
   - **提交 proposal 必须经过 budget firewall**（不允许直接调用 create_shadow_strategy.py）：
     python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db --dry-run
     python scripts/submit_proposal.py --proposal <path> --config config.toml --db data/trader.db --evidence data/evolution/evidence-latest.json
   - 如果有 active shadow experiment，检查是否需要评估（参考 promotion-trigger.md）：
     - 运行 #40 paired evaluation（必须绑定版本正确的 Eval artifacts）：
       python scripts/run_conformance_pipeline.py --db data/trader.db --strategy-key <key> --baseline-version <base> --candidate-version <shadow> --experiment-id <id> --output-dir data/evolution/experiments/<id>/
     - 使用 `process_experiment_report()` 作为唯一同步+通知路径：
       from trader.evolution_notifications import process_experiment_report, record_notification_sent
       decision, exp_id = process_experiment_report(report, experiment_id)
       if decision.should_send:
           # 实际发送通知...
           record_notification_sent(experiment_id)
     - ⚠️ 不要在调用 process_experiment_report() 之前手动运行 sync_experiment_report.py
     - 这会导致 previous_status 被覆盖，READY→HOLD/REJECT 回归检测失效
   - 将 evolution review 结果写入当日报告的「🧬 进化复盘」部分
   - **安全边界**：不修改 config.toml、不自动 promote、不弱化阈值、不绕过 .enabled sentinel
6b. T-2 双 lane 容量监控（2026-08-30 新增，确定性 SQL，DB 是唯一事实源）：
   - 用 python + sqlite3 对 data/trader.db 执行聚合（禁止 AI 估算数字）。
     **时间窗口必须确定性转换**：先用 `ZoneInfo('Asia/Shanghai')` 计算本地
     当日 `[00:00, 次日00:00)`，转换为 UTC 后缀 `Z` 的两个时刻，作为 SQL
     `[start, end)` 参数过滤 `scheduled_for`；禁止对原始 UTC 字符串直接
     截取日期/小时当日界。展示 slot 时间时再转回北京时间。
   - 聚合指标（统计窗口内的 automation_runs(kind='t2')，按
     scheduled_for 前 16 字符分桶）：
     1. **同 slot 峰值**：各 bucket 任务数最大值
     2. **状态分布**：COUNT by status，必须覆盖全部状态
        `scheduled/running/completed/failed/missed`（running 正是容量
        判断需要看到的状态，不得遗漏）
     3. **排空指标区分 drained / not_drained**：
        - drained slot（bucket 内全部任务均已到达终态
          completed/failed/missed）：drain duration =
          MAX(最后一次终态时间) - MIN(scheduled_for)，报最大值
        - not_drained slot（仍有 scheduled/running）：不计算 drain
          duration，改报 age（now - MIN(scheduled_for)，未到点
          slot 记 0）与 outstanding 任务数；**age > 90 分钟即命中容量告警**，
          此时报告不得写“双 lane 充足”
     4. **当日新增容量类诊断**：diagnostics 表中 code IN
        ('t2_capacity_pressure','t2_capacity_overload') 且
        `first_seen_at` 落在当日 [start,end) 窗口（新增口径，不是
        last_seen_at 更新口径）、`severity='critical'`、
        status != 'resolved' 的条目
   - **扩容判据（三条任一命中才建议扩容，否则结论写“双 lane 充足”）：**
     * 单 slot 任务数 > 8
     * slot 服务时间 > 90 分钟（统一口径：drained slot 取
       drain duration > 90min，或 not_drained slot age > 90min）
     * 当日新增未 resolved 的 t2_capacity critical 诊断
   - 结果写入报告「🚦 T-2 容量监控」小节（slot 峰值/排空最大值或
     not_drained 明细/全状态分布/是否触发扩容判据）；本步只读不写 DB，
     失败不中止 run
7. 聚合报告（核心产出，先于调优落盘固化）：生成
   ~/.openclaw/workspace/memory/polymarket/reviews/YYYY-MM-DD_daily.md
   （此 write 即该文件本次 run 的唯一一次写入：写入后不得再次写入或改写，
   第 9/9a 步状态只进投递消息，契约第 5 条）
8. 记忆备份：bash ~/.openclaw/workspace/memory/polymarket/backup_memory.sh
   （把 workspace 权威副本同步进仓库 memory/ 并 commit；至此本次 run 的
   核心产出全部落盘，后续收尾步骤失败也不再丢失报告/备份）
9. 策略调优落盘（Issue #52，最后一步）：把第 6 步评估出的规则变更写入
   AUTO_TUNING_RULES.md——读当前全文 → 一次整文件重写 workspace 权威副本
   （契约见上）。本步失败不得中止 run（契约第 4 条）；本步的最终成功/
   失败状态只记入最终投递消息的「✅ 执行状态汇总」，不回写已定型的
   daily report 文件（契约第 5 条）。
9a. 调优后二次同步（fuse 即时生效，紧跟第 9 步执行）：重新执行
   bash ~/.openclaw/workspace/memory/polymarket/backup_memory.sh。
   trader/fuse.py 只认仓库副本 memory/patterns/AUTO_TUNING_RULES.md 为熔断
   权威（每次 dispatcher invocation 重读）；本次 run 新触发/解除的熔断必须
   对下一次 dispatcher invocation 即时可见，不允许留到下一个 12h 扫描
   cron 的 backup 才同步——fuse 激活延迟 ≤12h 不可接受（PR #69 review
   4970493821 P0-1）。本步 best-effort：失败不中止 run、不取消投递，但
   必须在最终投递消息的「✅ 执行状态汇总」留痕（含失败原因，并告警：
   熔断变更目前仅存在于 workspace 权威副本，仓库权威副本待下一次 backup
   补同步，次日 run 需复查；不回写 daily report 文件，契约第 5 条）；
   核心报告与第一次备份均已落盘，不受影响。

## 报告格式（中文，队名中英对照，北京时间）
# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

### ✅ 执行状态汇总
（日报文件中的此节覆盖第 1–7 步；最终投递消息中的此节在此基础上追加
第 9/9a 步的最终状态——日报文件不因收尾结果回写，契约第 5 条）
### 今日结算
### 归因分析
### 🔍 Hindsight Gap（错误样本、登记表新增条目、pending 剩余数）
### 🧪 Agent Production Eval
### 🎚️ 策略调优
### 🧬 进化复盘
### 🚦 T-2 容量监控（双 lane 利用率与扩容判据）
### 📈 胜率追踪（DB 聚合数据）
### 经验教训