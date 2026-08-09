# OpenClaw 全流程接管 Review（2026-08-09）

## Review 前提

本 review 按以下真实目标评估，不再沿用早期架构假设：

1. **OpenClaw 将全流程接管 Codex 的 Agent 角色**，包括调度、研究、T-2 复核、复盘、Memory、自我改进以及调用交易内核。
2. OpenClaw 当前有一部分真实运行状态存在于其自身的 cron / heartbeat / memory / prompts / workspace 中，**并未全部进入本 GitHub 仓库**。因此仓库中没有看到的行为，不能直接判定为生产环境不存在。
3. 当前 `football_1x2_bounded_loss/1.1.1` 策略是有意设计为 **“信任市场共识 + AI 寻找重大反证”**，而不是让 AI 重新寻找错误定价。不要恢复早期的“AI 重估概率 / value betting”思路。
4. Python/SQLite 继续作为不可绕过的确定性交易与审计内核；OpenClaw 可以全流程编排，但不应绕过 Python 的风险、preflight、执行与账本约束。

---

## 总体判断

当前项目**不需要重构策略方向**。最合适的路线是：

> OpenClaw 全流程接管 Codex；Python 继续作为确定性交易、风控、preflight、下单、对账和结算内核；先修纸盘闭环，再统一参数真相来源，并让自我调优通过 strategy version / shadow 验证，而不是由 Memory 直接改变 live 行为。

确定性交易核心整体设计较好，尤其是 strategy versioning、preflight、风险上限、idempotency、unknown submit halt、SQLite 审计链路，建议保留。

---

## P0 — 先修 paper settlement，再相信纸盘统计和自我复盘

`scripts/paper_settle.py` 当前存在会直接破坏回测/纸盘结果可信度的问题。

### 1. BUY 被错误地等同于命中

当前逻辑类似：

```python
bet_hit = side.upper() == "BUY"
```

这没有比较“买入 outcome”和“最终 winning outcome”。当前策略基本都是 BUY，因此会把 BUY 错误地视为命中。

### 2. orders 查询结果映射错误

脚本只 SELECT 了部分字段，却使用 `SELECT * FROM orders LIMIT 0` 的完整列名去 zip，导致字段和值错位。

### 3. 后续访问不存在的 `market_id`

查询结果没有正确提供 `market_id`，但后续逻辑访问该字段，结算链路存在直接失败风险。

### 4. CLI / cron 接口不一致

脚本注释/调用约定与 argparse 实际参数不一致，需要统一实际任务调用方式。

### 5. paper PnL 不应默认忽略真实交易成本

纸盘结算至少应保留与 live 计算一致的 fee / execution cost 接口，避免纸盘收益系统性偏高。

### 验收标准

完成后至少增加自动测试覆盖：

- BUY + 选中 outcome 胜出 -> 正确盈利
- BUY + 选中 outcome 未胜出 -> 正确亏损
- draw / home / away 三种 outcome
- 重复 settle 幂等
- 缺失 resolution 时 fail closed
- paper order 能正确回溯 strategy / market / outcome
- PnL、fees、performance 聚合一致

**在这些测试通过前，不应让 paper 结果驱动自动调参。**

---

## P1 — 交易参数必须有唯一 authoritative source

当前仓库中可能同时存在：

- `config.toml`
- strategy definition / version
- `memory/patterns/AUTO_TUNING_RULES.md`
- AGENTS / skill / prompt
- OpenClaw cron / heartbeat / memory 中的规则

OpenClaw 可以负责思考和提出变更，但**live 交易参数最终必须落入 Python 能读取、审计和版本化的配置/strategy definition**。

建议规则：

### Memory 可以保存

- 哪些信息源可靠
- 哪些联赛近期表现异常
- 常见失败模式
- 研究经验
- 反证模式
- 调参建议与假设

### Memory 不应成为 live 参数真相来源

例如以下参数不要只存在于 Memory / heartbeat / cron prompt：

- `minimum_top_probability`
- `minimum_top_gap`
- strong thresholds
- per-match / daily / unresolved risk cap
- max orders
- paper/live mode
- auto execution enable

否则容易产生 split-brain：OpenClaw 以为门槛已经变化，但 Python 实际仍执行旧参数。

---

## P1 — 保留自我进化，但改成“提议新 Strategy Version”

`AUTO_TUNING_RULES.md` 的方向可以保留，但不建议让少量样本直接改 live 参数。

推荐流程：

```text
OpenClaw review
    ↓
发现可能的改进
    ↓
生成 tuning proposal
    ↓
创建新的 shadow/paper strategy version
    ↓
与当前 live/baseline 并行评估
    ↓
达到最小样本量并验证
    ↓
显式 promotion
```

例如不要让 OpenClaw 在 5～10 场比赛后直接把 0.42 改成 0.46；应生成新的版本，保留旧版本作为 baseline。

评估不要只看 win rate，至少同时看：

- realized PnL / ROI
- 最大回撤
- entry price 与后续市场价格变化（CLV 类指标）
- strong / standard 分层
- league 分层
- AI confidence / veto 的有效性

---

## P1 — OpenClaw 全流程接管需要“可重建控制面”，但不要把整个几百 MB 目录提交 Git

当前已经把 **Memory + SQLite DB** 备份到本仓库，这是有价值的。

另外建议把以下**轻量、无秘密、决定 Agent 行为的配置**也纳入版本管理（可以放本仓库 `openclaw/`，也可以单独一个 private config repo）：

```text
openclaw/
├─ README-restore.md
├─ heartbeat.md / heartbeat config export
├─ cron-manifest.md|yaml
├─ prompts/
├─ skills/
├─ agent/workspace instructions
├─ model-task-mapping.md|yaml
├─ env.example
└─ version-manifest.md
```

其中 `cron-manifest` 至少记录：

- 任务名称
- schedule / timezone
- 完整 prompt 或 prompt 文件引用
- 使用的 agent/model
- 工作目录
- 调用哪个 trader 命令
- T-24 / T-2 / settle / review 的输入输出关系
- retry / timeout / failure behavior
- memory 更新规则

### 不建议提交 GitHub 的内容

- API keys / wallet private key / cookies / auth tokens
- session history / raw runtime cache
- logs
- browser profiles
- dependency caches
- node_modules / venv
- 大体积临时文件
- 可以重新下载或重新生成的数据

### 对现有“几百 MB OpenClaw 完整备份”的建议

保留它是正确的，但它更适合做 **disaster recovery snapshot**，不适合作为 Git source-of-truth。

建议形成两层备份：

1. **Git：可审查、可 diff、可重建的控制面配置。**
2. **Git 外：完整 OpenClaw 快照。** 最好是加密压缩，并至少再有第二份不在同一台电脑上的备份。

目标不是“GitHub 保存 OpenClaw 的所有文件”，而是做到：

> 新机器上 clone repo + 恢复必要 secret + 恢复 DB/Memory + 执行 restore/bootstrap，就能重建相同的 Agent 行为。

---

## P1/P2 — 核对 OpenClaw 的真实 T-24 / T-2 / settle / review 流程

仓库里的 `scripts/openclaw_research.py` 不能被视为当前 OpenClaw 生产能力的完整代表，因为真实 cron / heartbeat / workspace 可能已经实现了额外逻辑。

不过仓库 adapter 本身值得核对：`--t2` 路径当前看起来仍可能读取 T-24 的 `candidates.json`，而不是完整理解 scoped T-2 lineage。

处理方式：

- 如果真实 OpenClaw 已不使用该 adapter：标记 legacy / 删除，避免误导。
- 如果仍使用：修正 T-2 manifest / candidate scope，并加 integration test。

建议做一次 **OpenClaw 实际运行态 -> 仓库控制面** 的盘点，不要根据旧 Codex 文档猜测当前任务。

---

## P2 — 清理文档和运行配置漂移

当前仓库仍同时存在 Codex-era、manual-mode、3 orders/day 等旧描述，而实际配置已经进入 OpenClaw + auto + paper 模式，paper 阶段 `max_orders_per_day` 也已经提高。

建议在 OpenClaw 接管稳定后统一：

- README
- AGENTS.md
- `docs/scheduling.md`
- `.agents/skills/...`
- `docs/TODO.md`

旧 Codex 文档如果仍用于历史参考，应明确标 `legacy`，避免 OpenClaw 或开发 Agent 误读。

---

## 推荐实施顺序

1. **保持当前 1.1.1 策略不变。** 不恢复 AI 错误定价/重估概率方案。
2. **保持 `paper_trading = true`。**
3. 修复 `paper_settle.py` + 自动测试，必要时重算已产生的 paper performance。
4. 盘点 OpenClaw 当前真实 cron / heartbeat / memory / prompts / skills。
5. 把轻量控制面导出到 Git，保留 Git 外完整快照；不要提交 secrets / runtime cache。
6. 跑通 OpenClaw：scan -> T-24 research -> T-2 -> paper execute -> settle -> review -> memory 的 integration test。
7. 明确 Python config / strategy definition 是 live 交易参数唯一 source-of-truth。
8. 将 auto tuning 改成 tuning proposal -> shadow strategy version -> evaluation -> promotion。
9. 累积至少第一批有效 paper 样本后，再判断策略表现；不要仅凭短期 win rate 改 live 风险参数。
10. 实盘前恢复 live 风控配置，并完成一次独立 pre-live checklist。

---

## 本 Review 不建议做的事情

- 不重写 1.1.1 策略方向。
- 不把 AI 改回主动寻找 mispricing / 自己重新估概率。
- 不让 OpenClaw 绕过 Python risk/preflight/execution。
- 不把整个 OpenClaw 几百 MB runtime 目录提交 GitHub。
- 不因为仓库里看不到某个 OpenClaw 行为，就假设线上没有该行为。

---

## Definition of Done

OpenClaw 接管阶段完成时，应能回答并自动验证：

1. 当前所有 scheduler / heartbeat 行为是否可以从版本化配置重建？
2. live 参数的唯一 authoritative source 在哪里？
3. 任意一次下单能否从 DB 回溯 market -> research -> strategy version -> preflight -> order -> fill -> resolution -> review？
4. paper settlement 是否有测试证明不会把所有 BUY 当成 winner？
5. OpenClaw memory 发生错误时，是否仍无法绕过 Python hard risk limits？
6. OpenClaw 调参是否生成可比较的新版本，而不是静默改变旧版本？
7. 新机器故障恢复时，是否无需依赖“记得某个 heartbeat 当时手动怎么配的”？

如果这 7 项成立，再进入 live 自动交易会稳健很多。
