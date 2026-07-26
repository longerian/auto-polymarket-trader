# 待办与备忘

本文件记录尚未实现的功能、以及脱离 Codex 后研究部分的备选实现路径。
完成后的事项请删除或移到「已完成」段，不要长期堆积。

---

## A. 非 Codex 研究路径 ✅ 已完成 (2026-07-22)

交易/风控/执行代码与「谁做研究」完全解耦：唯一契约是符合
`ResearchAssessment` schema 的 `research_*.json`。执行与审批闸门不变。

- **A1 手动 Kimi 流程**：已写入 README「Research without Codex」一节，
  空白契约模板见 `docs/research-template.json`。追求 App 级报告质量时，
  用 Kimi App 的「深度研究」跑候选，再转成 research JSON。
- **A2 自动化**：未采用自建 LLM 研究模块的方案。`scripts/kimi_research.py`
  提供两个引擎，产出统一经 `load_research` 严格校验，失败即 fail-closed
  （候选保持 `awaiting_research` 即 NO TRADE）：
  - `--engine agent`（默认）：headless 调 Kimi CLI（`kimi -p`，无人值守加
    `--agent-arg=--yolo`），由其自带的联网搜索完成研究。零 API 费用，
    全走 CLI 会员额度；prompt 模板即事实上的 deep-research skill。
  - `--engine gpt-researcher`：GPT Researcher 跑真深度研究流水线，
    每场产出 `reports/<key>.md`，再由 Kimi CLI 按
    `scripts/research-convert-prompt.md` 转成 schema JSON（只许用报告
    里的 claim 和 URL）。LLM/搜索走环境变量，可把 `OPENAI_BASE_URL`
    指到 Kimi Code 端点（`https://api.kimi.com/coding/v1`）用会员额度；
    embedding 需另配（该端点无 embeddings 接口）。
- **能力边界（重要）**：Kimi CLI 是带联网搜索的通用 agent，**不是**
  Kimi App 的「深度研究」（Kimi-Researcher）流水线；后者仅 App/网页端
  可用，无 API。高 stakes 场次走 A1 + App 深度研究。
- 后续评估要点：两引擎对比（搜索质量、来源可核验性、schema 稳定性、
  成本与限流）；若官方开放 Deep Research API，经 `--agent` 口子接入。

---

## B. 待开发功能（按优先级）

### B1. 首笔真实交易结算验收 ✅ 已完成 (2026-07-21)

- 决赛西班牙 vs 阿根廷 90 分钟结算为 **draw**。
- `python trader.py settle` 读 Gamma resolution，算出 4 个候选结果；
  唯一执行的 `2941974-1_0_0-conservative`（覆盖 home/draw）命中，
  `realized_pnl = +1.251900`（5 − 3.70 − 0.04810）。
- `sync` 跑通：0 attribution errors、0 incomplete orders。
- 附带洞察：同研究期的 aggressive 候选（只覆盖 home）会 miss——保守
  覆盖在决赛这种平局高发场景下确实更稳。
- 遗留（非阻塞）：order #2 仍 `unknown_remote`，因为它是 restart-safe
  两阶段提交修复（commit 64327a3）之前创建的旧行，远端订单详情已过期
  无法确认终态；fill 已记录，P&L 正确。新订单不会再有此问题。
- `$5` 兑付尚未落到 cash（Polymarket UMA 赎回有延迟），属平台侧时序，
  不影响本地决策账本（`not_cash_pnl: true` 标记已区分）。

### B2. 策略版本管理 CLI ✅ 已完成 (2026-07-22)

- 新增 `strategy-versions` / `strategy-promote` / `strategy-retire`。
- lifecycle 由 `config.toml` 拥有，promote/retire 原地编辑 config、
  校验 one-live-per-key、立即重新注册到 DB，并记审计；promote 同时
  退役同 key 的旧 live 版本。

### B3. 数据库备份 + 健康检查 ✅ 已完成 (2026-07-22)

- `db-backup` 用 SQLite backup API 写带时间戳的副本，按 `--keep` 裁剪。
- `health` 从迁移版本、open diagnostics、stuck orders
  （`pending_submit`、stale/fresh `unknown_remote`）、failed workflows、
  近 24h 失败 audit 汇总 worst-case `ok/warn/degraded`。

### B4. SELL 成交会计 ✅ 已完成 (2026-07-22)

- `_calculate_strategy_result` 拆分 BUY/SELL，按
  `sell_proceeds + settlement_payout(remaining) - buy_cost - fees`
  计算已实现盈亏；纯 BUY 行为不变，部分/全部提前卖出纳入计算。
- 卖超过买仍 fail-closed（`sell exceeds buy`），缺费仍 `fee_incomplete`。
- 后续待办：手续费缺失时按市场描述符重建（目前依赖 fill 自带 fee）。

### B5. 通知 ✅ 已完成 (2026-07-22)

- `notify` 发送自上次通知以来的 digest（新成交、结算、open 诊断）。
- sink 走环境变量（Telegram 或 webhook），默认 NullSink，不影响交易流。
- secret 不进消息体：Telegram token 只在 URL，webhook token 只在
  Authorization header。

### B6. Windows 定时 / 无人值守执行 ✅ 已完成 (2026-07-22)

- `scripts/daily-cycle.ps1`：health 门控的只读循环
  （`health -> db-backup -> daily-run --read-only -> sync -> settle -> reconcile -> notify`），
  degraded 即中止，永不下单。
- `docs/scheduling.md`：Windows Task Scheduler 注册步骤、前置条件
  （health + 通知 + 先手动 sync/settle）、以及无人值守研究的来源
  （Codex Automation 或 A2 LLM 适配器）。
- auto 模式只省略人工确认，限价与风险上限不变；启用前需通知 + 健康检查。

### B7. 样本积累与策略有效性验证（非开发任务）

- 当前仅 1 笔真实交易，远不够下结论（设计阈值：30/100 笔）。
- 随交易累积，按命中率、ROI、最大回撤、分模式/分联赛/分置信度评估
  AI 筛选是否优于机械购买市场热门结果。
- 短期连续盈利不得自动提高限额。

### B8. 现金账本与策略账本的对账 ✅ 已完成 (2026-07-26)

同钱包下的 token 级现金对账已经实现：

- `sync` 持久化 Data API activity（含 `REDEEM`）和当前持仓；
- `reconcile` 按 condition、outcome、token 汇总项目成交、平台直接成交、
  预期兑付与实际赎回；
- 同 condition/outcome 有手动交易时标记 `ambiguous`，不做比例猜测；
- 超过宽限期仍少兑付时写 blocker 诊断并通过 `notify` 告警；
- `reports/token_reconciliation.csv` 和 Dashboard 诊断页展示最新结果。

真实首单已验证：项目份额 5、预期兑付 5、官方赎回 5，状态 `matched`。
