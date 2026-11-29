# Specialist Delegation Contract (Issue #77 Phase 1/2)

> 单一事实来源（single source of truth）：主 GLM orchestrator 向 Kimi K3
> specialist subagent 委派有界认知任务时，一律遵循本契约。
> `openclaw/prompts/scan-12h.md`（T-24 门控步骤）与
> `openclaw/prompts/daily-review.md`（3a Hindsight 委派）统一引用本文件。
> 本契约只控制 **cognition routing**，绝不改变 fail-closed、风险、
> scheduler/promotion/execution 权威边界。

## 0. 常量与模型引用

- specialist agent：`agentId = "polymarket-specialist"`
- K3 model ref：**`kimi/kimi-for-coding`**（provider=kimi，Kimi K2.8 Preview、
  Coding Plan 基础档、1M 上下文；2026-09-20 网关把 polymarket-specialist
  primary 从 `kimi/k3` 切换至此，Issue #287）
  - ref 由 `config.toml` `[k3_specialists].model_ref` 配置（schema 默认
    `kimi/kimi-for-coding`）；实际执行模型由 OpenClaw agent 配置决定
  - ⚠️ context 数字（262144 / 1M）只是 Kimi Coding Plan 的 context 上限，
    **不是模型名**；严禁在模型名上附加任何 context 大小后缀
  - context budget 按 262144 tokens 上限设计（envelope 契约不变）；上限不是目标
- GLM fallback：复用当前生产主 orchestrator 模型
  （权威 ref 见 `openclaw/model-task-mapping.md`，当前 zai/glm-5.2）；
  fallback 是 **turn-local** —— 下一个新 specialist task 仍从 K3 primary 开始
- 特性开关：`config.toml` `[k3_specialists]`（`enabled` 主开关默认
  `false`；`t24_research` / `hindsight_attribution` 级联开关仅在主开关
> 为 true 时生效）

## 1. 委派请求信封（每个 specialist task 必须显式携带）

| 字段 | 说明 |
|---|---|
| `task_id` | 本次委派唯一 ID（如 `<run>-t24-<candidate-key>`） |
| `phase` | 委派阶段（Phase 1 仅 `t24_research`） |
| `parent_run_id` / `workflow_id` | 父 run / workflow 标识（审计关联） |
| `subject_id` | 委派对象（T-24 = candidate key；1 candidate = 1 task） |
| `model_ref` | `[k3_specialists].model_ref`（默认 `kimi/kimi-for-coding`，specialist profile primary；**仅 ledger/审计元数据**，见下方 spawn 铁律，禁止作为 spawn 的 model 参数传递） |
| `reasoning_effort` | 本次任务的推理预算档位（显式声明，不默认） |
| `input_refs` | 最小充分输入清单（见 §2；引用路径，不内联全文） |
| `cutoff` / `deadline` | 决策 cutoff（kickoff−60s）与本次 task 的绝对 deadline |
| `time_budget` | 本次 task 时间预算（秒）；超时即 TIMED_OUT |
| `allowed_tools` | 见 §3（web search / fetch / read + 指定 output artifact 写入） |
| `forbidden_actions` | 见 §3 禁令清单（显式随信封下发） |
| `output_contract` | 人类可读输出描述（兼容保留；不再承担字段权威） |
| `output_schema_id` / `output_schema_version` / `output_schema_hash` | 机器可读契约标识（#108）：由 Pydantic `ResearchAssessment`
| | 自动生成的 JSON Schema projection 的 id/版本/哈希 |
| `output_schema` | **normative 机器可读契约**（#108）：产出物必须是能通过此
| | JSON Schema 校验的单个 JSON 对象；prompt 内不重复手抄字段文档 |
| `output_constraints` | **normative 字段**（#108 R1）：任务级输出约束，目前携带
| | `expected_market_id`（exact market_id binding——staged artifact 的
| | `market_id` 必须精确等于该值，否则 quarantine）。schema 本体（版本化、
| | 跨任务复用）无法携带 task-bound 值，故由本字段随信封下发 |
| `output_path` | 唯一允许写入的产物路径（**staging**）：
| | `runs/<RUN_ID>/research/.staging/<candidate-key>.json`（绝不直写权威
| | research 路径；由 orchestrator 验证后原子 promote，见 §4） |
| `authority_boundary` | specialist 无任何交易/配置/调度权限（见 §3） |
| `failure_semantics` | 本契约 §4/§5 的状态与 fallback 语义 |

## 2. 上下文隔离

- 只传入**最小充分上下文**：candidate identity（competition / kickoff /
  market question）、exact `market_id`、对应 research-brief 指引、research
  schema 与 hard rules、source ladder、decision cutoff、经过 must-check
  gate 过滤后与该 candidate 相关的 missing-signals、output_path。
- **绝不传入 parent session 的整个 transcript**；不把多场比赛的上下文
  混进同一 specialist task（1 candidate = 1 task 正是为此）。
- 262144 tokens 是**上限不是目标**：按需引用文件路径，不整页内联无关网页。

## 3. 工具权限与禁令

specialist **可用**：

- web search / web fetch（按 source ladder 与 research-brief）
- 读取仓库/运行目录文件（read-only）

检索预算纪律（Issue #545 B，2026-11-24 生产教训：两场委派子会话
无界膨胀至 178k-304k input tokens，产出晚于窗口被判超时）：

- 外部检索总计 **不超过 8 轮**（search+fetch 合计）；每轮优先取摘要，
  同一证据已有两条独立来源即停止检索，禁止「再查一下」式追加
- **禁止全文抓取大页面**：web fetch 只用于确认关键事实（伤停/首发/
  近况），页面超过约 2000 词时只记录要点，不重读
- 信封内 `feature_snapshot`（或 `feature_snapshot_pointer` 指向的快照
  文件，见 §3a）已含 PIT 结构化数据（Elo/近况/xG 等），
  **快照有的字段不再外部检索**，检索只补快照缺失且对判断关键的项
- 超预算未完成时：按现有证据输出研究 JSON 并在 limitations 里如实
  标注「检索预算耗尽」，这是合法终态；继续检索导致超窗才是违规

specialist **只允许写入**一个产物：信封指定的 `output_path`（staging 路径）。

`forbidden_actions`（显式随信封下发，违反即任务作废）：

- ❌ 执行任何交易相关命令：`daily-auto-execute`、`execute`、
  `daily-approve`、`cancel-all`、`preflight-live`、submit/cancel/replace/
  close/reprice 任何真实订单
- ❌ 任何配置变更：编辑 `config.toml`、策略定义、风险参数、
  feature flags
- ❌ promotion / lifecycle 相关：`submit_proposal.py`、
  `create_shadow_strategy.py`、promotion executor、lifecycle 变更
- ❌ scheduler 变更：创建/修改/删除任何 cron、one-shot、T-2 durable 行
  （`t2-dispatch` 只读检查除外，Phase 1 不委派 T-2）
- ❌ **spawning**：v1 禁止递归 spawn 任何 subagent / child agent
  （`GLM parent → K3 specialist` 一层为限，禁止 `K3 → child → …`）
- ❌ 写入 ledger/DB/checkpoint 之外的任何持久状态；secret 严禁出现在
  任何输入、输出、日志、报告里

## 3a. 快照文件指针（Issue #580 ②，v1s/v1l shadow 臂）

shadow 臂信封不内嵌全量 PIT 快照（全量内嵌曾超过 sessions_spawn
task 长度上限被截断，Issue #576）。信封携带 `feature_snapshot_pointer`
块（`path` / `sha256` / `size_bytes`），指向 staging 目录旁的一个快照
文件。specialist 侧 **fail-closed 消费契约**：

1. 读取 `path`（绝对路径）文件的原始字节；
2. 字节数必须等于 `size_bytes`；sha256 必须等于 `sha256`；
3. 任一不匹配/文件缺失/不可读 ⇒ **拒绝任务**：在输出或报告里如实
   说明校验失败，绝不基于不完整或未校验的数据继续，绝不凭空补齐
   缺失字段；
4. 校验通过后按 §2 同等纪律使用快照字段（快照有的字段不再外部检索）。

live v1.1.1 主链（无 experiment_arm）仍用内联 `feature_snapshot`，
契约不变。

## 4. 结果状态契约

```text
SPAWNED
  → COMPLETED_VALID      确定性验证通过（唯一可推进下游的状态）
  → COMPLETED_INVALID    产物存在但确定性验证失败
  → FAILED_PROVIDER      provider/quota/auth 等模型侧失败
  → TIMED_OUT            超出 time_budget / deadline
  → CANCELLED_DEADLINE   deadline 取消（如 T-2 风格截止不足）
```

- **只有 `COMPLETED_VALID` 可推进下游**；
- **staging → 验证 → promote（R1 修订）**：specialist 只写 staging 路径
  `runs/<RUN_ID>/research/.staging/<candidate-key>.json`；orchestrator 对
  staging 文件跑确定性验证（`trader.research.load_research`，等价
  `python scripts/openclaw_research.py --run <RUN_ID> --validate-only` 的
  同一权威），**只有通过验证才原子 promote（`os.replace`）到权威路径**
  `runs/<RUN_ID>/research/<candidate-key>.json`。权威路径因此永远只出现
  已验证产物——parseable 但 schema-invalid 的文件不可能进入
  `scan_batch_view` 的 `completed_keys` 破坏 pending/resume；
- 验证失败且无/用尽 semantic retry 预算时，**确定性删除/隔离 staging
  文件**（`trader.delegation.discard_staged_research`），candidate 保持
  pending，下一 occurrence 仍视其为未完成；
- **"subagent 说做完了" 不是 checkpoint**，staging 文件也不是——权威完成
  事实只有验证通过并 promote 后的 durable artifact（`completed` marker
  只在 promote 成功后写）。

## 5. 生命周期与 fallback 状态机（issue #77 amendment §4）

每个 candidate 的生命周期：

```text
1. 主 GLM 从 scan_batch 取 candidate（completed_keys 绝不重做）
2. 检查 deadline / batch 预算（batch ≤8、串行、一次 occurrence 一个 batch 不变）
3. 记 scan-note started marker
4. 构建信封 → spawn polymarket-specialist（K3 primary；**spawn 铁律：
   只指定 agentId，绝不传递显式 model 参数**——显式 model 会旁路
   agent profile 的 K3→GLM native fallback 链（Layer A），配额/限额
   报错时 `next=none` 直接 surface_error，无降级；实测验证见 #238）
5. 有界等待完成
6. 确定性验证 staging 产物（load_research）；通过 → 原子 promote 到权威路径
7a. valid（已 promote）→ 记 completed marker，继续下一 candidate
7b. invalid → §5 fallback 决策；最终 pending 时删除/隔离 staging 文件，
    候选不得标 completed
8. 全 batch 完成 → 重跑 daily-run 让 finalize 幂等覆盖
```

fallback 状态机（R1 修订：Layer A = spawn 内部的 OpenClaw native model
failover，**不是父 workflow 的 action**；父 workflow 只保留 semantic retry
与 fail-closed 两个动作）：

```text
K3 primary（spawn 内部）
  ├── K3 provider/quota/auth/timeout 类失败
  │     → GLM native fallback（Layer A：发生在 polymarket-specialist
  │       agent profile 内部，同一 specialist task，turn-local；下一个新
  │       task 仍先试 K3）
  │     → 成功：父收到正常 specialist result（requested=K3,
  │       effective=GLM，fallback_layer=native_provider）→ 照常进入
  │       确定性验证（不构成额外的父层 fallback）
  ├── native 链耗尽（K3+GLM 均失败，provider failure 冒泡到父 workflow）
  │     → 父不再启动任何 fallback spawn；candidate 保持 pending
  │       （fail-closed；T-2 风格截止不足尤其如此）
  └── 返回产物（staging）→ 确定性验证
        ├── valid → promote → COMPLETED_VALID
        └── invalid → 预算/deadline gate
              ├── 允许 且 尚未用过 → 恰好一次 GLM semantic retry
              │     （重试验证通过 → promote → COMPLETED_VALID；
              │       仍失败 → 删除/隔离 staging，candidate 保持 pending）
              └── 不允许/已用过 → 删除/隔离 staging，candidate 保持
                    pending（fail-closed）
```

- 每 task **至多一次** semantic retry；禁止 K3↔GLM 无限 ping-pong；
- 二者均失败 / 超时 / deadline 取消 → candidate 保持 pending，
  无 valid research = NO TRADE，下一 occurrence 从剩余集合续跑；
- fallback 决策使用确定性辅助：`trader.delegation.decide_fallback(...)`
  （bucket 分类 `classify_provider_failure`；`PROVIDER_FAILURE` 语义 =
  native 链已耗尽的 terminal 失败 → 恒为 pending fail-closed）。

## 6. 可观测性（delegation ledger）

每次委派（含 fallback 过程）追加一条非敏感 metadata 到
`runs/<RUN_ID>/delegations.jsonl`（Phase 1 本地 artifact，不写生产 DB 表）：

```text
task_id, phase, run_id/workflow_id, subject_id,
requested_model vs effective_model（分开记录！GLM fallback 不得计为 K3 结果）,
status, fallback_used, fallback_layer（none|native_provider|semantic_retry）,
fallback_reason（rate_limit|quota|billing|timeout|provider|auth|invalid_artifact）,
output_artifact, validation_result, error_class, resume_decision,
started_at, finished_at, elapsed_seconds
```

写入方式（任一）：

```bash
python scripts/openclaw_delegation.py --run <RUN_ID> --record-json '<JSON>'
python scripts/openclaw_delegation.py --run <RUN_ID> --record-file rec.json
```

（`DelegationRecord` 校验拒绝 secret-like 值；**严禁记录 API key、
Authorization 头或 reasoning traces**。）

汇总报告可简写执行状态，例如：

```text
K3 delegation: research 5/6 valid, 1 pending(provider timeout)
research: candidate=A model=K3 valid
research: candidate=B model=GLM fallback=K3_quota valid
research: candidate=C model=GLM fallback=K3_quota invalid → pending
```

---

## 7. Phase 2：hindsight_attribution 委派（issue #77）

Phase 1 全部契约（信封、上下文隔离、工具禁令、状态机、fallback 分层、
ledger、staging→验证→promote）对 Phase 2 同样适用，差异仅如下：

- `phase = "hindsight_attribution"`；`subject_id` = market_id（1 wrong
  market = 1 task）
- 调用方：`daily-review.md` 3a 步骤（batch ≤3、remaining >=180 预算守卫
  优先于委派决策，不在 specialist 内部执行）
- **结算事实确定性注入（#333）**：信封必须携带
  `python scripts/hindsight_envelope_facts.py --market-id <id>` 的
  stdout JSON 逐字块（winning_outcome/resolved_at/source，score 为
  可选字段、payload 无比分时省略）；任何非 0 退出码（exit 2 参数/DB
  错误、exit 3 无结算行）→ 不 spawn、market 留 pending。编排 LLM
  禁止手写任何 winning/赛果表述（9/27 4016640「实际 home 胜」幻觉、
  真实 draw 2-2 即手写事故）；specialist 以信封内该 JSON 块为
  结算事实唯一来源，归因不得依赖信封里的自然语言赛果描述
- **input_refs 消费契约（#347，evidence diff 必经通道）**：上述信封
  结算事实块同步携带 `input_refs` 对象（同一脚本 stdout 的一部分）：
  - `input_refs.research_artifact` 非空时：specialist **必须用 read 工具
    读取该仓库绝对路径**（沙盒内相对路径不可达，只能用绝对路径），
    从中取出决策时真实 `evidence[]`，执行四分类 evidence diff
    （未查|被淹没|源质量|观察；定义同 daily-review.md 3a 第 4 步），
    作为 `missing_signal_candidates[].evidence_diff_class` 与
    `original_evidence_ref` 的唯一依据；禁止凭记忆或想象填 diff 结果
  - `input_refs` 为 `null`（带 `input_refs_reason`）时：fail closed——
    evidence diff 不可做，禁止猜测/编造 artifact 路径或 evidence 内容，
    该市场只能归入 match_variance / post_decision_information 类别，
    并必须在 output summary 中注明
    「input_refs null（<reason>）：evidence diff 不可用」
  - specialist 不得重新搜索/推导 artifact 路径，不得用相对路径或
    自拼路径替代信封内的绝对路径（同 #341 沙盒逃生铁律）
- `output_path`（staging）：**必须使用编排层经
  `python scripts/hindsight_staging_lifecycle.py resolve --market-id <id>`
  确认的仓库绝对路径**（#341：2026-09-29 事故中相对路径
  `data/hindsight-gaps/.staging/<market_id>.json` 被 specialist 沙盒解析到
  `~/.openclaw/workspace-polymarket-specialist/...`，staging 滞留沙盒、
  永远无法 promote）。信封里禁止出现任何 repo 相对 staging 路径；
  specialist 写入后必须用 read 工具回读该绝对路径自检文件确实存在
  （路径断言：回读 ENOENT = 任务未完成，禁止上报成功）
- `output_contract`：结构化归因产物 —— `market_id`、四分类之一
  `attribution_class`（research_gap | execution_of_known_risk |
  match_variance | post_decision_information）、非空
  `post_match_evidence[]`（每条含 **post_match_claim /
  post_match_source_url / post_match_source_name / post_match_source_type**
  （official_club|coach_presser|player_interview|official_match_report|
  professional_media|beat_reporter|tactical_analysis|match_data）**
  / post_match_published_at / reliability_note**，字段名与
  `docs/missing-signals-schema.md` 及 validator 的 canonical 命名一致，
  不得使用无前缀简写。**所有时间戳字段（含
  post_match_published_at）必须是 tz-aware ISO-8601：
  `YYYY-MM-DDTHH:MM:SSZ` 或带 `±HH:MM` 偏移**（issue #383 契约：
  正例 `2026-09-20T17:30:00Z`、`2026-09-20T19:30:00+02:00`；反例
  date-only `"2026-09-20"`、无时区 `"2026-09-20T17:30:00"`——
  两者都会被 check 侧预校验点名拒收、promote 侧 fail-closed 拒绝，
  10/11 市场 4319490 即 date-only 事故）**）、`missing_signal_candidates[]`（**仅
  research_gap 类允许且必须非空**；其他三类必须为空数组。每条必须含
  关联的 `post_match_claim`（必须在 post_match_evidence 中存在）、
  pre_match_source_url / pre_match_published_at / decision_cutoff_at /
  evidence_diff_class（未查|被淹没|源质量|观察）、以及
  `original_evidence_ref`（原 research artifact evidence[] 中对应条目的
  id/引用或明确的 "absent" 标记），且 pre_match_published_at <=
  decision_cutoff_at 可验证，否则整条 fail closed 不入登记表。两个
  时间戳同样必须 tz-aware（正例 `2026-09-20T17:30:00Z`；反例
  date-only `"2026-09-20"`、无时区 `"2026-09-20T17:30:00"`），naive
  时间戳直接拒绝）
- 确定性验证：`python scripts/hindsight_staging_lifecycle.py promote --market-id <id>`
  （内部即 `trader.delegation.promote_hindsight_attribution`：先
  `validate_hindsight_attribution` 再原子 promote 到
  `data/hindsight-gaps/attributions/<market_id>.json`）；编排层禁止手工
  拼 shell 做 validate/promote，只允许跑该脚本入口（#338 同模式）
- **写入前自检（#456，specialist 义务，写 staging 之前的最后一道闸）**：
  落盘前 specialist 必须对即将写入的 JSON 做**本地静态自检**，不合格
  先自纠、纠不完如实上报失败，禁止把违规产物写进 staging 等编排层
  validator 事后拦截（每案会 burn 两轮重试预算后 fail-closed）：
  1. `json.loads` 解析通过（无裸尾逗号/单引号/注释）；
  2. 必填结构齐全：`market_id`、`attribution_class` 为四枚举之一、
     `post_match_evidence[]` 非空且每条六个必填字段全在
     （claim/url/name/source_type/published_at/reliability_note）；
  3. 枚举自查：`post_match_source_type` 必须命中八枚举
     （official_club|coach_presser|player_interview|official_match_report|
     professional_media|beat_reporter|tactical_analysis|match_data），
     **禁止自造自由文本**（#456 事故正例：填
     "pre-match preview (retrospectively validated...)" 被拒）；
     `evidence_diff_class` 必须命中 未查|被淹没|源质量|观察，
     **"research_gap" 不是合法值**（#456 事故正例）；
  4. 所有时间戳 tz-aware（`...Z` 或 `±HH:MM`），date-only / naive 拒写；
  5. `missing_signal_candidates` 仅 research_gap 类非空，其他三类为
     空数组。
  自检通过才允许写 staging；发现的问题（枚举拼错、时间戳 naive、
  旧版 schema 形状）一律在本地改完再写，**不得带病落盘**。
- 权威完成事实 = promote 后的 authoritative artifact；staging 不是
  checkpoint，验证失败且无 retry 预算 → `discard_staged_research`，
  market 保持 pending 留给下一次复盘 run


## 8. Phase 3 — Evolution Review delegation (issue #77 §7.4)

> 先由现有确定性脚本产生 authoritative evidence snapshot：
> `python scripts/run_evolution_review.py --db data/trader.db --config config.toml --output data/evolution/evidence-latest.json`
> **只有 deterministic recommendation = evidence_sufficient（允许 further
> reasoning）时，GLM 才 spawn K3 evolution task。** 粒度契约：
> **1 authoritative evolution evidence snapshot = 1 K3 task**（不按比赛
> 拆——目标就是跨样本 pattern synthesis）。

### 信封（在 Phase 1 通用信封之上新增/覆盖）

- `phase = "evolution_review"`
- `task_id = <snapshot_id>-a<attempt>`（attempt 从 1 递增；与 ledger
  contract 一致，禁止在 spawn envelope 与 ledger row 使用两套 identity）
- 输入 = evidence snapshot 的 repo 相对路径 + proposal-generation.md
  的 StrategyProposal schema（#39）+ Phase 3 结构化 synthesis 字段契约
- specialist 只写 staging：
  `data/evolution/.staging/<snapshot_id>.json`

### 输出契约（staged envelope artifact）

staging 文件是一个 envelope（R1 5001882628 P1-1：promote 出去的
submittable artifact 必须是 exact canonical StrategyProposal，不得自建
schema）：

```json
{
  "snapshot_id": "<producer 内容哈希 snapshot id，禁止自造>",
  "synthesis": {
    "persistent_patterns": [{"description": "..."}],
    "known_confounders": ["..."],
    "expected_effect": "..."
  },
  "proposal": {
    ...exact canonical #39 StrategyProposal fields（extra="forbid"）...
  }
}
```

- `proposal` 内层：#39 StrategyProposal schema 全部必填字段，必须能被
  真实 `trader.proposal.StrategyProposal.model_validate()` 接受（多了
  任何 extra field 都会被拒）；`source` 必须为 `k3-evolution-specialist`
- **proposal schema v2（issue #215 §9）**：`proposal_schema_version`
  必须为 `2`（JSON 字面量 `"proposal_schema_version": 2`）。若 proposal
  依赖已验证经验，必须从 authoritative
  snapshot 的 `validated_lessons[].validation_ref` **逐字复制**
  `lesson_id / validation_id / validation_hash` 到
  `proposal.evidence.lesson_refs`（`expected_status: "supported"`）。
  `validated_lessons` 是唯一 lesson authority；
  `memory/patterns/lessons-learned.md` 仅人类视图，不得引用。预算
  验证器对每个 typed ref deterministic dereference，无 ref 的经验
  叙述 fail-closed。
- **`proposal.evidence.references` 必须精确包含
  `data/evolution/snapshots/<snapshot_id>.json`**（repo-relative 路径，
  即本 envelope 综合的 authoritative snapshot；validator 会
  deterministic reject 缺失该引用的 proposal——audit chain：
  proposal → immutable evidence）
- `snapshot_id`：只能取 `run_evolution_review.py` stderr 输出的
  identity（内容 SHA-256 派生），**禁止自行发明**——validator 会做
  content-hash binding：id 精确匹配 `evo-[0-9a-f]{16}`、snapshot 文件
  存在、且存储内容重算哈希必须重现同一 id
- `synthesis`：Phase 3 结构化字段（§7.4 K3 responsibility）——
  persistent_patterns[]（非空，每条含 description）、
  known_confounders[]、expected_effect
- envelope **禁止字段**（出现即 fail closed）：auto_promote / promote /
  lifecycle / threshold_weaken / skip_validation / force

### 编排层职责（main GLM）

1. 跑 deterministic `run_evolution_review.py` 产生 snapshot；
   recommendation != evidence_sufficient → 本 run 不 spawn，走既有路径
2. deterministic gate（同 Phase 1/2 模式）：
   `python -c "from trader.config import load_config; k = load_config().k3_specialists; print('evolution-k3-on' if k.enabled and k.evolution_review else 'evolution-k3-off')"`
   - `evolution-k3-off`（默认）→ 主 GLM 按既有 evolution-review.md 流程
     自己做 synthesis（legacy 路径，行为与 master 相同）
   - `evolution-k3-on` → 主 GLM 只做编排（不重复 synthesis cognition），
     spawn K3 生成 staged proposal
3. 编排层 `trader.delegation.validate_evolution_proposal` 确定性验证
   （含真实 StrategyProposal.model_validate + snapshot content-hash 绑定）→
   `promote_evolution_proposal` 原子 promote：写出 **canonical proposal
   JSON** 到 `data/evolution/k3-proposals/<snapshot_id>.json`（该文件即
   submit_proposal.py 的直接输入），成功后清理 staging
4. promote 后主 GLM 读取 promoted proposal，仍必须走既有提交防火墙：
   `python scripts/submit_proposal.py ... --dry-run` → 确认 → 实际提交
5. **绝不 auto promotion**；K3 failure → 本 run 无 proposal（§8.4），
   不降低 evidence threshold、不绕 validator

### ledger writer（确定性命令，绕过即违规）

- 每 task 一条 attempt row，经
  `python scripts/openclaw_delegation.py --evolution-snapshot <snapshot_id> --record-json '<JSON>'`
  写入 `data/evolution/delegations.jsonl`（append-only attempt ledger，
  task_id = `<snapshot_id>-a<attempt>`，attempt 从 1 递增；subject_id =
  snapshot_id；不得手写 JSONL 绕过 validator）

### forbidden_actions（Phase 3 新增显式项）

- ❌ direct `config.toml` edit
- ❌ lifecycle live / bypass one-active-shadow
- ❌ threshold weakening
- ❌ auto promotion（K3 = hypothesis generator，不是 strategy authority）


## 9. Phase 4 — T-2 selective K3 escalation (issue #77 §7.2)

> T-2 默认 GLM；K3 仅在 material ambiguity + deterministic deadline gate
> 通过后被 spawn，只解决**那一条** ambiguity。

### Escalation 前置（main GLM owns）

1. 明确识别 material ambiguity，且类别 ∈ §7.2 六类 taxonomy
   （key_absence_lineup_conflict / major_late_injury_suspension /
   lineup_ambiguity / coach_rotation_intent_unclear /
   must_check_unconfirmable / ranking_veto_source_conflict）
2. 确定性 deadline gate（`t2_escalation_gate`）：cutoff 由 durable
   T-2 job 的 kickoff 经 canonical `t2_usable_until()`（kickoff−60s）
   计算——**绝不允许 GLM 自填 cutoff**；要求
   `remaining_to_cutoff >= max(t2_k3_minimum_window_seconds,
   specialist_time_budget)` 且当前 tick 剩余预算 >= specialist
   time budget（窗口显式 config 契约，默认 900s；**不允许模型自行
   判断"来得及"**）。不足 → DO NOT SPAWN → 既有 fail-closed / no-trade
3. **确定性 ambiguity identity**：spawn 前生成
   `ambiguity_id = t2_ambiguity_id(market_id, ambiguity_class,
   question)`（market+class+归一化问题内容哈希，同 class 不同问题
   id 不同）；request/artifact/validator/promoted path/ledger 全链
   绑定同一 id
4. gate 通过才 spawn（agent profile 的 kimi/kimi-for-coding→zai/glm-5.2 native
   fallback 已由 2026-08-23 smoke 验证），并传入 bounded time budget

### 信封（在 Phase 1 通用信封之上）

- `phase = "t2_escalation"`
- `task_id = <ambiguity_id>-a<attempt>`（ambiguity_id 为确定性身份；
  ledger task_id 与 CLI 一致，subject_id = market_id，workflow_id =
  所属 T-2 workflow）
- 输入：market identity + 该条 ambiguity 的具体问题 + 期望证据格式 +
  source ladder 指引 + T-2 cutoff
- specialist 只写 staging：`data/t2-escalations/.staging/<market_id>/<ambiguity_id>.json`（与 trader.delegation.t2_staging_path() 一致）

### 输出契约（ambiguity-scoped resolution）

```json
{
  "market_id": "...",
  "ambiguity_id": "amb-<16hex>",
  "ambiguity_class": "lineup_ambiguity",
  "resolved": true,
  "resolution": {"summary": "...", "sources": [{"url": "...", "published_at": "...Z", "note": "..."}]}
}
```

（严格 allowlist schema：envelope 只允许 market_id/ambiguity_id/
ambiguity_class/resolved/resolution；resolution 只允许 summary/
sources；source 只允许 url/published_at/note——**任何其他字段
（含 approve_trade/no_trade/veto_reasons/recommendation 等 decision
字段，无论顶层还是嵌套）一律 extra=forbid fail closed**）

- `ambiguity_id` 必须等于被 escalate 的确定性身份（validator 会由
  market+class+question 重新 derive 比对；同 class 换问题必拒）
- `ambiguity_class` 必须等于被 escalate 的类别（validator 拒绝 scope widening）
- `resolved` 必须显式 boolean；false = ambiguity 仍开放（合法，主流程
  走 fail-closed）；true 时 summary 必须非空
- sources 每条带 url + timezone-aware published_at，且 published_at
  不得晚于 canonical cutoff（post-cutoff 证据必拒）
- **禁止任何 decision 字段（含嵌套，如 resolution.confidence/
  sources[].decision）**——validator 递归扫描；K3 不是 T-2 决策者；
  research JSON 唯一作者仍是主 GLM（防止 K3 fallback 到 GLM 后产生
  第二套 GLM cognition / 双写）

### 编排层职责

1. specialist 返回后、promote/consume 前 re-check cutoff
   （`t2_consume_gate`：now >= canonical cutoff → 不消费，fail closed）
2. validate_t2_resolution 确定性验证 → promote_t2_resolution 原子
   promote 到 `data/t2-escalations/resolutions/<market_id>/
   <ambiguity_id>.json`（主流程只消费本次 promote 返回的 exact
   path；不同 ambiguity/失败尝试不互相覆盖）
3. 主流程消费 resolution 后继续既有 T-2 决策链
4. 失败/超时（§8.5）→ 返回主流程 fail-closed，不无限 retry 越过 cutoff
5. ledger（确定性 writer，不得手写 JSONL）：
   `python scripts/openclaw_delegation.py --t2-escalation --t2-market
   <market_id> --t2-ambiguity-id <ambiguity_id> --t2-workflow
   <owning_workflow_id> --record-json '...'`
   → `data/t2-escalations/delegations.jsonl`（workflow_id 必填且必须
   等于所属 T-2 workflow，缺失/错误必拒）；requested=config 的 model_ref
   （默认 kimi/kimi-for-coding；历史行 kimi/k3 仍有效），
   effective=实际模型，fallback observability 复用既有 infrastructure

### 不改变

- SQLite T-2 authority（首版不为 K3 修改）
- trading cutoff / risk / scheduler / execution authority
- T-2 主路径（GLM 快速复核流程不变）

## 10. Phase 5 — Cross-model Judge（issue #77，default-off）

> 复用既有 dual_judge deterministic authority（blind packet / no-hindsight
> filtering / validation / Silver vs human-review），只补 OpenClaw isolated
> judge execution 层。Judge 是 eval/quality layer，绝不进入 trading
> authority。feature flag：`[k3_specialists] cross_model_judge = false`。

### Cross-model independence（核心契约，§4）

```text
cross_model_independent = effective_model_A != effective_model_B
```

- **按 effective model 判断，不是 requested model**：requested K3 native
  fallback 后 effective GLM 的 judge = GLM judge；两个 GLM judge 不是
  cross-model evidence → NO SILVER → review（insufficient-independent-judges）
- 严禁在模型名上附加任何 context-size 后缀等旧 RFC 写法（全仓库
  regression 禁止该字面量）；真实 profile：
  `kimi/kimi-for-coding`（primary）/ `zai/glm-5.2`（fallback）
- 绝不为了凑第二模型无限 retry/ping-pong

### Judge 隔离（§3）

- 两 judge 收到完全相同的 authoritative blind packet（同一
  `packet_hash`，由 `render_judge_envelope()` 生成）
- 不传 parent transcript / final score / realized PnL / closing price /
  post-cutoff evidence / 另一 judge 的输出
- judge_id 与 model identity 由 orchestrator 外部绑定（模型自报无效）
- 输出仅限现有 Judge JSON contract（case_id/label/confidence/
  material_evidence_ids/rationale）

### Provenance（§5）

每个 judge 记录（复用 delegation observability 模式）：case_id /
judge_id / session / requested_model / effective_model / fallback_used /
fallback_layer / fallback_reason / template_version / validation_result /
label / confidence / started_at / finished_at / elapsed_seconds。
不记 API key、不记 hidden reasoning；requested-K3-effective-GLM 归入
GLM/fallback bucket，不污染 K3 quality metrics。

### Adjudication 不变（§6）

现有语义保持：双有效 cross-model judge + same label + confidence>=0.75
+ structural pass → Silver；disagreement / low confidence / invalid /
hindsight leak / unknown evidence / structural fail / same effective
model / insufficient independent judges → human review。Gold promotion
仍 human-only，不降阈值。

### Bounded concurrency（§8）

显式 deterministic config（`judge_max_concurrent_cases` /
`judge_timeout_seconds` / `judge_overall_run_budget_seconds`），每 case
最多 1 K3 judge + 1 GLM judge，模型不得自定并发；quota/cooldown 复用
OpenClaw native provider behavior，不自建 billing tracker。

### Optimization = evidence only（§9）

`trader.cross_judge.summarize_phase_bench()` 产出 phase/model bench
summary（valid rate / agreement rate / label distribution / veto
precision-recall（truth available 时）/ latency p50-p95 / fallback rate /
effective-model usage / sample count）+ 非权威 recommendation（KEEP_K3 /
GLM_SUFFICIENT / NEED_MORE_DATA）。不自动改 config、不开 flag、不改
production routing。
