# 待办与备忘

本文件记录尚未实现的功能、以及脱离 Codex 后研究部分的备选实现路径。
完成后的事项请删除或移到「已完成」段，不要长期堆积。

---

## A. 非 Codex 研究路径（备忘）

交易/风控/执行代码与「谁做研究」完全解耦：唯一契约是符合
`ResearchAssessment` schema 的 `research_*.json`。`daily-run` 状态机跑到
需要研究时暂停并生成研究任务，等 JSON 落盘后再次运行同一命令即继续。
因此研究部分可以无痛替换为任意 AI，代价只是失去 Codex「直接调本地 CLI」
的编排便利。

### A1. 手动 Kimi 研究流程（短期，最快落地）

适用：想立刻脱离 Codex、少量交易。

1. 终端运行 `python trader.py daily-prepare --hours 48`，生成候选清单 JSON
   和研究任务（位于 `runs/<RUN_ID>/`）。
2. 把候选清单 JSON 交给 Kimi 对话（Kimi 自带联网搜索），要求它按
   `ResearchAssessment` schema 输出研究结果：三项排名、`low/medium/high`
   置信度、`market_consistency`、`veto`、`evidence`（含来源 URL/发布时间/
   摘要/可靠性）、以及必填的反方分析。
3. 把结果存为 `runs/<RUN_ID>/research/<MARKET_ID>.json`。
4. 终端运行 `python trader.py daily-finalize --run <RUN_ID>`，生成三策略
   对比和只读预检。
5. 确认后 `python trader.py daily-execute --run <RUN_ID> --approve`。

需要补充：把上述步骤写成 README 的「非 Codex 操作手册」一节，并附一份
空白 `research_*.json` 模板，方便直接粘贴。

### A2. LLM 研究适配器（长期，真正无人值守）

适用：要彻底无人值守、不再依赖任何 agentic CLI 做编排。

- 新增 `trader/research_provider.py`：调用 LLM API（Kimi/Moonshot 平台为
  OpenAI 兼容接口，或 OpenAI/Anthropic 等）+ 搜索工具，直接生成
  `research_*.json`。
- `daily-run` 检测到适配器已配置时，自动调用它产出研究，不再暂停等待
  人工或外部 AI。
- 凭据走环境变量，永不入库；适配器输出的 JSON 仍要过 `load_research`
  的严格校验，校验失败即 fail-closed，不放宽 schema。
- 保留「Codex/手动」与「LLM 适配器」两条路径并存，用配置切换，不互斥。

评估要点：搜索质量、来源可核验性、输出 schema 稳定性、成本与限流。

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
  （`health -> db-backup -> daily-run --read-only -> sync -> settle -> notify`），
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

### B8. 现金账本与策略账本的对账

**背景**：`account_snapshots`（cash/equity）是**钱包级**的，把机器人
交易和同一钱包里的手动交易混在一起。`strategy_results.realized_pnl`
（带 `not_cash_pnl: true`）是干净的按单策略账本。两者目前**没有对账**：
如果某笔兑付静默失败，策略账本仍显示盈利，而现金不会反映，系统不会
告警。首单决赛 draw 后 Argentina NO 的 $5 实际已赎回（仓位已清），但
因钱包里有大量其他手动交易，cash delta 看不出干净的 +5——这正是该
限制的现实体现。

两条解决路径（可任选或都做）：

- **运营路径（最简单、最干净）**：给机器人用一个**独立专用钱包**，
  其中只跑机器人交易。这样 cash/equity 不再被手动交易污染，可直接用
  现金账本校验策略账本。需在 README 增补「强烈建议专用钱包」一节，
  说明混用钱包会让 report 的净值曲线失真。
- **工程路径（不换钱包也能对账）**：新增**按 token 的现金对账**——
  系统已知自己提交过哪些 `orders`/`order_fills`、对应哪些 token、按
  `market_resolutions` 该收到多少；拿这个「预期现金影响」去和钱包里
  **能归属到我们订单**的那些 token 的持仓/赎回变动比对，差异写诊断
  并通过 `notify` 告警。复用现有 orders/order_fills/strategy_results，
  不需要专用钱包。

