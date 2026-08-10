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
     python scripts/normalize_openclaw_trace.py data/eval-traces/raw/<run-id>.jsonl --output data/eval-traces/normalized/<run-id>.json
   - 不重复处理已 normalized 的文件
   - 注意：当前 smoke.json 为 fixture，不得用 fixture smoke PASS 声称真实 production trajectory PASS
   - 执行 Production Trajectory 自动评分：
     python scripts/run_production_trajectory.py --db data/trader.db
   - 自动评分会：扫描 normalized traces，自动选择 profile，验证 scenario predicates（decision/workflow mode/status），关联 DB facts
   - 产出：data/eval-reports/trajectory-latest.json
   - 将 trajectory PASS/FAIL、profile 选择、失败 check 写入当日报告
5b. Dual-Judge（Trace Normalization 后执行）:
   - 遍历 data/research-bench/ 中的 research artifact（已结算的 case）
   - **幂等检查**：检查 data/research-bench/judges/ 目录下是否已有该 case_id + judge_template_version 的 judge output 文件，已 judge 的 case 跳过
   - 对未 judge 的 case，执行 Dual-Judge 流程：
     a. prepare blind packet（过滤 post-cutoff evidence、strip hindsight fields、assign deterministic evidence IDs）
     b. OpenClaw spawn 两个 isolated judge subagent，每个收到相同的 blind packet
     c. 收集两个 judge 的 JSON output
     d. Python validate（schema/no-hindsight/evidence ID grounding）+ adjudicate（agreement + confidence → Silver or human-review）
     e. Silver 写入 data/research-bench/silver/，human-review 写入 data/research-bench/review/
   - Dual-Judge 结果写入当日报告（Silver count, review count, disagreements）
   - **Judge identity binding**：judge_id 由外部参数指定，不允许 model 自由设定
6. 策略调优：检查5条调优规则；任何提案仍遵循 shadow/paper/versioned promotion，不因 Eval FAIL 直接修改 live
7. 聚合报告：生成 memory/reviews/YYYY-MM-DD_daily.md
8. 记忆备份：bash ~/.openclaw/workspace/memory/polymarket/backup_memory.sh

## 报告格式（中文，队名中英对照，北京时间）
# 📊 每日复盘 YYYY-MM-DD（📝纸盘模式）

### ✅ 执行状态汇总
### 今日结算
### 归因分析
### 🧪 Agent Production Eval
### 🎚️ 策略调优
### 📈 胜率追踪（DB 聚合数据）
### 经验教训
