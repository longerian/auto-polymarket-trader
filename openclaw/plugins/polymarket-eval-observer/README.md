# Polymarket Eval Observer

Phase 1 read-only OpenClaw runtime observer.

The plugin activates only when `before_agent_run` sees an existing Polymarket
prompt signature (scan, daily review, or T-2). An optional explicit marker is also
supported, but no production prompt change is required for Phase 1 deployment.

It never blocks a tool call, rewrites parameters, requests approval, or changes a
model/tool surface.

It records bounded metadata only:

- run/job/session/agent ids
- tool names and redacted parameters
- tool duration/error metadata
- model/provider timing metadata
- final run success/duration

It deliberately does **not** persist prompt text, model response text, tool result
content, credentials, cookies, or API tokens.

## Local install

```bash
cd ~/Documents/auto-polymarket-trader
openclaw plugins install --link ./openclaw/plugins/polymarket-eval-observer --force
openclaw plugins enable polymarket-eval-observer
```

Because `before_agent_run` and `agent_end` are conversation hooks, enable
conversation access for this observer:

```json5
plugins: {
  entries: {
    "polymarket-eval-observer": {
      hooks: { allowConversationAccess: true },
      config: {
        outputDir: "~/Documents/auto-polymarket-trader/data/eval-traces/raw"
      }
    }
  }
}
```

Then restart/reload the Gateway and verify:

```bash
openclaw plugins inspect polymarket-eval-observer --runtime --json
```

No cron message, T-2 command, or trading policy needs to change. The observer
scopes itself from the existing Polymarket prompt signatures and records only
matching runs.

Normalize one captured run with:

```bash
python scripts/normalize_openclaw_trace.py \
  data/eval-traces/raw/<run-id>.jsonl \
  --output data/eval-traces/normalized/<run-id>.json
```
