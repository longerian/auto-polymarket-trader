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

- Search in the competition's primary local language first, then in English
  where useful. For example, search K League sources in Korean, Liga MX
  sources in Spanish, and major European leagues in the league/club's local
  language as well as English. Prefer the official league and both clubs'
  local-language news, match centre, press conference, medical, suspension,
  and squad pages before aggregators or betting previews.
- Do not treat a translated English preview as a substitute for available
  local-language primary reporting. Record the original source URL and state
  any translation or availability limitation in `reliability_note`.
- Follow the candidate-specific search plan in `research-brief.md`. Check the
  official league and both clubs, then reliable local reporting, then form,
  schedule/travel, and venue weather. A single prediction site is not enough
  for medium or high confidence.
- If the current invocation cannot complete that source ladder, leave the
  candidate file missing for the next run instead of writing a shallow
  low-confidence artifact merely to finish the batch. Use low confidence and a
  veto only after a genuine search still leaves material uncertainty.
- At T-24, do not veto solely because confirmed lineups are not released yet.
  Reliable expected lineups and current availability are the relevant checks.
  Verify travel/rest from schedules and weather from forecasts rather than
  requiring a news article about them.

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
