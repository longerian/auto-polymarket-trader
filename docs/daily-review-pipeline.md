# Daily Review Pipeline — Cron 编排契约（issue #322 根治）

## 背景

21:00 每日复盘 cron（OpenClaw job `dec9d961`）在 2026-09-22..09-27 反复失败/不落盘
（#322）：隔离会话内的 LLM 临场拼装多步链式 shell——内联 `python - <<EOF`
heredoc、`for f in runs/*.json` 循环、`&&` 链式命令——要么被 exec 安全模型
拒绝，要么撑爆 1200s run budget。既有 #297 artifact verifier 只能事后发现
"没落盘"，不能阻止失败本身。

**裁定**：复盘的机械步骤全部固化为确定性脚本入口；LLM 编排层只负责调用该
单一入口 + 阅读产物 + 填写占位段落，**禁止临场内联 python / 循环 / 链式命令**。

## 唯一入口

```
python scripts/daily_review_pipeline.py --date YYYY-MM-DD
```

脚本确定性完成（无 LLM、无网络、除报告骨架外只读）：

1. 结算窗口统计：北京时间 `[date 00:00, date+1 00:00)` 内 `strategy_results`
   新 resolved 行（market_id / decision_hit / execution_status / realized_pnl /
   resolved_at），raw ledger 视图；
2. canonical 累计统计：直接复用 `trader.performance_query.performance_summary`
   （SCOPE_FINAL canonical 投影，distinct markets / 命中率，issue #82 口径，
   与 `performance-summary --json` CLI 完全一致）；
3. Hindsight pending 清单：只读 `memory/data-assets/hindsight-gaps/state.json`
   的 `pending` 数组（#250 区域；缺失/损坏只记 error 字段，不阻塞）；
4. 日报骨架：`memory/reviews/YYYY-MM-DD_daily.md`，统计段落已填，
   归因/调优段落为 `<!-- LLM:FILL:... -->` 占位标记。

### 参数与退出码（fail-closed）

| 参数 | 说明 |
|---|---|
| `--date` | 复盘日期（默认今天，Asia/Shanghai） |
| `--db` | trader DB（默认 `AUTO_POLYMARKET_DB_PATH` 或 `data/trader.db`，只读打开） |
| `--out PATH` | 结构化 JSON 落盘（stdout 始终输出同一份 JSON） |
| `--force` | 覆盖已存在的日报（默认跳过 → `SKIPPED_EXISTING`，幂等） |
| `--dry-run` | 只打印，不写任何文件（日报、--out、目录都不写） |

| 退出码 | status | 含义 |
|---|---|---|
| 0 | `OK` | 成功（含结算日有数据） |
| 0 | `NO_DATA` | 空窗日（0 结算是合法结果，骨架照常产出） |
| 0 | `SKIPPED_EXISTING` | 日报已存在且未给 `--force` |
| 2 | `INPUT_ERROR` | `--date` 格式错误 |
| 3 | `DB_ERROR` | DB 缺失/不可读/损坏（**不写日报**——坏库不得伪装成空窗日）；亦为未预期异常的兜底状态（任何异常都输出结构化 JSON，退出码必在 0/2/3/4 内） |
| 4 | `WRITE_ERROR` | 落盘失败 |

落盘保证：日报与 `--out` JSON 均为 **tmp 文件 + `os.replace` 原子写**——写入中断
不会留下截断半成品，也就不会被 `SKIPPED_EXISTING` 幂等保护永久锁死；重跑即可
重新生成。

## LLM 编排层规则（cron prompt 必须遵守）

1. **只允许一次 exec 调用 `scripts/daily_review_pipeline.py`**（按需先
   `--dry-run` 验证），随后 `read` 日报骨架与 `--out` JSON；
2. 归因/调优叙述只写进日报骨架的 `<!-- LLM:FILL:... -->` 占位处（用文件
   编辑工具，不用 shell 改写）；
3. **禁止**临场内联 python/heredoc、`for` 循环扫 runs/、`&&`/`;` 链式命令——
   任何"脚本没覆盖的读数需求"应回来扩展本入口或新建议确定性脚本，而不是
   在 cron 会话里现拼 shell；
4. 脚本退出码非 0 时如实上报失败（fail-closed），不得把 `DB_ERROR` 叙述为
   "当日无结算"。
