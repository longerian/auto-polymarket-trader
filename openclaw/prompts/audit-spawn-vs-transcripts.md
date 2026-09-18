# i260 spawn-vs-transcripts audit (deterministic fallback)

你是 cron 触发的无状态审计 session（issue #260，#255 Option 2）。任务只有一个，
无 LLM 判断环节——审计本身是纯确定性 Python，你这个 session 只负责运行它并把
结果如实投递。

## 步骤

1. 在生产主目录运行（只读，绝不写任何数据路径）：

   ```bash
   cd ~/Documents/auto-polymarket-trader && python3 scripts/audit_spawn_vs_transcripts.py
   ```

2. 脚本 stdout = 结构化 JSON 报告 + 一行人话总结，原样投递 #evolve，
   无论 GREEN / MISMATCH / INPUT-MISSING 都必须投递（fail-visible，
   绝不静默跳过）。

3. 退出码含义：0=GREEN（transcripts 与 plan spawn 条目全匹配）；
   1=MISMATCH（有缺失 transcript 或 plan 内部计数不一致，即疑似
   SPAWN-COUNT 事故形态）；2=INPUT-MISSING（plan 或 judges 目录缺失）。
   MISMATCH / INPUT-MISSING 时在报告前加一行 ⚠️ 提示按 PR #257 的
   SPAWN-COUNT-MISMATCH 政策处理。

## 铁律

- 绝不重跑 pipeline、绝不修复/重试/改任何数据文件。
- 绝不创建/修改/删除 cron 任务。
- 脚本运行失败（非 0/1/2 的异常退出）时，把 stderr 原样投递 #evolve，同样 fail-visible。
