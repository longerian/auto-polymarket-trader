# PR-D2 设计稿 — #302 域内经验提炼器（hindsight → domain_insight）

状态：待用户终审（2026-09-22 出稿）
基线：master@8bfb83f（PR #303 / PR-D1 已合并）

## 1. 目标与边界

- PR-D2 只做「提炼」：从赛后复盘归因产物生成 domain_insight lesson 并入 registry。
- 不做「注入」——注入到 V2 研究 prompt 属 PR-D3，本 PR 不碰 injection.py 的研究侧路径。
- 不新增数据 ingest：xG 等库内观测（feature_observations）只作旁证引用，不新立案。

## 2. 输入源（全部只读）

1. 已结算 V2 样本（ledgers.db settled 行，canonical 口径，剔除 duplicate 标记行）
2. 21:00 复盘 cron 的 case 归因产物（dual-judge / hindsight attribution JSON）
3. 库内旁证：feature_observations（xG 等）、fixtures/observations，仅作为 evidence_chain 的 match_data 级旁证
4. 禁止输入：决策时市场价格（hindsight 侧可见结果与结算，但 lesson statement 过市场词校验，保证注入侧 market-blind 不被污染）

## 3. 提炼管线（LLM 产出 + 确定性校验双层）

```
collect(settled cases + attribution) 
→ LLM distill（prompt 约束输出 DomainInsightHypothesis JSON）
→ 确定性校验层：
   1. pydantic schema（spec.py 既有结构，extra=forbid）
   2. domain_insight_contract_violation（词表 fail-closed：scene/direction/league/市场词）
   3. evidence_chain 完整性（pre/post claim_ref 可解析、source_reliability ∈ 词表）
→ registry.register 唯一入口（幂等）
   - 新指纹 → support_status=raw 新 lesson
   - 同指纹 → #269 supersede 链：evidence_chain 追加 + support 重算（SUPERSEDE_DELTA=0.05）
```

- LLM 只产结构化 JSON，不写自由文本字段越界；任何校验失败 → journal_domain_insight_drop 落 journal（已存在），fail-open 不阻塞复盘主链。
- xG 旁证：claim_ref 指向 feature_observations 行 hash，source_reliability=match_data（不可单独支撑）。

## 4. 挂载点与触发

- 挂载：独立 cron 错峰 21:40（经用户 2026-09-22 裁定，不挂复盘主链：复盘 600s 硬限有超时前科，两任务解耦——复盘 21:00 落盘归因产物，提炼 job 只读落盘文件，fail-open 互不影响）
- 复用 hindsight_v2.emit_v2_hindsight_lessons 的 regime 边界与 settled 取数模式，新增 domain 分支不改动统计类路径。

## 5. 验证与生命周期

- gate：scenario_cohort，n≥10（PR-D1 常量）；REFUTED 判定走 lower-tail binomial（PR-D1 P3-1 裁定沿用）
- 时效：180 天重验；team_profile 非空 90 天
- flag：新增 `domain_insight_distiller`，默认 OFF，shadow 模式先行（只落盘候选+校验报告，不 register），用户裁定后再开 ON

## 6. 交付标准

- 独立 worktree（git 铁律），分支 agent/i302-pr-d2-distiller
- 新增模块 trader/lessons/domain_distiller.py + 测试（hermetic，含 LLM mock、词表 fail-closed、fingerprint 去重、supersede 追加、journal drop）
- Draft PR → AI 独立 review → 用户终审，不自行 merge

## 7. 观察项（不在本 PR 范围）

- 词表覆盖率：首周统计 direction 长尾分布，决定是否扩词表（须显式 bump 常量）
- PR-D3 注入白名单与注入格式
