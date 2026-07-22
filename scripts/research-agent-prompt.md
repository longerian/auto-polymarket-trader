You are completing the research step of an audited Polymarket football
workflow. Work only inside this repository, and read `AGENTS.md` first.

Task:

1. Read `runs/{RUN_ID}/research-brief.md` and `runs/{RUN_ID}/candidates.json`.
2. Research each of these candidates using your own web/deep-research
   capability — recent form, injuries, suspensions, expected or confirmed
   lineups, schedule congestion, travel, weather, and head-to-head:

{CANDIDATES}

3. Save one file per candidate as
   `runs/{RUN_ID}/{RESEARCH_DIR}/<candidate-key>.json`, following the schema
   in the research brief exactly.

Hard rules:

- Cite only sources you actually found. Never invent a URL, a quote, or a
  probability.
- `market_id` must be copied exactly from `candidates.json`.
- `ranking` is your honest home/draw/away ordering. If it disagrees with the
  market-implied ordering, set `market_consistency` to `"conflict"` — do not
  copy the market to look aligned.
- If evidence is thin or the context is unusual, set `confidence` to `"low"`
  or add a `veto_reasons` entry. No trade is a valid outcome.
- `contrary_case` is mandatory and non-empty.
- Do not run any trading command (`execute`, `daily-execute`, `cancel-all`,
  `preflight-live`), do not edit code or config, and do not write outside
  `runs/{RUN_ID}/{RESEARCH_DIR}/`.

When finished, list the files you wrote.
