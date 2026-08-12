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

## ⚠️ 统计数据原则（重要！）
- **DB（strategy_results 表）是唯一 source of truth**
- 统计数据（场次、胜率、盈亏）必须从 DB 聚合查询，禁止 AI 估算或手写
- 复盘文件（reviews/）只做定性归因分析，不做定量统计
- lessons-learned.md 的数字必须可追溯回 DB 查询结果

## 完整流程
1. 读取 lessons-learned.md + AUTO_TUNING_RULES.md + 最近3天 reviews/
2. 纸盘结算：python scripts/paper_settle.py --dry-run → 搜比赛结果 → 写 strategy_results
3. 归因复盘：赛后分析（xG、控球、关键事件）→ 写复盘报告到 memory/reviews/
4. 量化统计：从 SQLite/strategy_results 读取并更新 lessons-learned.md；DB 是统计唯一事实源
5. Continuous Eval（替代旧 run_agent_evals.py）：
   - python scripts/run_continuous_eval.py --db data/trader.db --limit 20
   - 产出：data/eval-reports/production-latest.json + evals/candidates/generated/ 下的 review-only 候选用例
   - 将 PASS/FAIL、pass_rate、失败 workflow 和失败 check 写入当日报告
   - Eval FAIL 只触发调查/记录，不授权重试交易、修改 live 参数、删除失败 case 或降低阈值
5a. Trace Normalization + Auto-Grading（Continuous Eval 后执行）:
   - 遍历 data/eval-traces/raw/*.jsonl，对没有对应 normalized 文件的 raw trace 执行：
     python scripts/normalize_openclaw_trace.py data/eval-traces/raw/<run-id>.jsonl --output data/eval-traces/normalized/<run-id>.json --skip-if-active
   - 不重复处理已 normalized 的文件
   - 活跃 trace（无 run_ended 事件）跳过，下次运行再处理
   - 如果已 normalized 但原始 raw 后来追加了 run_ended，重新 normalize 覆盖旧文件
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
     a. prepare blind packet（过滤 post-cutoff evidence、strip hindsight fields、assign deterministic evidence IDs，cutoff_at 从 DB assessment_json 的 researched_at 提取）
     b. OpenClaw spawn 两个 isolated judge subagent，使用 dedicated judge agent（`agentId: "polymarket-judge-a"` / `agentId: "polymarket-judge-b"`，agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter），每个收到相同的 blind packet
     c. 收集两个 judge 的 JSON output
     d. Python validate（schema/no-hindsight/evidence ID grounding，空 evidence 用空 set 禁止任意 ID）+ adjudicate（agreement + confidence → Silver or human-review）
     e. Silver 写入 data/research-bench/silver/，human-review 写入 data/research-bench/review/
     f. **完成标记**: 当且仅当 result.all_succeeded == True 时，调用 `mark_case_completed(case_id, template_version, result, case_hash)` 写入 adjudication-state.json；partial/error run 不标记完成，保持可重试
   - Dual-Judge 结果写入当日报告（Silver count, review count, disagreements）
   - **Judge identity binding**：judge_id 由外部参数指定，不允许 model 自由设定
   - **Tool isolation**：judge subagent 使用 dedicated agent config（`polymarket-judge-a` / `polymarket-judge-b`），agent 的 tools policy 禁止 web/search/browser/exec/tavily/twitter 工具
6. 策略调优：检查5条调优规则；任何提案仍遵循 shadow/paper/versioned promotion，不因 Eval FAIL 直接修改 live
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
       python scripts/evaluate_shadow_experiment.py --db data/trader.db --strategy-key <key> --baseline-version <base> --candidate-version <shadow> --baseline-eval <path> --candidate-eval <path> --output data/evolution/experiments/<id>/paired-eval-latest.json
     - 使用确定性 process-report 路径同步报告和通知：
       from trader.evolution_notifications import process_experiment_report, record_notification_sent
       decision, exp_id = process_experiment_report(report, experiment_id)
       if decision.should_send:
           # 实际发送通知...
           record_notification_sent(experiment_id, decision.payload or {})
     - 或者手动分步（效果相同）：
       python scripts/sync_experiment_report.py --report <paired-eval.json> --experiment-id <id>
       然后检查 should_notify 并在发送后调用 record_notification_sent
   - 将 evolution review 结果写入当日报告的「🧬 进化复盘」部分
   - **安全边界**：不修改 config.toml、不自动 promote、不弱化阈值、不绕过 .enabled sentinel
7. 聚合报告：生成 memory/reviews/YYYY-MM-DD_daily.md
8. 记忆备份：bash ~/.openclaw/workspace/memory/polymarket/backup_memory.sh

## 报告格式（中文，队名中英对照，北京时间）
# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

### ✅ 执行状态汇总
### 今日结算
### 归因分析
### 🧪 Agent Production Eval
### 🎚️ 策略调优
### 🧬 进化复盘
### 📈 胜率追踪（DB 聚合数据）
### 经验教训