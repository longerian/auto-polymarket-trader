# Agent Evals

轻量、离线优先的 Agent 评测目录。完整设计见：
`docs/evals/2026-08-09-agent-eval-engineering.md`。

## Smoke suite

```bash
python scripts/run_agent_evals.py trace \
  --cases evals/datasets/smoke.json \
  --traces evals/fixtures/smoke_traces.json
```

## Production DB replay

单个 workflow：

```bash
python scripts/run_agent_evals.py production \
  --db data/trader.db \
  --workflow wf-20260809T000000Z
```

最近 10 个 workflow：

```bash
python scripts/run_agent_evals.py production --db data/trader.db --limit 10
```

JSON 输出：

```bash
python scripts/run_agent_evals.py production \
  --db data/trader.db \
  --limit 10 \
  --json
```

所有 production replay 都是只读操作。

## 规则

- 真实事故修复时，同时补一个 regression case。
- 能用代码 grader 的规则不要使用 LLM judge。
- 不根据最终赛果直接判定 Agent 研究正确与否。
- 不允许通过删除失败 case 或降低阈值来“提升” Eval 分数。
