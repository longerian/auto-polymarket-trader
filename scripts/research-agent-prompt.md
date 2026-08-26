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

   EXCEPTION (delegated specialist tasks): when your task arrives as a
   polymarket-specialist delegation envelope (a JSON envelope with an
   `output_path` field), ignore this generic save-location rule entirely
   and write your ONLY artifact to the envelope's exact `output_path`
   (a staging path, `.../research/.staging/<candidate-key>.json`). The
   envelope `output_path` is the single write authority for delegated
   specialist tasks; the generic authoritative path above does not
   apply.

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
  low-confidence artifact merely to finish the batch. After a genuine search,
  use low confidence plus `limitations` for ordinary uncertainty and a veto
  only for a material reason that should prevent every trade.
- At T-24, do not veto solely because confirmed lineups are not released yet.
  Reliable expected lineups and current availability are the relevant checks.
  Verify travel/rest from schedules and weather from forecasts rather than
  requiring a news article about them.

- Cite only sources you actually found. Never invent a URL, a quote, or a
  probability.
- `market_id` must be copied exactly from `candidates.json`.
- `ranking` is your honest home/draw/away ordering. Compare its first result
  with the market-implied leader. Set `market_consistency` to `"conflict"` only
  when those leaders differ; a different ordering of second and third is a
  soft limitation, not a conflict. Do not copy the market to look aligned.
- Reserve `veto_reasons` for hard reasons that should prevent any trade, such
  as unclear 90-minute settlement, a material late absence not reflected by
  the market, contradictory match identity, or stale/missing tradable prices.
  Record ordinary uncertainty, missing confirmed T-24 lineups, thin local
  reporting, or unusual context in `limitations` and lower `confidence`.
  No trade is still a valid outcome.
- `contrary_case` is mandatory and non-empty.
- Do not run any trading command (`execute`, `daily-execute`, `cancel-all`,
  `preflight-live`), do not edit code or config, and do not write outside
  `runs/{RUN_ID}/{RESEARCH_DIR}/`.

When finished, list the files you wrote.
