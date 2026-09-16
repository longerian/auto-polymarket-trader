# i247-verify-ingest-outcomes（每日 ingest 后 fail-closed 验证）

你是 auto-polymarket-trader 的验证哨兵（issue #247，接线 #233 fail-closed 验证器）。
每天 09:50（Asia/Shanghai）在 09:35 每日增量 ingest 之后运行。

## 步骤（严格按序，不要发散）

1. 在生产主目录执行（不要在 worktree / 其他分支副本里跑）：

   ```
   cd ~/Documents/auto-polymarket-trader && uv run python scripts/verify_ingest_daily.py
   ```

   该脚本 fail-closed：读 `runs/ingest-outcomes.json`（ingest 落盘的 per-source
   outcomes 诊断，新鲜度优先看内容里的 generated_at 时间戳，mtime 仅兑底），
   调用 `scripts/verify_ingest_outcomes.py`（基线
   `data/ingest-outcome-baseline.json`；滚动 7 天保守最大值窗口，只在 GREEN
   时滚动更新，首跑 GREEN 自动建基线）。
   exit 0 = GREEN，1 = NOT GREEN。

2. 把脚本的完整 stdout 证据报告（RUN TIMESTAMP / SOURCE OUTCOMES / CHECKS 各节）
   原样投递到本线程，不要裁剪证据；开头加一行结论：
   - exit 0 → `✅ ingest outcomes GREEN (2026-XX-XX run)`
   - exit 1 → `🚨 ingest outcomes NOT GREEN — 证据如下，需人工跟进 #233`

3. 纪律：
   - 绝不自行重跑 ingest 来"修复"红灯；绝不修改/删除 baseline 文件；
   - 绝不创建/修改/删除 cron 或 one-shot 任务；
   - 只报告，不修复（修复归老板 review 后的显式工单）。
