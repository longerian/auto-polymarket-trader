# PR-B 研究方案与数据可得性清单（Issue #389 第二阶段；等第一阶段审核通过后才开始正式分析）

研究对象：V1.1.1 baseline（minimum_top_probability=0.42 / gap=0.10）、V1.2（prob≥0.45）、V1.3（gap≥0.12）。

## 0. 核心洞察（来自第一阶段结论）

配对机会集内 net 口径 delta = 0（同机会同命中同价）。**V1.2/V1.3 的全部真实效应只能存在于"被过滤的机会"中**。PR-B 的本质 = 对 baseline 已接受、候选按更高门槛会拒绝的机会做反事实评估。

## 1. 同口径约束（全部锁定）

- 时间窗口：候选发布日 → 数据截止日（两版本各自的 forward 窗口 + 共同重叠窗口三套都报）。
- 信息截止点：各 opportunity 的 `market_snapshot_id` / `research_id` 决赛快照（决策时点赛前信息）。
- 报价假设（**复审修订**）：`strategies.payload_json.limit_price` 是**决策时点记录的策略假设限价，不等于可验证的可成交市场价格**——它不能证明当时 order book 有足够流动性/可成交价/真实成交。全文降级表述为「假设限价下的模拟效果（not verified executable）」；paper hypothetical 收益与 actual fill P&L 严格分开列示；`fee=0`、滑点/深度、资金约束均标注为 assumptions 并做敏感性分析。禁止使用赛后价格或博彩赔率冒充 Polymarket 成交价，**不得宣称发现可交易 Alpha**。
- 费用模型：与结算 writer 一致（fee=0，net/share 口径）。
- 仓位规则：沿用各策略 payload 的 `risk_budget_multiplier`（每条已记录 0.50/1.00），不做新假设。

## 2. 数据可得性清单

| 数据 | 状态 | 来源/缺口 |
|---|---|---|
| baseline 已接受机会 + limit_price + 命中 | ✅ | `strategies`/`strategy_results`（def 4，1.1.1） |
| 候选接受的配对行 | ✅ | 111（V1.2）/ 46（V1.3）已验证 |
| **被过滤机会的重建** | ⚠️ 部分 | baseline 行 ≥0.42/<0.45（或 gap<0.12）可用 payload 参数在**评估层重放门槛**得出；需验证 payload 内存有 top_probability/top_gap（抽验 TODO-1） |
| 实验前记录隔离 | ✅ | 按 candidates 首次运行日（≈9/12）切分，pre-window 单独列示 |
| 重复结算 | ✅ | 用 canonical projection（与 PR-A 相同） |
| 未完成事件 | ✅ | market_resolutions 缺失行单独计数 |
| **市场热门基准（Polymarket 赔付概率）** | ❌ 缺口 | 历史赛前 Polymarket 价格未持久化（PR-A：GEPA 10/12 全部 poly_price=null；**不得据此推断 V1 全历史报价缺失，需单独盘点 V1 相关存储源**，TODO-4）。可单列「模型概率排序」sanity baseline，**明确标注：模型热门 ≠ 独立市场热门，不能据此得出跑赢市场的结论**；独立市场热门在无可核实 PIT quote 时明确 N/A |
| 博彩赔率代理情景 | ⚠️ | football.db/odds 记录可得性待查（TODO-2）；仅作独立代理情景，标注不可执行 |

## 3. 分析矩阵（同机会集、同风险预算）

人群：A=候选接受；B=被候选过滤（baseline 接受）；C=双方均拒绝；D=baseline 未覆盖（不评估，防选择偏差说明）。

产出指标（按人群 + 合计）：n、胜率、平均/中位 net per share、累计收益、ROI（Σpnl/Σcost）、最大回撤、收益分布（分位）、尾部（最差 5% 场均）。

市场基准线：全体机会等权热门跟随（模型概率定义 + 备选博彩赔率代理，分开列示）。

## 4. 统计与偏差声明（强制）

- 样本量与置信区间：对 delta 用 bootstrap CI（n_B 预计 <150，预期精度有限，如实报告）。
- 选择偏差：门槛重放基于历史 payload，无前视；报告 pre-window 与 post-window 分离。
- **禁止把无法观察的数据当零收益**：价格缺失/未结算样本单独列示，不计入收益分母。
- 代理情景单独成章，标注不可验证/不可执行。

## 5. 交付物

- `scripts/`（或 `tools/`）机器可复现计算程序（只读 DB）
- 结果 JSON + 研究报告 MD（独立分支、独立 PR、独立审核）
- 结论回答：门槛提高创造增量价值了吗？若无，是否建议停止此类自动调参（建议权在审核方，PR-B 不自动执行任何晋升/淘汰）

## TODO（启动前确认）

- TODO-1：抽验 baseline payload 是否持久化 top_probability/top_gap（否则门槛重放需从 market_snapshot 重算，工作量大增，需先汇报）
- TODO-2：football.db 博彩赔率覆盖度盘点
- TODO-3：与 ChatGPT 确认市场热门基准的可接受定义

## 复审修订记录（2026-10-13 15:25）

按 ChatGPT 对 #392 的意见更新：①「可执行报价假设」降级为「决策时点记录的假设限价（not verified executable）」；② paper hypothetical 与 actual fill P&L 分开，费用/滑点/深度/资金约束作为 assumptions + 敏感性分析；③ 模型热门 ≠ 市场热门，独立市场热门缺 PIT quote 时 N/A；④ 新增 TODO-4：盘点 V1 历史报价存储源（不因 GEPA 缺报价而推断 V1 缺失）。本 PR 保持方案-only，不进入正式计算。

## Gate 0 状态（2026-10-13）

数据可行性审计已完成，见 `docs/reviews/2026-10-13-gate0-data-feasibility.md`：机会集重建 PASS（确定性重放，无显式拒绝表）、假设限价模拟 PASS-as-proxy、市场热门比较 PASS、真实可交易 Alpha BLOCKED（零真实成交）、全部结论定位为代理情景分析。**正式收益计算待 ChatGPT 审核通过后启动**；本 PR 仍为方案-only。
