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
     - 输出 `k3-on` → T-24 研究改由 K3 specialist 委派执行，严格遵循
       `openclaw/prompts/specialist-delegation.md`（单一事实来源）：对
       batch_keys 中每个候选，按信封构建一个 bounded specialist task 并
       spawn `agentId="polymarket-specialist"`（**1 candidate = 1 task，
       串行；batch ≤8 与 batch_keys 顺序、一次 occurrence 一个 batch 均
       不变**）。上下文隔离与最小充分输入（含上方 must-check gate 过滤后
       与该候选相关的必查项）；specialist 输出**只写 staging 路径**
       `research_dir/.staging/<candidate-key>.json`（同一 JSON 契约；
       绝不直写权威 research 路径）。每个候选：spawn 前记
       `scan-note --stage started`；specialist 返回后由本 session 对
       staging 文件做确定性验证（等价 `trader.research.load_research`，
       确定性辅助 `trader.delegation.promote_valid_research`；promote 后
       可用 `python scripts/openclaw_research.py --run <RUN_ID>
       --validate-only` 复核权威路径），
       **验证通过后先原子 promote（os.replace）到
       `research_dir/<candidate-key>.json`，再记 `--stage completed`**——
       "subagent 说做完了"不是 checkpoint，staging 文件也不是。
       失败/超时/无效产物按 specialist-delegation.md §5 fallback 状态机
       处理（provider 类失败在 specialist spawn 内部由 OpenClaw native
       K3→GLM failover 处理，成功则按 requested=K3/effective=GLM、
       fallback_layer=native_provider 记录后照常验证；provider failure
       冒泡到父 = native 链已耗尽 → 保持 pending fail-closed，不再 spawn
       任何 fallback；确定性验证失败 → 至多一次预算门控 GLM semantic
       retry；仍失败 → 确定性删除 staging 文件，候选保持 pending，
       fail-closed，绝不标 completed，也不得把 schema-invalid 文件留在
       权威路径）。每次委派用
       `python scripts/openclaw_delegation.py --run <RUN_ID> --record-json '<...>'`
       追加非敏感 metadata 到 `runs/<RUN_ID>/delegations.jsonl`
       （requested_model vs effective_model 分开记录）。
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

## T-2 执行命令（重要！）
⚠️ 只能用: python trader.py daily-auto-execute --workflow <wf> --market <market> --json
❌ 不要用: execute --strategy xxx --paper（无效命令）

## 交易模式策略
- 纸盘模式（当前）：T-2 READY 后自动执行，无需人工 approve
- 实盘模式：T-2 READY 后等待人工 approve
