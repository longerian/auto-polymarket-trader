# Regime C 激活检查单（lesson_context_in_research promotion checklist）

> Issue #272 落地物。开启 `strategy_v2.lesson_context_in_research`（#253
> lesson-context 注入）= **regime C 生效**：V2 决策身份指纹
> （`ab_decision_config_revision`）改变 → frozen-snapshot 重新冻结——
> 等价于「切换模型版本」的正式手续。本检查单把开启前的手续固化为
> 可回归资产；**本文档本身不开启任何开关**。

配套工具：`scripts/check_regime_c_readiness.py`（**只读**——不写任何
文件、不翻任何 flag；输出结构化 checklist JSON + 人话摘要，逐项
PASS/FAIL/PENDING，全部 PASS 才输出 `PROMOTION_READY=true`）。

## 运行方式

```bash
python scripts/check_regime_c_readiness.py          # 摘要 + JSON
python scripts/check_regime_c_readiness.py --json   # 仅 JSON
```

退出码：`0` = 全绿可晋级；`1` = 有 FAIL/PENDING（未 ready）；
`2` = 硬拒绝（flag 已经是 ON——promotion 已发生或被绕过）。

## 检查项（脚本 ↔ 本文档一一对应）

| # | 检查项 | 判定 | 证据 | 谁来裁定 | 谁执行 |
|---|--------|------|------|----------|--------|
| 1 | `flag_lesson_context_off` | flag 当前必须 OFF；ON 即硬拒绝（退出码 2，后续项跳过） | `config.toml` 加载后的 `strategy_v2.lesson_context_in_research` | 用户 | 脚本（自动） |
| 2 | `registry_loadable` | #215 注册入口可用（`data/lesson-registry/lesson-events.jsonl` 存在且投影可构建）；**缺失**（路径不存在）= FAIL（`reason=registry_missing`）；**存在但校验失败/损坏** = FAIL（`reason=registry_tampered`）——两种 FAIL 原因机器可分，不混用；fail-open 会让每次注入退化为 unavailable，promotion 无意义 | registry 投影条目数 + 机器可读 reason | 用户（确认 registry 所在地） | 脚本（自动） |
| 3 | `registry_chain_healthy` | 事件哈希链整链校验通过 + #269 supersede 链无孤儿目标（`superseded_by` 必须指向存在的 lesson）；断链/篡改 = FAIL（`reason=registry_tampered`）、孤儿 = FAIL（`reason=supersede_orphan_targets`），均不崩溃 | `LessonRegistry._load_events` 整链重哈希 + 孤儿扫描 | 用户 | 脚本（自动） |
| 4 | `injectable_lesson_buckets` | 经 #253 market-blind 过滤后可注入 lesson 数，按 #271 canonical league 分桶 × support status（每桶含 `entries`/`injectable`/`by_support` 细分）；**可注入 ≥1 = PASS，0 = PENDING**（空处理无意义，先积累证据）——判定与声明严格一致 | 注入桶统计（含 by_support） | 用户 | 脚本（自动） |
| 5 | `delegation_provenance_stamped` | **近 14 天**（`RECENCY_WINDOW_DAYS`）delegation ledger 行带 #270 treatment provenance（`lesson_context_status != None`），且 OFF flag 下 lesson_off 对照组在自动积累（reason=`wiring_off`）；无记录 = PENDING；有记录但近 14 天无新时间戳记录 = PENDING（数据未积累，绝不 PASS） | `runs/*/delegations.jsonl` 分治疗统计（近期窗口内计数） | 用户 | 脚本（自动） |
| 6 | `hash_preview_changed` | 纯内存预演：当前身份哈希 vs flag-ON 影子哈希**必须不同**（相同 = flag 未参与决策身份，违反 #272 契约 = FAIL）。实现：`config.strategy_v2.model_copy(update=...)` 内存副本 + `ab_decision_config_revision`，**不改 config.py 默认值、不写任何文件** | 双哈希对比 + 重冻结消费方清单 | 用户 | 脚本（自动） |
| 7 | `domain_injectable_lessons` | #302 PR-D3：至少 1 条 SUPPORTED 且过 market-blind 投影的 domain_insight lesson（非 superseded）；0 条 = PENDING；scene/direction 词表覆盖只作观察项不作门槛 | 可注入 SUPPORTED domain lesson 计数 + 词表覆盖观测值 | 用户 | 脚本（自动） |
| 8 | `regime_b_conclusion_done` | #379 时序门：regime C 必须排在 Regime B（V1/V2 同卡四 Gate 对照）终审之后。两段式 fail-closed：(a) trader.db 中 edge-sized-v2 已结算 paper 样本 ≥30（不足/库不可读 = PENDING）；(b) `data/regime-b-conclusion.json` 存在且 `concluded=true`（**该文件仅由用户终裁后人工落盘，脚本/cron 永不写入**；缺失/false/损坏 = PENDING）。两项全过才 PASS | 样本计数（n/30）+ 终审标记状态 | 用户（终裁 + 落盘标记） | 脚本（只读自动） |

## Issue #272 原有三项 → 本检查单落点

### 1. 确认接受身份哈希变更与快照重冻结

- 脚本项 6 预演哈希差异，并列出将触发重冻结的消费方：
  - `runs/<RUN_ID>/frozen-snapshots.json` 的 `config_revision`——下一次
    finalize 以新身份重新冻结（新 run 开始）；
  - 进行中 run 的 retry 会走
    `trader.daily._verify_frozen_config_revision` fail-closed 拒绝
    （drift ≠ 静默重算）。
- **裁定**：用户在 PR/issue 里明示「接受身份切换与重冻结」后方可执行。
- **执行**：用户（或受用户委托的操作者）改 `config.toml`
  `lesson_context_in_research = true`——单行改动，无代码变更。

### 2. 与既有 V2 影子样本的连续性说明（身份切换点标注）

- 身份切换点 = flag 翻转后**首个 T-24 扫描的 delegation 时间戳**。
  影子样本统计以 `config_revision` 分段：旧哈希样本属 regime B，
  新哈希样本属 regime C；两段不可混合对比（等价模型版本切换）。
- 与 regime B 的先例一致（`research_regime_b_effective` +
  `[[research_regimes.boundaries]]`，#181 reporting-only SSOT）：
  regime C 生效后按仓库惯例在 `config.toml`
  `research_regimes.boundaries` 追加一条 `name = "C"` 边界（**追加，
  永不硬编码进代码**），note 写明「#253 lesson-context injection on
  (EDGE_SIZED_V2 x.y.z → x.(y+1).z)」。
- **裁定**：用户确认边界时刻与 note 文案。
- **执行**：操作者追加 boundary（config 单点改动）。

### 3. 复盘统计同步注意（lesson-on 前后分段，关联 #270）

- #270 的 treatment provenance（`lesson_context_status` /
  `lesson_context_reason` / `lesson_injected_count` /
  `lesson_league_canonical` / `lesson_excluded`）已保证分段自动成立：
  - flag OFF 期间（含现在）→ `lesson_off` 对照组自动积累
    （脚本项 5 即检查这一点）；
  - flag ON 后 → `lesson_on` 治疗组从零积累；
  - 早于 #270 stamping 的历史行 → `pre_wiring` 独立 cohort，永不混入。
- 分段报表：`scripts/run_lesson_retro_segments.py`（Phase A 脚手架，
  零样本段 `not_evaluated_n0`，无显著性断言）；Phase B 证据分析待
  样本积累后另行立项。
- **裁定**：Phase B 立项时机由用户依据分段样本量裁定。
- **执行**：脚本（自动）；Phase B 由后续 issue 承接。

## 执行顺序（promotion 当天）

1. `python scripts/check_regime_c_readiness.py` → 全绿
   `PROMOTION_READY=true`，输出存档（贴回 issue #272）。
2. 用户明示批准（检查单三项裁定落款）。
3. 改 `config.toml`：`[strategy_v2] lesson_context_in_research = true`
   + 追加 `[[research_regimes.boundaries]]` name="C"。
4. 下一次 daily cycle 即为新身份首个 T-24 扫描；用
   `run_lesson_retro_segments.py` 确认 `lesson_on` 治疗组开始积累。
5. 回帖 issue #272 记录切换时刻与新旧身份哈希。

## 契约

- flag 默认 OFF（`trader/config.py`），本文档/脚本**绝不**改变它。
- market-blind 不变：注入内容仍受 #253 白名单 + 价格词 scrub 约束。
- 脚本只读：不写任何文件；哈希预演为纯内存 `model_copy`。
