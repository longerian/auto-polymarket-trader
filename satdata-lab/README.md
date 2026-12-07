# satdata-lab Phase 2 — PIT 快照 + 注入模板 + Pilot 回测（#422）

Run: `runs/satdata-lab/pilot-20261016T074409Z`（样本 n=20，分层按联赛，seed=422）
日期: 2026-10-16 · 分支 `agent/satdata-lab`（只读主仓 `data/`）

## 1. 实体解析（build_alias_map.py）

- 黄金集重算：settled ∩ T24 ∩ warehouse 五大联赛 = **161 场**（fixture 匹配率 99.4%），
  显著高于 #422 盘点的 97 场——原盘点受名称匹配率 34% 限制，本轮 token-fuzzy 匹配 +
  16 条人工勘误后 **队名匹配率 100%（96/96 个不同队名）**。
- 人工抽查 10 条均正确：Dortmund、Rennes、Santander、Strasbourg、Paris SG、
  Espanol(≠Barcelona)、Ath Bilbao(≠Ath Madrid)、Inter(≠Milan)、Man City(≠Man United)、
  Leverkusen。勘误表在脚本 `MANUAL_OVERRIDES` 中可审计。
- 其中 97 场有 forecast_ledger A 组概率基线（V2 时代，2026-08-30 起）——与 #422 的
  "黄金 97" 精确重合，可作为 A/B 对照母集；161 场全集可用于 B 组独立扩容。

## 2. PIT 快照构建器（build_pit_snapshot.py）

- as_of = 开球前 24h；积分榜/近 10 场（含比分与射门、SOT）/H2H 近 5 次/Elo
  （final_score 全历史 9,205 场自算：赛季初 2/3 回归 + K=20·进球差系数滚动更新，
  主场优势 +65）。
- **构建成功率 161/161 = 100%**；泄漏扫描 0 违规（fail-closed：任何 recent/H2H
  `played_at`+2h ≥ as_of、目标 fixture 重复出现、积分场次与可见集不一致 → exit 1）。
- 修复了 final_score 每 fixture 多条观测导致的重复（按 fixture 去重取最新）。
- 伤停/首发/停赛一律标 `unavailable`（与当时真实可观测一致，不伪造）。

## 3. 注入模板（inject_template.py）

market-blind：Elo、积分榜窗口、近 10 场、H2H、team news 全部为赛前事实；
**无任何市场价格/赔率字段**。每场渲染为 `.prompt.txt`。

## 4. Pilot 回测（run_pilot.py → score_pilot.py）

- 20 场从 97 场 A 基线母集按联赛分层抽样（bun/epl/fl1/lal/sea 各 4 场）。
- **模型偏差声明**：A 组由 Kimi CLI agent 产生；本轮 Kimi coding 配额耗尽
  （`access_terminated_error: monthly usage limit`），B 组由 OpenClaw 会话模型
  **glm-5.2** 从 PIT 快照 market-blind 推理（predictions_b.json 含逐场理由）。
  → A/B 差异同时含「数据供给」与「模型」两个变量，结论需在模型对齐后复核。
- 结果（n=20，Brier 越低越好）：

| 组 | Brier | LogLoss | Top-pick 命中 |
|---|---|---|---|
| A（当时研究回放） | 0.4982 | 0.8637 | 65% |
| **B（结构化饱和）** | **0.4829** | **0.8400** | 65% |
| 市场隐含 (q_mid) | 0.4638 | 0.8106 | 65% |

- B − A paired Brier 均值 = **−0.0153**（B 略优）；B − 市场 = +0.0191（仍逊于市场，
  属预期：无市场信息的预测难以稳定跑赢收盘 mid）。逐场明细见
  `runs/satdata-lab/pilot-20261016T074409Z/per_match.json`。

## 遇到的问题

1. 顶层 `data/football.db`、`ledgers.db` 为 0 字节空壳，真实库在
   `data/football/football.db` 与 `data/strategy-v2/ledgers.db`。
2. trader.db 为 WAL，`mode=ro` 打不开，改用 `immutable=1` 只读。
3. final_score 观测行重复（42,871 行 / 9,205 fixture）。
4. Kimi 配额耗尽 → B 组模型替换为 glm-5.2（已声明偏差）。
5. 快照 `_meta.visible_matches_used` 全量 9k+，单场 ~10KB，规模可控。

## 下一步建议

1. **模型对齐复跑**：Kimi 配额恢复后（或改用 Moonshot 按量端点）用同模型重跑 B 组
   20 场，剔除模型混杂变量；再扩到全 97 场。
2. B 组加入 xG/forecast 观测（warehouse 有 504 场，2025-08 起）与 clubelo 对照校验自算 Elo。
3. 伤停数据补源（api-football 付费档 / footystats）后再做一轮消融。
4. n≥30 后接入 #231 四 Gate 记分卡口径（paired Brier 检验、校准曲线）。
5. 用 161 场全集（无 A 基线的 64 场）做 B 组独立样本扩容验证。

## 复现

```bash
python3 satdata-lab/build_alias_map.py       # alias + golden set + 匹配率
python3 satdata-lab/build_pit_snapshot.py    # 161 份 PIT 快照 + 泄漏扫描（fail-closed）
python3 satdata-lab/run_pilot.py             # 分层抽样 20 场 + 渲染 prompt
#   （B 组预测：predictions_b.json，由会话模型 market-blind 产出）
python3 satdata-lab/score_pilot.py runs/satdata-lab/<RUN_ID>
```
