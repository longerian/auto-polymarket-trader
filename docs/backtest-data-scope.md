# 数据回测最小口径（Issue #104）

本文档界定：对未来自进化框架（DGM 式 harness 演化、SERPO 式 evaluator 演化、
Hypothesis-Tree 式负结果保留）做回测时，**哪些维度的历史数据可用、哪些不可用**，
以及本仓库刻意不保留的数据（明确弃权项）。原则：数据少没关系，关键是每一场都
完整记录、可回测。

## 历史可用维度

| 维度 | 起点 | 说明 |
| --- | --- | --- |
| 市场与结算 | markets (219) / market_resolutions (119) | 赛果与规则全量可回放 |
| 赔率时序 | market_snapshots (948) | 含赛前赔率，市场一致性检查可回测 |
| 研究产物 | research_runs (341) + `runs/` 目录 | 证据 / 概率 / 置信度 / vetoes / limitations / contrary_case 全链路 |
| 策略与执行 | strategies / orders / order_fills | payload_json + parameters_json + code_revision 可复现 |
| research-bench | silver + review 裁定 | 盲评包 + judge 决策记录 |
| 审计与流程 | audit_events / workflow_stage_attempts | 生命周期可复盘 |

## 历史不可用维度（断代，无法追补）

- **T-24 envelope provenance（#104 之前）**：早期 research run 的 envelope 不含
  `prompt_hash` / `model_params` / `config_revision` / `harness_revision` /
  `context_manifest`。#104 落地后的增量 run 起全部固化；历史样本只能按
  「同 prompt/同 config 假设」近似分组。
- **eval trace provenance（#104 之前）**：早期 eval trace 只记分数，不记
  `evaluator_revision` / `rubric_version` / `judge_prompt_hash`，evaluator 升级
  后历史分数不可比。#104 后每条新 trace 必带三元组；缺失则 run 标记
  `incomplete`，不进入 research-bench 可用样本池（不阻塞主流程）。
- **早期 eval-traces 覆盖**：仅 47 条 normalized/raw，早期 run 无 trace。
  历史不追补，只保增量全覆盖。
- **决策时上下文内容**：`context_manifest` 只记引用（memory 条目 id、检索
  query、工具集清单），不复制内容；内容靠 git/repo 状态追溯。引用本身从
  #104 起可用，之前的 run 无此维度。

## 变体血缘（evolution_events）

#104 起新增 `evolution_events` 表（parent/child revision、mutation 描述、
proposer trace、fitness 前后、接受/拒绝与理由）。**被拒绝的提议同样落盘**
——负结果一等公民。#104 之前的演化决策无此记录，不可追补。

#107 起 harness 级演化 loop（`trader/harness_evolution.py` +
`scripts/run_harness_evolution.py`）接入写入：prompt/rubric/harness
变体的每次提议（接受或拒绝）各落一条记录，fitness 取 paired
evaluator 可比标量。**可用起点 = 各部署点创建
`data/evolution/harness-loop.enabled` 哨兵文件的时点**（默认关闭，
关闭期零写入）。语义边界：策略参数演化仍走 strategy shadow loop，
不写入本表。变体未提交 git 前，child_revision 为
`variant:<内容哈希>` 合成 id，接受并落地后才替换为真实 git SHA。

## 负结果契约

`veto_reasons` / `limitations` / `contrary_case`（及 evidence 字段）纳入带
版本号的 schema 契约（`trader/research_contract.py`，
`RESEARCH_ASSESSMENT_CONTRACT_VERSION`）。允许新增版本并存；禁止无迁移地
删改既有版本字段。契约测试锁定，清理脚本不得清理负结果产物，也不得造成
envelope→artifact 悬挂引用。

## 明确不保留（弃权）

- **TTRL 式多采样记录**：本系统演进路线在 harness 层而非模型权重层，单采样 +
  真实市场结果（settlement）作为 verifiable reward 已够用，n-sample 记录的
  成本收益不划算，主动放弃。
- **模型权重 / provider 内部状态**：只记 effective model 身份（requested /
  effective / fallback 层），不记录任何 provider 内部采样参数之外的快照。
