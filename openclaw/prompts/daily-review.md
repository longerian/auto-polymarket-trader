# Polymarket 每日赛后复盘 Prompt
# ID: dea8dd12-f3de-46e5-98ac-8e140d9ecbae（2026-12-02 由 #618 修复重建，原 dec9d961 已禁用）
# Schedule: 0 21 * * * Asia/Shanghai（每天晚上 21:00 北京时间）
# sessionTarget: isolated
# Delivery: #polymarket (discord:1535132427918385212)
# Source of truth: 实际 cron message（此文件仅为灾备参考）

## 大标题（必须）
报告开头必须有：# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

## 时间要求
- 所有时间必须用北京时间（Asia/Shanghai）
- **单条 exec 超时预算**：整个 run 的 timeoutSeconds=1200 是总预算；
  任何单条 shell exec 的 timeoutSeconds 必须 ≤300s（硬约束，远小于 run 总预算 1200），
  长耗时段落（3a hindsight 多源检索、结算结果搜索等）必须拆分为
  多条短 exec 分段执行，禁止用一条长命令试图覆盖全部工作——
  9/22、9/23 已实测连续两晚因单工具卡满触发 cron 级超时（issue #322）

## 🚫 数据获取只经脚本入口（Issue #338，硬约束，取代 #322 旧例）
- **禁止 LLM 直接拼 shell 命令做数据获取**：禁止链式命令（`&&`、`|`、
  `;`、`||`、`$()`）、内联 `python -c`、python heredoc（`python - <<EOF`）、
  `for` 循环、写 /tmp 脚本再执行（9/27、9/28 连续两晚违规复发，
  2026-09-23 首次形态见 #322，本条为 issue #338 根治升级）。
- **一切批量读 runs/、DB 派生统计、T-2 容量检查、日报骨架、备份**
  只经 `python scripts/daily_review_pipeline.py --step ...`（详见下文
  步骤 4/6b/8/9a）；结算统计与 canonical 胜率统计也由该管线输出，
  LLM 只读取结构化 JSON 结果。
- 允许的 exec 白名单（仅限这些形态）：
  1. `python scripts/daily_review_pipeline.py ...`（含 --step 子步）
  2. `python scripts/paper_settle.py ...`（步骤 2 结算）
  3. `python scripts/run_evolution_review.py ...` / `submit_proposal.py` /
     `run_conformance_pipeline.py`（步骤 6a，原样调用）
  4. `python scripts/hindsight_envelope_facts.py --market-id <id>`（3a）
  5. `python scripts/openclaw_delegation.py ...`（3a ledger writer）
  6. `python trader.py performance-summary --json`（可选复核，与管线
     输出交叉验证）
  7. `python scripts/verify_daily_review_artifact.py`（步骤 9b）
  8. prompt 中明确写出的确定性单行 `python -c` gate 命令（如 3a 的
     K3 gate）可照常执行，但不得在其基础上临场扩展成多行/循环变体
- 读文件（read 工具）不受限；受限的是**用 shell 拼命令做数据处理**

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
   记忆文件时，先读当前全文 → 在内存中计算全部章节变更 → 一次写入完成。
   lesson-stats.md 必须用**增量编辑**（见下方写法契约，2026-12-05 起）；
   其余记忆文件仍可整文件写入，但**必须包含写前读到的全部原有章节内容**
   （内存中的新版本 = 原全文 + 本次变更，不是只写新增部分）——禁止对同一
   文件做多次写入，连续 edit 的 oldText 失配正是 #52 根因。
   **写后自检（对全部整文件写入同样强制）**：写完立刻重读，`##`/`###`
   标题集合不得比写前少，行数不得比写前少；不符 → 用写前内容恢复并
   如实上报（2026-11-16 教训：整文件重写丢了 48 行结构块，737800e）。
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
   本次 run 的最终版本；第 7 步之后禁止再次写入或改写该文件。第 9/9a/9b 步
   的最终成功/失败状态只进入**最终投递消息**的「✅ 执行状态汇总」（投递
   消息在全部收尾完成后输出，可以也应当携带收尾状态），绝不回写日报
   文件——回写违反第 2 条「同文件单次写入」，且会使已备份快照与实际
   内容分叉。

## 🧷 lessons-learned 统计分离契约（Issue #425，2026-10-16 起硬约束）
1. **每日统计一律写 `patterns/lesson-stats.md`**（workspace 权威副本
   `~/.openclaw/workspace/memory/polymarket/patterns/lesson-stats.md`）：最近
   更新行、累计统计表、分联赛要点、每日结算明细、近 3 日时间分布、
   三门目标差距，全部只写该文件，**不再写回 lessons-learned.md 的文件头
   或「📈 胜率追踪」区**。
   **写法契约（#492-baseline，2026-12-05 起硬约束，取代旧「整文件重写」）**：
   - **增量编辑，禁止整文件重写**：先读全文，再用文件编辑工具只改要改的
     部分——更新「最近更新：」行、在对应小节追加/更新带日期行、更新累计
     统计表的数字；文件头说明、已写下的历史结构块（「## 📈 胜率追踪」
     「## 🧾 钉住小节每日证据 feed」及其 ### 子节骨架）**原样保留**。
   - **写后自检（强制）**：写完立刻重读该文件，确认所有 `##`/`###` 标题
     与写前一致（一个不少）；行数不得比写前少。自检失败 → 用写前内容
     恢复该文件并如实上报失败，**绝不提交变薄的账本**。
   - 背景：2026-11-16 整文件重写只保留了摘要行，48 行结构块全丢，被
     auto-backup rsync 推上 master，CI 红 一个月（737800e / PR #638）。
     backup_memory.sh 已加 fail-closed 截断守门（PR #639），本契约在源头
     防患，三层冗余。
2. **lessons-learned.md 的 #2/#8/#12 小节对每日 run 冻结**：这三节被
   lineage sha256 钉住（scripts/backfill_lineage_citations.py BACKFILLS），
   每日带日期证据行一律记入 lesson-stats.md 的「🧾 钉住小节每日证据 feed」
   对应小节（#2/#8/#12），**绝不追加/改写 lessons-learned.md #2/#8/#12
   正文**——任何改动都会触发 CI lineage 漂移红（10-13、10-15 两次事故根因）。
   只有老板裁定的一次性 re-pin 流程才可改这三节。
3. lessons-learned.md 其余小节（#13/#14/#15、调优规则状态表等，未被钉住）
   照旧可每日更新；若本 run 无需改动 lessons-learned.md，则完全不重写该文件。

## 🧱 P0-A 交付隔离契约（Issue #142，2026-09-11 拆分）
本 cron 是 daily-review **core**：唯一职责是产出并投递当日复盘日报。
1. **禁止执行 eval sidecar 工作**：Continuous Eval、trace normalization
   （已于 #323 退役，脚本仅存手动溯源）、Dual-Judge、human-review 通知
   （原 Step 5/5a/5b/5c）全部属于
   daily-review-sidecar cron（21:30），本 run 不执行、不等待、不消费其结果。
2. **投递独立**：日报投递不依赖任何 eval/judge 状态。本 run 完成第 7/8 步
   （报告落盘+首次备份）后即具备投递资格；第 9/9a/9b 步失败也只记入投递消息
   的「✅ 执行状态汇总」（#52 契约第 4/5 条继续有效）。
3. **不可回写**：日报文件一次成型（第 7 步 LLM 定稿写入）；
   sidecar 也永远不得改写本 run 的日报。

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
   - **missing_signal_candidates 逐字段 schema（与 validator
     `trader/delegation.py` `_HINDSIGHT_BACKSEARCH_FIELDS` 逐字一致，
     字段名不得有任何同义变体）**：每个 candidate 必须且仅需包含
     以下字段：
     ```
     post_match_claim
     pre_match_source_url
     pre_match_published_at
     decision_cutoff_at
     evidence_diff_class
     original_evidence_ref
     ```
     禁止使用变体字段名（如 `linked_post_match_claim`、`claim`、
     `linked_claim`、`signal` 等）；字段名不同即为 schema 违规，
     验证器 fail closed 卡 staging。`post_match_claim` 的值必须
     与 post_match_evidence[].post_match_claim 中的某一条完全一致
     （链条闭合），且 pre_match_published_at <= decision_cutoff_at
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
     按下述确定性入口推进（#341：禁止 LLM 手拼路径/轮询/promote shell）：
       - **spawn 前 resolve（#341 沙盒逃生）**：spawn 前必须执行
         `python scripts/hindsight_staging_lifecycle.py resolve --market-id <id>`，
         把 stdout JSON 里的**仓库绝对路径** `staging_path` 逐字贴进委派信封
         `output_path`（禁止信封内出现 repo 相对 staging 路径——9/29 事故中
         相对路径被 specialist 沙盒解析到 workspace-polymarket-specialist，
         staging 滞留沙盒无法 promote）；specialist 写入后必须回读该绝对
         路径断言文件存在
       - **spawn 调用正确形态（#618 修复，2026-12-02）**：编排层 code-mode 的
         子代理 spawn API 是 `agents.run(promptString, {label})`——
         **第一个参数必须是非空字符串 prompt**（完整委派信封全文：
         结算事实 JSON 逐字 + staging 绝对路径 + research artifact 路径 +
         任务指令全部拼进这个字符串），第二个参数是可选 options 对象。
         禁止传 `{to, goal, context}`、`{prompt:...}` 包装对象或
         undefined——都会抛 TypeError: prompt must be a non-empty string
         （12/02 21:00 run 三连败根因）。
       - spawn → specialist 写 staging（绝对路径）→ 编排层确定性验证 →
         promote 到 `data/hindsight-gaps/attributions/<market_id>.json`
         （spawn 时只指定 agentId=polymarket-specialist，**不传显式
         model 参数**，见 #238：显式 model 会旁路 K3→GLM native
         fallback，配额耗尽即整链死亡）
       - **结算事实确定性注入（#333，禁止手写赛果）**：spawn 前必须执行
         `python scripts/hindsight_envelope_facts.py --market-id <id>`，
         把 stdout JSON **逐字**贴进委派信封（含 winning_outcome/
         resolved_at/source/score）；**任何非 0 退出码（exit 2 参数/DB 错误、
         exit 3 无结算行）→ 一律不 spawn、该 market 留 pending**；score 为
         可选字段（payload 无比分时省略，不属输出不完整）；**禁止 LLM
         手写任何 winning/赛果表述**——9/27 4016640「实际 home 胜」幻觉
         （真实 draw 2-2）即手写事故。stdout 同一 JSON 块还携带
         `input_refs`（#347）：`research_artifact` 为该市场决策实际采用的
         research artifact 仓库绝对路径（选取规则与 3a 错误样本定义同一：
         最新 researched_at，T-2 覆盖 T-24 取 T-2），须一并逐字贴入信封，
         specialist 按其消费契约做 evidence diff（见
         specialist-delegation.md §7 input_refs 段）；`input_refs` 为 null
         （带 input_refs_reason）时同样逐字贴入——fail closed 明示，
         禁止编造路径
       - **consume-before-analyzed（顺序强制）**：promote 成功 ≠ 完成。
          任何一步失败该 market 保持 pending、
          daily review 主体继续（不中止 run）：
          1. spawn（信封携 resolve 出的绝对 staging 路径 + #333 结算事实块）
             → **有界等待**：
             `python scripts/hindsight_staging_lifecycle.py check --market-id <id> --timeout 180`
             （单 market 等待子预算 ≤180s，单次 exec ≤300s 契约不变；2026-10-16 用户批准 120s→180s：specialist staging 多次在 120-240s 区间晚到）。
             **#341 逃生铁律：check 返回 pending（超时未现 staging，含
             specialist 已报成功但 staging 缺失的沙盒滞留情形）→ 立即
             bail-out**：向 ledger 写诚实 attempt row（status 非 success、
             error_class=sandbox_escape_or_timeout）、在日报「🔍 Hindsight
             Gap」小节如实记录该 market 仍 pending 及原因、继续跑后续步骤
             （4 及之后）；**禁止任何形式的无界等待/轮询烧满 1200s run
             预算**（9/29 21:00 run 即烧满超时并引发 22:00 重试
             CronSessionLifecycleClaimError 竞态）
          2. check 返回 staged →
             `python scripts/hindsight_staging_lifecycle.py promote --market-id <id>`
             原子 promote（exit 3 staging 缺失/exit 4 验证失败 → 该 market
             留 pending，同上 bail-out 语义）
          3. 主 GLM **读取 promoted artifact**（权威产物）
          4. 把 attribution 写入日报「🔍 Hindsight Gap」小节（含
             attribution_class 与结构化 evidence 摘要）
          5. 若有合格 `missing_signal_candidates`（仅 research_gap），按
             既有 missing-signals schema 更新 workspace 登记表
          6. 以上全部完成后才把该 market 从 pending 划入 analyzed；
             spawn/check/validation/消费任一失败 → 该 market 留 pending
       - **3a 收尾诊断（#341 promote 缺失检测，强制）**：3a 结束前执行
          `python scripts/hindsight_staging_lifecycle.py diagnose`，把
          stdout JSON 的 `sandbox_stranded_total`（沙盒滞留 staging）与
          `repo_staged_unpromoted`（仓库 staging 未 promote）摘要写入
          日报「📌 遗留观察」；只记录不处置（消费/重跑由人决定），
          gateway 侧 CronSessionLifecycleClaimError 重试竞态在 #341
          登记为观察项，仓库侧不修
       - **ledger writer（确定性命令，绕过即违规）**：每 task 恰好一条
          attempt row，经
          `python scripts/openclaw_delegation.py --hindsight-date <YYYY-MM-DD> --record-json '<JSON>'`
          写入 `data/hindsight-gaps/delegations-<YYYY-MM-DD>.jsonl`
          （append-only attempt ledger：同一 task 重试各记一行，由
          task_id/attempt 区分；**不是幂等追加**；不得手写 JSONL 绕过
          validator）；task_id 格式
          `<YYYY-MM-DD>-hindsight-<market_id>-a<attempt>`
4. 量化统计 + 确定性骨架（Issue #338，单一脚本入口）：
   `python scripts/daily_review_pipeline.py --date YYYY-MM-DD`
   （可选 `--out <path>.json` 落盘结构化结果）。该管线一次性产出：
   - 今日结算窗口统计（北京时间当日 [00:00,24:00) 新 resolved 行）
   - canonical 累计统计（performance_query SCOPE_FINAL 投影，#82 口径）
   - T-2 双 lane 容量检查结果（原 6b，含扩容判据 verdict）
   - 市场热门基准对照行（reporting_baseline，含真实覆盖率）
   - hindsight pending 清单（只读）
   - 日报骨架 ~/.openclaw/workspace/memory/polymarket/reviews/
     YYYY-MM-DD_daily.md（workspace 权威副本，统计段已确定性填好，
     含 `<!-- LLM:FILL:... -->` 占位标记；幂等：已存在则跳过，
     除非 --force）
   LLM 职责：读取 JSON/骨架 → 填充占位段（归因/调优/进化/经验教训）
   → 按「记忆文件写入契约」落盘最终日报。**退出码非 0 时不自行用
   shell 重算数据**，改按 fail-closed 处理并在执行状态汇总报错；
   也不得绕开骨架手拼统计表。
   lessons-learned.md 更新遵循「记忆文件写入契约」：读全文 → 一次整
   文件重写 workspace 副本（canonical projection 仍是统计唯一事实源，
   禁止 raw ad-hoc COUNT(strategy_results)）

4a. 新经验注册（Issue #215 P1-A，机器注册入口）：当本次复盘形成
   **新的观察性经验**（可被统计验证的假设，如“某条件下平局率偏高”、
   “某概率区间校准偏移”）时，除更新 lessons-learned.md（仅人类记忆视图）
   外，**必须同时提交 structured RAW candidate**：
   1. 把候选假设写成 JSON 文件（Pydantic schema 见
      trader/lessons/candidates.py 的 LessonCandidate：statement /
      lesson_type / hypothesis（population/metric/comparator/direction/
      min_effect 等 frozen 字段）/ discovery（source+cutoff，必要时
      discovery_window）/ origin="daily-review"），存到
      data/lesson-candidates/YYYY-MM-DD-<slug>.json
   2. 运行唯一机器注册入口：
      `python trader.py lessons register --file data/lesson-candidates/<file>.json`
   3. 注册器会 deterministic 校验 schema 与 spec 契约、自动分配 lesson_id、
      fingerprint 去重、append lesson_created 事件（support_status=raw）；
      后续由 evolution run 的 lesson lifecycle sidecar 自动 validate。
   4. AI **只能生成 candidate payload，绝不直接写 lesson-events.jsonl**；
      lessons-learned.md 不再是机器入口。register 失败（schema/dedup
      拒绝）不中止 run：记入最终投递消息「✅ 执行状态汇总」即可
5. （已物理拆分，Issue #142 P0-A）Continuous Eval / Trace Normalization /
   Dual-Judge / Human-review 通知已全部迁移到独立 cron
   **daily-review-sidecar**（每日 21:30，独立 session、独立失败域，
   prompt: prompts/daily-review-sidecar.md）。本 core run **禁止执行任何
   eval / judge / trace 相关工作**，也不得读取其运行状态来决定本 run 的
   行为；eval 侧的任何失败/延迟在结构上无法取消本 run 的日报投递
   （物理隔离取代“非致命契约”的措辞依赖）。日报不再包含
   「🧪 Agent Production Eval」小节；Dual-Judge 聚合状态行由 sidecar
   自行投递 #evolve，不进入 #polymarket 日报。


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
6b. T-2 双 lane 容量监控（Issue #338 起由确定性管线承担，LLM 只解读）：
   - 已由步骤 4 的 `daily_review_pipeline.py` 一并产出（`t2_capacity`
     字段）：窗口确定性转换（ZoneInfo Asia/Shanghai → UTC Z）、
     slot 分桶（scheduled_for 前 16 字符）、全五状态分布
     （scheduled/running/completed/failed/missed）、drained/not_drained
     区分（drain duration 或 age+outstanding）、当日新增未 resolved 的
     t2_capacity critical 诊断、三条扩容判据（slot 峰值>8 /
     服务时间>90min / 新增 critical 诊断）与 verdict
     （lanes_sufficient / suggest_scale_up）
   - 也可单独重跑：`python scripts/daily_review_pipeline.py --date
     YYYY-MM-DD --step t2-capacity`（只读、不写报告）
   - LLM 职责：把 verdict 与命中判据写入报告「🚦 T-2 容量监控」小节
     （骨架已预填确定性摘要）；age > 90 分钟命中时报告不得写“双 lane
     充足”。本步失败不中止 run，在执行状态汇总报错

7. 聚合报告（核心产出，先于调优落盘固化）：以步骤 4 管线生成的骨架为
   基底，填充全部 `<!-- LLM:FILL:... -->` 占位段后，一次整文件写入
   ~/.openclaw/workspace/memory/polymarket/reviews/YYYY-MM-DD_daily.md
   （LLM 定稿写入后不得再改写该文件：定稿落盘后第 9/9a/9b 步状态只进投递消息，
   契约第 5 条；骨架里的统计段保持原样，
   禁止 LLM 重算/改写数字）
8. 记忆备份（Issue #338 起经脚本入口）：
   `python scripts/daily_review_pipeline.py --step backup`
   （内部执行 backup_memory.sh：把 workspace 权威副本同步进仓库 memory/
   并 commit；至此本次 run 的核心产出全部落盘，后续收尾步骤失败也不再
   丢失报告/备份）。以脚本退出码为准：0 → OK；非 0（含 5 BACKUP_ERROR，
   脚本缺失/失败/超时）→ 记入「✅ 执行状态汇总」，不中止 run
9. 策略调优落盘（Issue #52，最后一步）：把第 6 步评估出的规则变更写入
   AUTO_TUNING_RULES.md——读当前全文 → 一次整文件重写 workspace 权威副本
   （契约见上）。本步失败不得中止 run（契约第 4 条）；本步的最终成功/
   失败状态只记入最终投递消息的「✅ 执行状态汇总」，不回写已定型的
   daily report 文件（契约第 5 条）。
9a. 调优后二次同步（fuse 即时生效，紧跟第 9 步执行）：重新执行
   `python scripts/daily_review_pipeline.py --step backup`（与第 8 步同一
   脚本入口，内部即 backup_memory.sh）。
   trader/fuse.py 只认仓库副本 memory/patterns/AUTO_TUNING_RULES.md 为熔断
   权威（每次 dispatcher invocation 重读）；本次 run 新触发/解除的熔断必须
   对下一次 dispatcher invocation 即时可见，不允许留到下一个 12h 扫描
   cron 的 backup 才同步——fuse 激活延迟 ≤12h 不可接受（PR #69 review
   4970493821 P0-1）。本步 best-effort：失败不中止 run、不取消投递，但
   必须在最终投递消息的「✅ 执行状态汇总」留痕（含失败原因，并告警：
   熔断变更目前仅存在于 workspace 权威副本，仓库权威副本待下一次 backup
   补同步，次日 run 需复查；不回写 daily report 文件，契约第 5 条）；
   核心报告与第一次备份均已落盘，不受影响。
9b. 日报产物确定性自检（Issue #297，最后一步，紧跟 9a）：执行
   `python scripts/verify_daily_review_artifact.py`（默认检查今天北京时间
   的 reviews/YYYY-MM-DD_daily.md；纯确定性、零 LLM、零网络）。
   **以工具退出码为准**：退出码 0 → 在最终投递消息的「✅ 执行状态汇总」
   记「日报自检 OK」；非 0（MISSING/INVALID/INPUT_ERROR）→ 在「✅ 执行状态汇总」
   显式标注「⚠️ 日报自检失败：<status/problem>」。沿用 #52 契约第 4 条
   「收尾失败不升级」：不中止 run、不放弃投递、不重写日报文件（契约第 5 条）；
   23:05 的 daily-review-watchdog cron 会在 run 外做独立告警。

## 报告格式（中文，队名中英对照，北京时间）
# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

### ✅ 执行状态汇总
（日报文件中的此节覆盖第 1–7 步；最终投递消息中的此节在此基础上追加
第 9/9a/9b 步的最终状态——日报文件不因收尾结果回写，契约第 5 条）
### 今日结算
### 归因分析
### 🔍 Hindsight Gap（错误样本、登记表新增条目、pending 剩余数）
### 🎚️ 策略调优
### 🧬 进化复盘
### 🚦 T-2 容量监控（双 lane 利用率与扩容判据）
### 📈 胜率追踪（DB 聚合数据，末尾必附对照行：
「本期命中率 X% vs 市场热门基准 Y% vs 超额 Zpp（热门=结算时点市场概率最高 outcome）」；
对照行由步骤 4 管线产出（`baseline.control_line`，reporting_baseline 口径），
LLM 直接引用，不重算；市场价格不完整时保留管线附带的覆盖率标注）
### 经验教训