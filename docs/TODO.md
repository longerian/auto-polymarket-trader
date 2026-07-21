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

### B2. 策略版本管理 CLI

- 目前晋升 shadow、退役旧版本只能改 `config.toml`。
- 新增命令：列出版本、晋升 shadow→live、退役 live→retired，带二次确认
  和审计记录。

### B3. 数据库备份 + 健康检查

- `python trader.py db-backup`：把 `data/trader.db` 复制到带时间戳的备份
  文件（保留最近 N 份）。
- `python trader.py health`：检查 schema 迁移版本、未关闭诊断、长期
  `unknown_remote` 订单、风险额度一致性等，输出红黄绿状态。

### B4. SELL 成交会计

- 现有 `_calculate_strategy_result` 遇到 SELL 成交直接标
  `fee_incomplete`，不计算已实现盈亏。
- 支持 SELL 腿：按卖出价减买入成本计算已实现 P&L，手续费双向计入。
- 覆盖手续费缺失时按市场描述符重建的逻辑。

### B5. 通知

- 触点：新候选、预检失败、成交、撤单、结算、诊断告警。
- 第一版走 Telegram bot（或本地 webhook），凭据走环境变量，默认关闭。
- 通知内容不得包含私钥/secret；金额标注数据时间。

### B6. Windows 定时 / 无人值守执行

- 现状：Automation `polymarket` 已建但 PAUSED；auto 模式默认关闭。
- 目标：Windows 任务计划程序（或等价）按北京时间 00/06/12/18 触发
  `daily-run`，每场 T-2 触发复核。
- 启用前必须先有 B5 通知 + B3 健康检查，保证无人值守时异常可见。
- auto 模式只省略人工确认，限价与风险上限不变。

### B7. 样本积累与策略有效性验证（非开发任务）

- 当前仅 1 笔真实交易，远不够下结论（设计阈值：30/100 笔）。
- 随交易累积，按命中率、ROI、最大回撤、分模式/分联赛/分置信度评估
  AI 筛选是否优于机械购买市场热门结果。
- 短期连续盈利不得自动提高限额。
