# 待办与运营验证

> **Backlog 权威说明**：工程/缺陷/功能 backlog 的唯一权威是 GitHub issue
> 列表，本文件不维护第二套 prose backlog。截至 2026-08-20，open issue 为
> #23（本文档清理本身）、#34（workflow graph engineering：per-node agent
> loop + DAG 编排，后续路线图）与 #75（cadence 漂移收敛：部署 12h vs
> 引擎 6h 槽位模型）。（open 集合以 GitHub 实时查询为准，不在此处维持
> 易过期的穷举断言。）2026-08 稳定性集群（#35 #45 #47 #49
> #52 #53 #54 #55 #56 #57 #61 #63）与治理式自进化主线（#22 #39 #40 #41
> #42）均已闭环，细节以各 issue 为准。此处只保留**不在 issue 里跟踪的
> 长期运营提醒**。

第一版工程开发已完成。系统已具备比赛扫描、结构化研究、T-24/T-2
工作流、有限损失方向策略、人工批准、严格预检、真实下单、同步、结算、
现金对账、报告、只读运营面板和定时只读巡检（当前每 12 小时，
北京 08:00/20:00）。当前生产路径为
Linux + OpenClaw cron + 确定性 Python 引擎（Windows + Codex 路径已转
legacy；见 README 与 docs/scheduling.md）。

## 当前待办

### 1. 样本积累与策略有效性验证（运营任务）

- 当前真实交易样本不足，不能据此判断策略长期有效。
- 先积累 30 笔形成初步评估，再以 100 笔作为较稳定的复核节点。
- 按命中率、ROI、最大回撤、联赛、研究置信度和成交价格分组评估。
- 将 AI 选择结果与“机械购买市场最高概率结果”基准比较。
- 短期连续盈利不得自动提高风险限额。

### 2. 缺失手续费的确定性重建（非阻塞开发项）

当前成交记录优先使用远端 fill 自带的手续费。若历史或异常响应缺失手续费，
结算会标记 `fee_incomplete` 并停止给出完整现金盈亏，不会猜测费用。

后续可在保存了完整市场费率描述符、价格、方向和成交数量的前提下，增加版本化
手续费重建器。实现前必须用 Polymarket 官方规则和真实样本验证，且不得覆盖原始
远端记录。

### 3. 自进化转入持续运营（已实现，默认关闭）

- 治理式自进化（#22/#39–#42）已实现且**默认关闭**；启用与操作入口在
  `docs/evolution/README.md` 与 `docs/evolution/self-evolution-runbook.md`。
- 晋升一律走人治协议（`docs/promotion-guide.md` +
  `scripts/apply_promotion.py` 的 `PROMOTE` / `KEEP_SHADOW` / `RETIRE`），
  **不**通过手动改 `config.toml` 或 `strategy-promote` 完成。
- 积累影子实验与配对评估样本，验证 Promotion Gate 阈值是否需要调整
  （阈值变更同样走版本化提案，不直接改参数）。

### 4. runtime 与 engine 的 cadence 漂移（跟踪于 [#75](https://github.com/longerian/auto-polymarket-trader/issues/75)）

部署侧：OpenClaw 基础扫描 runtime 自 2026-08-20 起为每 12 小时
（`0 8,20 * * *`，北京 08:00/20:00，已与 live job 双向对齐，仓库参考
副本 `openclaw/cron/cron-manifest.yaml` 与 `openclaw/prompts/scan-6h.md`
同步）。引擎侧：`trader/daily.py`（`BASE_SCAN_SLOT_INTERVAL = 6h`）、
`trader/automation.py`（`BASE_AUTOMATION_RRULE`）与
`docs/automation.md` 的 deadline-tier / batch-drain 契约（每 6h 槽 8 个
候选、t₀ → t₀+6h → t₀+12h 收敛）仍按 00/06/12/18 六小时网格建模。两
者尚未收敛：要么把引擎槽位模型改到 12h，要么恢复 6h 部署。该漂移由 [#75](https://github.com/longerian/auto-polymarket-trader/issues/75)
作为唯一跟踪权威（由 PR #73 R1/R2 review 要求建立）；收敛方案（引擎改
12h 或恢复 6h 部署）在那里裁定，不由 #23 docs 清理掩盖或顺手“修掉”
（本 PR 不改代码与 cron 部署）。

## 已完成里程碑

- 首笔真实交易完成下单、同步、结算和现金兑付闭环；官方赎回与项目预期均为
  5 USDC，token 对账状态为 `matched`。
- 活跃策略以 `config.toml` 为权威（写作时为
  `football_1x2_bounded_loss/1.1.1` 市场共识有界损失方向策略）；只买研究
  排名第一且与市场领先一致的 90 分钟赛果，实际订单成本即最大损失，未投入
  现金可继续分配给其他比赛。
- 策略版本具有 immutable 定义、生命周期、代码 revision 和独立账本；inactive、
  shadow、draft、retired 与旧版候选均不能执行；晋升走 #42 人治协议。
- SQLite schema、备份、健康检查、订单幂等、部分成交、断点恢复、SELL 会计、
  通知和诊断链路已实现。
- 同钱包 token 级现金对账已实现；平台手动交易导致归属不清时标记 `ambiguous`，
  不做比例猜测。
- OpenClaw 基础巡检（当前每 12 小时 08:00/20:00，2026-08-20 恢复；
  #54 bounded batch + durable checkpoint）、固定
  T-2 dispatcher（#55）与 recovery dispatcher（#35）均为强制只读调度；
  真实交易继续要求当前精确快照的人工批准（或纸盘 auto 试点内的
  `daily-auto-execute` 专属通道）。
- 研究生产者已解耦，可由 OpenClaw（当前默认）、Kimi CLI、GPT Researcher、
  人工流程或 legacy Codex 生成同一 `ResearchAssessment` JSON 契约；任何
  schema、证据或反方审查缺失均为 NO TRADE。
