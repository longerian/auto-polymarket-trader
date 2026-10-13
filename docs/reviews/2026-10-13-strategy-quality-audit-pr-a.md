# PR-A：策略质量事实审计（Issue #389 Phase A）

- **审计时间**：2026-10-13 12:00 CST 前后
- **审计人**：OpenClaw subagent（PR-A，只读，零生产变更）
- **权威事实源**：
  - 生产 `data/trader.db`（审计进程以 `mode=ro` URI 打开；「未写入」为 OpenClaw 执行层自报，非 Git 可独立证明）
  - `~/Documents/wt-gepa-lab/gepa_lab/shadow/g1_ledger.jsonl`（本地影子账本）+ `git status`
  - OpenClaw Gateway cron 注册表与运行历史（`openclaw cron get/runs`）
  - 仓库工作区文件 `data/evolution/**`（与 Git HEAD 对照）
- **对照源（非机器权威）**：GitHub 分支快照、`memory/reviews/2026-10-12_daily.md`、`memory/patterns/AUTO_TUNING_RULES.md`、GEPA-LAB-REPORT-2026-09-23.md
- **可复现**：关键 SQL / 命令随文给出；机器事实汇总见 `docs/reviews/2026-10-13-pr-a-machine-facts.json`

结论分级：✅已确认 / ⚠️仅怀疑 / ❓数据不足无法判断

---

## 1. 生产 V1/V2 与自优化实验审计

### 1.1 实际生效策略与参数（✅已确认）

`data/trader.db` `strategy_definitions`（机器权威，查询 `SELECT id,strategy_key,version,lifecycle,parameters_json,code_revision FROM strategy_definitions`）：

| id | key | version | lifecycle | 关键参数差异 | 创建 |
|---|---|---|---|---|---|
| 4 | football_1x2_bounded_loss | 1.1.1 | **live** | minimum_top_probability=0.42, minimum_top_gap=0.10, max_loss_fraction=0.20, standard/strong risk multiplier 0.50/1.00 | 2026-08-28 |
| 7 | football_1x2_bounded_loss | 1.2.0 | retired | 仅 minimum_top_probability 0.42→**0.45** | 2026-09-12 |
| 14 | football_1x2_bounded_loss | 1.3.0 | shadow | 仅 minimum_top_gap 0.10→**0.12** | 2026-10-01 |
| 5–13 | football_1x2_edge_sized | 2.0→2.6.1 | paper | 2.6.1: blend_lambda=0.25, kelly_discount=0.25, max_loss_fraction=0.01, min_net_edge=0.02 | — |

V1.1.1 / V1.2 / V1.3 三者 `code_revision` **完全相同**（`sha256:a014ab28…`），差异只在参数 JSON —— 与 Issue 描述一致，无隐藏代码分叉。

**参数生效路径逐项核查（P0-3 修订，2026-10-13 14:00）**：

| 参数 | 运行时权威 | 证据 | MD(0.008/3/联赛表) 是否生效 |
|---|---|---|---|
| minimum_top_probability / gap | `strategy_definitions.parameters_json`（live 1.1.1 = 0.42/0.10），确定性 selector 消费 | DB + `trader/` 代码，全仓无其他 threshold 消费者 | 联赛覆盖表（英超 0.45 等）**未发现任何代码消费者**（`grep -rn minimum_probability trader/` 无命中）；扫描 prompt step 2 仅“读取 MD + 检查熔断”，未指示按联赛表改门槛 → 代码层未生效；**Agent(LLM) 层是否套用 = unknown** |
| per_match_fraction | `config.toml = 0.01`，`trader/risk.py::match_budget` 读 `config.per_match_fraction` | 代码唯一路径 | 未生效于 sizing 代码；Agent 下单时是否手动按 0.008 缩放 = unknown（prompt 未指示） |
| max_orders_per_day | `config.toml = 10`（纸盘）；`trader/config.py` 默认 3（实盘恢复） | 代码 | MD 的 3 与实盘默认一致、与纸盘 10 不一致（config 注释表明有意区分） |
| 联赛熔断 | **MD 即运行时权威**：`trader/fuse.py::load_fused_competitions` 解析 MD 熔断表，每 tick 重读。**运行时实际读取的是 repo 副本**：`config.toml` 无 `fuse_rules_path` 覆盖（仅注释提及）→ 默认 repo 相对路径；T-2 dispatcher prompt step 1 `cd ~/Documents/auto-polymarket-trader` 后运行 → 解析为 `/home/longerian/Documents/auto-polymarket-trader/memory/patterns/AUTO_TUNING_RULES.md`（sha256 `71198a8a…8530c`）。**扫描 Agent(LLM) 读的是另一份 workspace 副本**（`~/.openclaw/workspace/memory/polymarket/patterns/…`，sha256 当前相同）——两个读取者/两份文件，内容今天一致但**可能漂移**；dispatcher 解析后绝对路径无运行时日志 → 该点标 unknown | 代码+config+prompt+sha256 | ✅ 生效（repo 副本为 dispatcher 权威） |
| risk multiplier | strategy payload `risk_budget_multiplier`（0.50/1.00） | DB 抽样与 definition 一致 | n/a |

MD 的 workspace 权威副本（`~/.openclaw/workspace/memory/polymarket/patterns/AUTO_TUNING_RULES.md`）与 repo 副本 `diff -q` **完全相同**。**修订结论：初稿“MD 纯叙事、无运行影响”过度断言，撤回**。准确表述：MD 的**熔断层是运行时权威**；MD 的**门槛/仓位层在确定性代码中无消费者**（以 config/definition 为准），但扫描 prompt 明确要求 Agent 读取该文件，LLM 是否把联赛门槛/0.008 用于准入或缩放**无机器日志可证，标 unknown**（audit_events 1565 条 strategy_preflight_observed 等不含参数来源字段）。

### 1.2 V1.2「111 paired 命中率相同但 return delta -30.96」根因（✅已确认：度量口径 bug，非真实收益差）

对 `data/trader.db` 复算（SQL 见 §1.6）：111 对配对中 **每一对的 baseline/shadow hit 标志完全相同**（各 71/111 = 63.964%），且 **每一对双方 `limit_price`、`risk_budget_multiplier` 完全相同**（差异对数 = 0）。举 3 例（market / phase / hit / baseline_ret / shadow_ret / 双方 limit_price）：

| market | phase | hit | baseline_ret | shadow_ret | lp(双方同) |
|---|---|---|---|---|---|
| 4237382 | T2 | 1 | **1.00** | **0.06** | 0.94 |
| 4019525 | T2 | 1 | **1.00** | **0.14** | 0.86 |
| 4016645 | T2 | 1 | **1.00** | **0.15** | 0.85 |

根因（代码级证据，**按 producer 分列归因**）：
- **`decision_return_per_share` 才是混用字段**。两个 writer 口径不同：
  - `trader/settlement.py::_calculate_strategy_result`（not_executed 路径）：`1 − limit_price（中）/ − limit_price（未中）` —— 单位风险净收益；
  - `scripts/paper_settle.py::calculate_pnl` + `settle_paper_order`（paper_settled 路径）：`return_per_share = 1.0（中）/ 0.0（未中）` —— 每份赔付口径（不含成本）。
- baseline 侧 111 对按 **payload provenance × execution_status** 逐行分类（判据：`strategy_results.payload_json` 的 `paper_trading=1` → paper_settle.py writer（1/0）；`not_cash_pnl=1` → settlement.py writer（净额）；并逐行用 `hit`/`limit_price` 复核公式，**0 行违例**）。注意 `paper_settled` 状态本身**不能**推断 writer——`settlement.py` 在 `paper_only=True` 且有 fills 时同样写 `paper_settled` 但用净额公式：

| writer（provenance） | status | n | wins | Σdecision_return | 公式检验 |
|---|---|---|---|---|---|
| paper_settle.py（paper_trading=1） | paper_settled | 49 | 29 | **29.00** | 29 hit×1.0 + 20 miss×0 ✓ 恒等 |
| settlement.py（not_cash_pnl=1） | paper_settled | 20 | 13 | **0.20** | 逐行 =1−lp / −lp ✓ |
| settlement.py（not_cash_pnl=1） | not_executed | 42 | 29 | **1.85** | 逐行 ✓ |
| **baseline 合计** | | **111** | **71** | **31.05** | ✓ |
| shadow 合计（settlement.py, not_executed, 净额） | not_executed | 111 | 71 | **0.09** | 逐行 ✓ |

（v3 曾给出「69 paper_settled / Σ29.2」是把 49+20 两类不同 writer 混算所致，已修正。）`paired_evaluator.py` 把两列直接求和 ⇒ -30.96 = 口径混合效应，**不是策略表现差**。
- 【二次勘误 2026-10-13 14:00】`realized_pnl` 字段**无问题**：`paper_settle.py:186` 实际写 `str(pnl_calc["pnl"])`，`pnl = payout − cost`（净额），与 DB 完全一致（SUM=14.327 == Σpayout−Σcost）。初稿 v1 及第一条 errata 对该行的表述均系误读，全部撤回；"SUM(realized_pnl) 高估收益" 的结论随之撤回。**口径混用结论收敛到 `decision_return_per_share` 一个字段。**
- 注意：`decision_return_per_share` 为**每份收益**，不含 stake/size（shadow 从未真实执行，全部 not_executed；配对等价性以同 outcome/同限价/同 risk_budget_multiplier 为准），故 -30.96 不能换算为任何现金损益。

**在经济口径下，V1.2 与 baseline 在这 111 对上选择同一 outcome、同一限价、同一 sizing，真实（模拟）收益按构造完全相同**；"V1.2 提门槛后收益反而下降 -30.96" 不成立，是度量伪影。同理 **V1.3 的 delta -18.12（43 对）也是同一 artifact**（43 对 hit 亦逐对相同，baseline_cum 20.33 vs shadow 2.21）。
- 附带：V1.2 评估的 `unpaired_baseline_count=466` **不能解读为「466 场被 candidate 过滤」**——它是 baseline 全部历史记录中无同 lineage candidate 对应行的总数，含实验启动（9/12）之前的记录。真实被过滤场次数 = reason_unknown，须 Phase B 同窗口全机会集复算。

### 1.3 V1.3「日报 24 对 vs Git 归档 0 对」（✅已确认：snapshot_stale，非计算错误）

- Git HEAD（2ee8b72）的 `data/evolution/experiments/exp-69ec057dae14a186/paired-eval.json`：pair_count = **0**（committed 旧快照）。
- 工作区同一文件（未提交，M 状态）：pair_count = **43**，sample_window 2026-10-08T00:19Z → 2026-10-11T21:22Z，hit_rate 逐对持平（69.77%），delta −18.12，HOLD。
- 10/12 日报：24 对 / delta −11.51 / hit 66.7% —— 是 10/12 时点的中间评估。

三者是**同一持续更新的评估在三个 as_of 的快照**：0（Git commit 早于评估运行）、24（10/12 时点）、43（最新）。归档链 = 工作区文件由 21:30/22:00 的复盘 cron 生成，auto-backup 才 commit；分支上看到 0 对只是 backup 时点早于 paired 数据积累。**判定：snapshot_stale，无计算错误迹象；但 evidence 归档存在"工作区已更新、Git 未提交"的常态窗口**，属流程改进点（建议 evaluation 完成即 commit 或生成 evidence manifest）。

### 1.4 V1.1.1 现金收益、胜率与"市场热门"问题

**对账已闭环（P0-2 修订，2026-10-13 14:00）**。两个数字都真实，分母不同：

- **raw def-4 口径**（初稿 SQL：`strategy_definition_id=4` 全行，不去重）：633 行 / 319 distinct markets / 365 hit（行级 57.66%；日报市场级 313/184=58.8% 为不同 as_of+去重口径，两者皆真实）。paper_settled 239 行，净额 = Σpayout−Σcost = 1461.52−1447.19 = **+$14.327**（raw subtotal，未验证 canonical 范围，初稿将其当"全纸盘真实 P&L"属口径误用）。
- **canonical paper_cash 口径**（日报实际来源：`daily_review_pipeline` → `trader.performance_query.performance_summary(conn)["canonical"]["paper_cash"]`，#92/#296 去重投影，覆盖**全部** strategy definition 的 paper 结算）。本审计以只读连接复算（as_of 2026-10-13 14:00）：**254 settled / cost 1514.32 / realized_pnl +$34.975**，另有 8 行重复结算被排除（excluded pnl −5.038）。
- **Bridge（可复现）**：def4 raw +14.327 →（排除 8 行重复 −5.038）→ def4 canonical **+19.365（231 行，cost 1393.93，ROI +1.39%）** → 加 edge_sized 2.0.0–2.6.1 paper（23 行合计 +15.61：2.0.0 +19.82 / 2.1.0 +28.44 / 2.5.0 −9.80 / 2.6.0 −12.68 / 2.6.1 −10.17）→ **全库 canonical +34.975（254 行）**。10/12 日报 253/+$30.3045 即同一 canonical 口径在 10/12 as_of 的值（10/13 新增结算 → 254/+$34.97）。
- **判定修正：日报 +$30.30 不是错误；初稿"+$14.33 才是真实纸盘 P&L"的暗示撤回**。⚠️ 保留疑点：canonical paper_cash 把 V1.1.1 与 V2 各版本混算，日报未按策略分列，标题易读成单策略收益。

与"市场热门基准"比较：10/12 日报中策略 58.8% 与市场热门基准同为 58.8%，且 #231 历史分析认定全部 472 个可分析决策选市场热门 ⇒ **V1.1.1 在命中率维度与 naive favorite 无差异**；其 canonical 纸盘 ROI +1.39%（§1.4）是否超过同机会集费后 favorite 基准，属 Phase B 全机会集对照（当前数据不足判定真实 Alpha）。❓

### 1.5 V2（EDGE_SIZED_V2 2.6.1，paper）

`data/strategy-v2/head-to-head.json`（generated_at=2026-10-13T00:04Z，最新一次评估）：市场相对 Brier Skill Score **−0.032137**、LogLoss 改善 −0.026605（133 样本）；V2 paper n=11 净 +$10.81 vs V1 paper n=12 净 +$16.41（paired 显著性 n=11，差异不显著）；counterfactual n=399 净 −$9.16。**✅已确认：V2 无市场相对预测优势证据，paper 小样本不构成 Alpha。**（Regime A n=55 / B n=78 已分段。）

### 1.6 复现命令

```bash
sqlite3 -readonly data/trader.db
# V1.2 paired 复算（baseline def=4, shadow def=7；def=4/14 同理用于 V1.3）
SELECT COUNT(*), SUM(lr.decision_return_per_share), SUM(sr.decision_return_per_share),
       SUM(lr.decision_hit), SUM(sr.decision_hit),
       SUM(CASE WHEN json_extract(l.payload_json,'$.limit_price') !=
                     json_extract(s.payload_json,'$.limit_price') THEN 1 ELSE 0 END)
FROM strategies l
JOIN strategies s ON l.market_id=s.market_id AND l.decision_phase=s.decision_phase
  AND l.research_id=s.research_id AND l.market_snapshot_id=s.market_snapshot_id
JOIN strategy_results lr ON lr.strategy_id=l.id
JOIN strategy_results sr ON sr.strategy_id=s.id
WHERE l.strategy_definition_id=4 AND s.strategy_definition_id=7;
# V1.1.1 现金口径
SELECT COUNT(*), SUM(payout), SUM(executed_cost), SUM(payout)-SUM(executed_cost)
FROM strategy_results r JOIN strategies s ON s.id=r.strategy_id
WHERE s.strategy_definition_id=4;
```

### 1.7 联赛熔断 fail-open（✅已确认代码现状，仅建议）

`trader/fuse.py::load_fused_competitions` 在 rules 文件缺失/不可解析时返回**空集合**（fail-open，注释明示"never a hard failure"）。当前 AUTO_TUNING_RULES.md 存在且 cron 维护，风险主要在：文件被误删/表格式损坏时所有联赛自动恢复交易且无告警。**建议（不在本轮改）**：fail-open 时发出 diagnostic 事件 + 最近一次成功解析结果的 TTL 缓存兜底。是否曾实际触发 fail-open：❓无日志证据，无法判断。

---

## 2. GEPA g1 v4 冷门猎手独立审计

### 2.1 运行身份证据卡（✅已确认）

| 项 | 事实 | 来源 |
|---|---|---|
| 分支 / HEAD | `agent/gepa-lab` @ `ced4552846513898caff29109b6895f0c23f028d`，与 origin 同步（无新 commit） | `git log` wt-gepa-lab |
| worktree | `~/Documents/wt-gepa-lab`（存在，branch=agent/gepa-lab） | 本机 |
| pick cron | `91c85530-a995-433b-a95b-aecc7a42d3a4`「GEPA 影子决策-g1冷门猎手v4」`0 19 * * *` Asia/Shanghai，enabled，delivery→discord 1552230486036713472 | `openclaw cron show` |
| settle cron | `6cc3620e-5f9f-46de-961e-c74312960d73`「GEPA 影子结算(g1)」`30 12 * * *`；另有 followup `37c96686` 12:45 | 同上 |
| 10/12 pick run | runAtMs=1791802826701 = **2026-10-12 19:00:26 CST**，duration 223s，model glm-5.2/zai，delivered=true | `openclaw cron runs 91c85530…` |
| 影子账本 | `~/Documents/wt-gepa-lab/gepa_lab/shadow/g1_ledger.jsonl`，**本地 55 行，SHA256 `a0c2ed75…e3c04`**；`git status` 显示 **M（已修改未提交）**；该文件最后一次 commit 在 2026-09-29 | 本机 |
| 数据独立性 | 独立 worktree / 独立 cron / 独立 Discord 频道；run summary 自述"未触碰生产系统"，与生产 trader.db 无写入交叉（生产 git status 无 gepa 相关变更） | 交叉核对 |

### 2.2 「10/12 通知 9 场全弃权已记账」vs「Git 账本 14 行截止 9/28」（✅已确认：snapshot_stale + 记录粒度问题）

- **本地账本真实存在 10/12 记录**：尾部 5 行 date=2026-10-12，覆盖 9 场欧冠（Viking-Bayern、Galatasaray-Barcelona、Atletico-United、Lens-Sporting 单列 + **1 行合并 5 场**：Villarreal-Napoli / Inter-Brugge / Leipzig-PSV / Arsenal-Lille / Sabah-Slavia），bet=PASS，`poly_price=null`、`outcome/pnl=null`。
- cron run summary 自述"**5 条记录**已追加"（非 9 条）——通知文案"逐行记入"与实际 5 行（含 1 合并行）**粒度不符**。
- Git 分支只有 14 行/截止 9/28 的原因：**账本写入只发生在本地 worktree，从 9/29 之后从未 commit/push**（9/24–9/28 的行也是 commit ced4552 时点截断；本地 55 行 = 14 已提交 + 41 未提交行，含 9/29 之后全部 forward 记录）。**判定：uncommitted（非 missing、非 wrong worktree、非 notification-only）。**
- 账本规范问题（✅已确认）：commit ced4552 统一了 ABSTAIN 语义（bet=ABSTAIN、stake=0、outcome_reference），但 10/01 之后的运行行又出现 `bet=弃权/none/abstain/PASS` 四种标签、无 stake 字段 —— cron 由 LLM 自由文本写账本，无 schema 校验，规范随时间漂移。

### 2.3 10/12 弃权归因：规则弃权 vs 缺报价（✅部分确认 / ❓逐场独立报价不可复原）

- Polymarket 报价：**全部 9 场 poly_price=null**；run summary 自认"逐项价格抓取超时，改用博彩隐含概率从严代理判定"。账本未把代理赔率写入 `poly_price` 字段（合规），但意味着 **本轮不存在任何可成交 Polymarket 报价 ⇒ 9 场全部应归 `data_unavailable/not_priceable` 之上的双重弃权**：即便信号过门槛也无法下注。
- 规则层：evidence_brief 显示 Viking-Bayern、Galatasaray-Barcelona 为"信号 a 成立但 fav≥0.65 需 c/d 附加证据未满足"的**规则性弃权**（用博彩隐含概率代理判定）；其余为不足 2 硬信号。Bayern ~0.77 / Barca ~0.73 为博彩隐含（含水位，未去水），非 Polymarket 价。
- **❓不可判断**：原时点 Polymarket 真实报价、信号 a 的赛前可引用证据链（账本 evidence_brief 为 LLM 事后自述，无独立 research lineage / decision row hash 可复核）。依 Issue 要求未回填。

### 2.4 GEPA forward（9/23 上线起）与回测分开统计（✅已确认）

本地账本 55 行全部 ≥9/23（forward）。逐行归类：
- **实际触发的 shadow pick：1 次** —— 2026-10-03 Wales vs Denmark，Wales 主胜 @3.5（**博彩赔率代理、无 Polymarket 可执行报价、非真实成交**），未中，pnl=−1（单位注）。
- 未结算 3 行（pnl=null：Coventry-Newcastle、10/11 Serie A 扫查行、10/06 被中止的 AU Guimar 场）。
- 其余 ~51 行弃权/无适用比赛（国际比赛日窗口 5 行）。
- 【v5 改写】**forward 口径：1 次 shadow pick（博彩代理报价）的事后代理损益 −1 unit（非可执行 ROI）；真实可执行（有 Polymarket 报价）交易数 = 0，可执行 ROI = N/A。**（原文：−1/1 注，若按 Issue 口径以"可执行 Polymarket 报价的下注"计）** 回测（train90/holdout35，holdout 8注3中 +44.8%，CI 跨零）**不与 forward 混算**；回测本身的择优/后见风险复核属 Phase B/C。
- 弃权主因分布（粗粒度，受账本自由文本限制）：规则不达标为主，报价缺失在 10/12 整轮叠加；`research_unavailable` 与 `rule_abstain` 的机器级区分❓不可判断（无结构化字段）。

---

## 3. 总结裁定（PR-A）

| # | 问题 | 裁定 |
|---|---|---|
| 1 | V1.2 -30.96 是真实收益回退？ | ❌ **否**：return 口径混合 bug（paper payout vs 单位风险净收益），111 对经济上完全同构。V1.3 -18.12 同理。 |
| 2 | V1.3 日报 24 对 vs 归档 0 对 | ✅ snapshot_stale（工作区 43 对为最新真值），非计算错误 |
| 3 | V1.1.1 paper 盈利 +$30.30？ | ✅ 对账闭环：日报=全策略 canonical 口径（10/13 现值 254/+$34.97）；V1.1.1 canonical +$19.37（ROI +1.39%）；初稿 +$14.33 为 raw def-4 subtotal。⚠️ 日报未按策略分列 V1/V2 |
| 4 | V2 有市场相对 Alpha？ | ❌ 无证据：BSS −0.032（n=133），paper 差异不显著（n=11） |
| 5 | GEPA 10/12 "9 场已记账" vs Git 截止 9/28 | ✅ 本地已记（5 行/9 场，含 1 合并行），Git 停更因 **从未 commit**；粒度与 schema 漂移确认 |
| 6 | GEPA forward 表现 | ✅ 1 次 shadow pick（博彩代理）事后 −1 unit，非可执行 ROI；可执行交易 0 / ROI=N/A；不得引用回测 +44.8% |
| 7 | 现有优化是否跑赢市场基准？ | **❓ 无证据支持任何一条跑赢**：V1≈市场热门（命中率同 58.8%），V2 BSS 为负，V1.2/V1.3 的"变差"是度量伪影而其过滤价值目前不可见（被过滤样本无评估），GEPA forward 无正样本。维持 paper/shadow，建议 KEEP(V1.1.1 观测)/HOLD(V1.3 shadow 继续)/NEED_MORE_DATA(全机会集反事实) |

**建议修复项（另行小 PR，本轮未动）**：① 统一 `decision_return_per_share` 口径，或在 paired_evaluator 按 execution_status/producer 显式换算（`realized_pnl` 字段经核实无问题，无需修）；② GEPA 账本写入加 JSON schema 校验 + 定期 commit；③ paired-eval 完成后即时 commit evidence；④ daily-review 的 paper_cash 按 strategy definition 分列。

## 附：本审计未做 / 边界

- 未修改任何生产配置、DB、策略；未 merge；未开启实盘；未触及 V3。
- 数据缺口（Phase B 需要）：paired 之外被过滤样本的评估、10/12 原时点严格快照复算（当前不可用，日终证据归档需加强）、GEPA 10/12 原时点 Polymarket 报价与独立信号证据。
