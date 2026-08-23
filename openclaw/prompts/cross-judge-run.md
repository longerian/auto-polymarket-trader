# Cross-model Judge Run（issue #77 Phase 5，default-off）

# 前置：仅人工/复盘显式触发；feature gate 必须先查
# ❌ 本 runbook 绝不进入 trading authority、不改 config/routing、不自动开启任何 flag

## Step 0 — deterministic feature gate

```bash
python -c "from trader.config import load_config; k = load_config().k3_specialists; print('cross-judge-on' if k.enabled and k.cross_model_judge else 'cross-judge-off')"
```

- `cross-judge-off`（默认）→ 本 runbook 不执行任何 judge spawn，直接结束
- `cross-judge-on` → 继续

## Step 1 — run plan（bounded，显式 config，模型不得自定）

```bash
python -c "from trader.config import load_config; from trader.cross_judge import validate_run_plan; k = load_config().k3_specialists; ok, reason = validate_run_plan(enabled=k.enabled and k.cross_model_judge, case_count=<N>, max_concurrent_cases=k.judge_max_concurrent_cases, judge_timeout_seconds=k.judge_timeout_seconds, overall_run_budget_seconds=k.judge_overall_run_budget_seconds); print(reason)"
```

超预算 → 缩 case 数或提预算后重跑；不得绕过。

## Step 2 — blind packet（双 judge 同一份）

```python
from trader.cross_judge import render_judge_envelope
envelope = render_judge_envelope(case, judge_id=..., requested_model=..., cutoff_at=...)
# envelope 含 packet_hash；两个 judge 的 envelope 除 judge_id/requested_model 外完全一致
```

## Step 3 — 双 isolated judge spawn（核心）

- **Judge A**：`sessions_spawn(agentId="polymarket-specialist", mode="run", model="kimi/k3")`
  — polymarket-specialist profile 已含 kimi/k3 → zai/glm-5.2 native fallback
- **Judge B**：`sessions_spawn(agentId="polymarket-specialist", mode="run", model="zai/glm-5.2")`
- 每个 judge 只收到自己的 envelope（同一 packet_hash；无 parent transcript、
  无 final score/PnL/closing price/post-cutoff evidence、无另一 judge 输出）
- **spawn 返回的 resolvedModel 即 effective_model**（外部运行时事实，非模型自报）：
  - `requested_model = "kimi/k3"`，`resolvedModel = "kimi/k3"` → effective K3
  - `resolvedModel = "zai/glm-5.2"`（native fallback 发生）→ effective GLM，
    fallback_used=true, fallback_layer=native_provider
- 输出仅限 Judge JSON contract（case_id/label/confidence/
  material_evidence_ids/rationale）

## Step 4 — provenance 捕获（每个 judge 一份 JSON）

```json
{
  "case_id": "...", "judge_id": "judge-a", "session_id": "<spawn session>",
  "requested_model": "kimi/k3", "effective_model": "<resolvedModel>",
  "fallback_used": false, "fallback_layer": "none", "fallback_reason": null,
  "template_version": "<get_judge_template_version()>",
  "validation_result": "valid", "label": "...", "confidence": 0.9,
  "started_at": "...", "finished_at": "...", "elapsed_seconds": 12
}
```

## Step 5 — deterministic adjudication（canonical authority）

```bash
python scripts/adjudicate_cross_case.py \
  --case <case.json> \
  --judge-a-output <a.json> --judge-b-output <b.json> \
  --judge-a-provenance <pa.json> --judge-b-provenance <pb.json>
```

- 内部委托 `run_dual_judge_offline`（cutoff fail-closed / canonical
  evidence_id grounding / structural ResearchBench gate / Silver 语义全部不变）
- **effective-model gate**：两 judge effective model 相同（如 requested K3
  fallback 成 GLM 对 GLM judge）→ Silver 转入 review
  （insufficient-independent-judges），不 retry 不 ping-pong
- 产物：`data/cross-judge/results/<case_id>.json` + provenance 追加
  `data/cross-judge/delegations.jsonl`

## Step 6 — bench summary（可选，非权威）

`trader.cross_judge.summarize_phase_bench(rows)` → per-model valid rate /
agreement / veto precision-recall（truth 可得时）/ latency / fallback rate +
KEEP_K3/GLM_SUFFICIENT/NEED_MORE_DATA。**只产 evidence，不改任何 routing。**
