# Polymarket Eval Observer

Phase 1 read-only OpenClaw runtime observer.

The plugin activates only when `before_agent_run` sees the exact marker
`POLYMARKET_EVAL_TRACE_V1` in the current prompt. It never blocks a tool call,
rewrites parameters, requests approval, or changes a model/tool surface.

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
        marker: "POLYMARKET_EVAL_TRACE_V1",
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

Do not deploy the observer by editing the T-2 execution command. Scoping is done
by the prompt marker already versioned in the Polymarket cron prompts.
